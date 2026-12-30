**English** | [Русский](../events.md)

# Races, derby and spheres

`KunetskaEvents` starts races and derbies, hands out cars, builds the route, and counts checkpoints and points. Settings live in the dashboard on the "Events" tab, while global race settings live on the "Race settings" tab; chat commands are collected in [commands.md](commands.md).

## Start

There is one launch mode: choose the race format ("Sprint", "Drag", "Rally", "Ring", "Derby", "Heat + final") and press start. Derby is a race format; there is no separate derby launch mode and no manual finish or start control in the dashboard. A separate "Auto mode" button picks a race or derby itself.

There is one start button. Before launching, the server checks online players and the car pool; the dashboard does not ask for a finish or start. The server picks a random finish on a straight road and the shared 1–4 km random start itself: a ring starts at the finish, drag and rally pick their own road. An empty pool gives a clear error instead of a silent start. Stop is a separate button and works only during the countdown or the race.

Optionally you can enable ready-check: after the lineup is chosen and the start is pressed, players confirm readiness in the HUD. After 30 seconds those who are not ready are dropped; if fewer than two are ready, the race is cancelled. It is off by default; the toggle is a global setting on the "Race settings" tab and configs leave it unchanged. With `car_pick_mode=player` the car picker runs after ready-check (or immediately when it is off) — see "Player car choice"; with `car_pick_mode=vote` it is the car vote — see "Car vote".

You can select participants with checkboxes in the dashboard. The checked players get a car and count in the standings. The rest stay in free roam.

The dashboard has a single "Race configs" block: read-only built-in configs ("Sprint", "Rally", "Ring", "Drag", "Derby", "Heat + final", "Abilities") and user configs in one list. Each card shows a rule and pool summary and offers Apply (load into the form), Start (apply and queue the race at once), Save copy, Overwrite for configs the user may edit, and Delete for owned configs (an admin can delete any user config; built-ins are immutable). Built-in configs can be used as a base for a copy.

A config stores rules and pool characteristics: format, spheres/abilities, repair, resets, cuts, Ctrl-drag, collisions, checkpoints, DNF, finish, vehicle classes, power range, transmission types and the beater-car filter. Specific models are not listed: the vehicle selection (pool checkboxes) is stored globally in `pool_config.json` and is preserved when a config is applied; the config only applies its filters (classes, power, transmissions, beater filter) on top of the selected pool. If nothing is left after the filters, applying is rejected with an error. Map, time of day, the start countdown (`countdown_sec`), ready-check (`ready_check_enabled`), car choice (`car_pick_mode`), mod language, winter tyres and track-library settings are not part of a config and remain separate/global settings on the "Race settings" tab: applying any config (apply, start, proposal, calendar) leaves them unchanged.

"Abilities" is a sprint where class vehicle abilities (`powerup_mode: abilities`) work instead of track spheres.

## Solo missions: Taxi and Delivery

A player starts a mission from the HUD (Taxi/Delivery buttons on the Work screen). A mission is one pickup-to-dropoff cycle that runs independently of the global race: several players can run their own missions at the same time. By default taxi is available only in passenger cars (`passenger`) and delivery only in pickups and vans (`pickup_van`); the taxi/delivery class lists, timeouts and manual mod vehicle class overrides are configured in the panel's Work tab → Work settings (`mission_config.txt`). A modded van/pickup misclassified as `other` can be overridden to `pickup_van` in the same block. An unknown model or a missing `vehicle_classes.txt` is allowed (fail-open).

At start the client picks three pickup points on the road network — near (200–500 m), mid (500–1200 m) and far (1200–3000 m) — and the server sends three offers with different passengers or cargo. The driver chooses a suitable card; before choosing, the order can be cancelled (`abandoned`, no failure). If no offer is chosen within 90 s, the server drops the order without recording a failure. The server validates points: pickup within 0–3500 m of the player, dropoff within 4000 m of the pickup and 12000 m of the player.

The cycle: after accepting an offer, drive to the pickup point (GPS route and target marker) and stop within 10 m (2D check on `x,y`, client coordinates are checked against the server position). The mod opens and closes the doors and trunk itself through `latchesOpen`/`latchesClose` (no animation without the API); the client waits 1.8 s before closing. Known limitation: `latchesOpen`/`latchesClose` open all doors/latches on the car (on delivery — all doors, the hood and the trunk); a targeted animation of only the required door/trunk is not implemented yet. For taxi, a dummy passenger is seated via `gameplay_seatOccupants.setDummyOccupant` (BeamNG 0.40+), with a no-dummy fallback without the API. Then the client picks the dropoff point (500–3000 m from the pickup) and drives there; the nearest POI name (up to 150 m) is shown as the destination, and an empty label is replaced with "Map point" / «Точка на карте».

During a mission the GPS leads to the current target, the target marker is a native `ringMarker` (like the race finish); when the module is unavailable or markers are off, a debug beam is used instead (yellow for taxi, blue for delivery). The HUD card panel shows distance to target, estimated fare, a star rating and a Cancel order button. Currently the three offers are generated on request for a specific player; a shared server-side order base, a Work route database with reuse (like race tracks), gradual order arrival, urgent orders (purple label, lightning icon, ×1.1–2.0 coefficient) and a local driver radio using the race music (switch/pause with no sync to other players), Work/mission settings in the panel (including the selection of vehicle classes for taxi and delivery), an abnormal-completion reason, a client satisfaction indicator, and removing the auto-fail for damaged delivery cargo (payment reduction only), plus designing penalties for careless driving/damage and analysing real taxi-app algorithms to pick fitting game mechanics, are planned in the [roadmap](roadmap.md).

Tariffs follow taxi-app classes, based on the car's power in PS:

| Tariff | Power (PS) | Base | Per km |
|---|---|---|---|
| Economy | up to 100 | 50 | 25 |
| Comfort | up to 200 | 80 | 40 |
| Comfort+ | up to 300 | 120 | 60 |
| Business | above 300 | 200 | 100 |
| Cargo (delivery) | always `cargo` | 80 | 40 |

A 5-star rating: start at 5, −1★ per damage event >3% and −1★ for harsh driving (acceleration >18 m/s², the `harsh` event at most once every 2 s, minimum 1★, plus 0.5% damage). Above 50% taxi damage the passenger leaves (`passenger_left`) with zero pay. Delivery scoring multiplies the fare by cargo condition (100 minus damage); damage does not abort the order — at 100% damage the score is 0, but the cargo can still be delivered (`completed`). Completion reasons: `completed`, `passenger_left`, `abandoned`, `timeout`; cancelling an active mission gives `abandoned` with score 0, and the active mission timeout (1200 s by default, configurable in the panel) gives `timeout` with score 0. After an abnormal completion the HUD on the Work screen shows the reason. Cancel before acceptance and the offers timeout write no `mission_complete` and are not failures.

`mission_complete` is written to `events.ndjson` (wrapped as `{"ts","type","data"}`) for a completed or failed active mission, lands in the `mission_results` table and feeds the leaderboard (active season and overall standings). Driver stats `mission_stats` are stored by player name in `runtime/mission_stats.json` and survive a restart; the HUD driver profile (Profile button in the Work header, panel expands inside the HUD) shows average rating, mission count, earnings, best streak and failures, with the active mission tariff taking priority over the stored one. Solo missions are enabled and disabled by the optional `missions` module on the "Modules & plugins" tab (`modules.runtime missions=1/0`); after a toggle, restart the server and reconnect clients. The dashboard has a separate "Work" tab with the mission summary, latest missions and top drivers; it shows a warning while the module is off. The protocol is in [contracts/missions.md](../contracts/missions.md) (Russian).

Use the Calendar tab to schedule races, free roam or custom events. Set a description, start time, announcement lead time and optional end time. A race stores a snapshot of a built-in or custom config. Editing or deleting the config later leaves that snapshot intact.

By default, the organizer starts a race with the Start button. At the scheduled time it stays `pending`, even if the server is busy or the players are already online. Chat announcements run independently. Free roam and custom events start on schedule regardless of the server phase.

Manual starts and auto-starts both apply the snapshot and queue the race. Use “Launch another race” while the event is active. The Finish button ends any active event, and events with an end time finish automatically.

A race event has an opt-in "Auto-start with 2+ players" flag (`auto_start`, off by default). With it the scheduler starts the race at the scheduled time when the server phase is `idle` or `finished` and the fresh `players.json` snapshot has at least two players. While fewer than two players are online or the snapshot is stale, the event stays `pending` and waits, writing `calendar.wait_players` to the audit once; later it starts without a manual run. If the server is busy in another phase at the scheduled time, the event becomes `missed` as before. If the server is stopped or the active phase snapshot (`ready`/`countdown`/`racing`) is stale (older than 15 seconds), the event stays `pending` and the audit gets `calendar.wait_server` once; a manual run and a HUD proposal are rejected with `server_down`/`state_stale`. In `idle`/`finished` `state.json` is not rewritten without changes. The flag is toggled on a pending event from its card (`POST /api/p0/calendar/<id>/auto-start`); free roam and custom events ignore auto-start.

## Track cache

The dashboard keeps a library of generated tracks in SQLite and publishes a projection into `runtime/` (`current_map.txt`, `tracks_index.txt`, `tracks/<id>.trk`). `tracks_mode` in settings.txt: `library` (default — while the bucket is below `tracks_max`, the server generates new tracks via `ke_track_submit` and does not replay library tracks; once full it takes a suitable enabled track for the current map/format/surface and sends it to clients with `ke_track` before `ke_prepare`) and `generate` (the library is not used, the client generates locally and writes nothing; repeats are avoided via recent generated points kept in session memory). An unknown or old `tracks_mode` value falls back to `library`. The `tracks_max` limit (default 25, max 100) applies per bucket: format, and for rally separately for gravel and asphalt; favourites and manual tracks are never pushed out, extra ordinary tracks are hidden from the projection without being deleted from the DB. Deduplication (`tracks_dedupe=1`) is always enabled. When a library track is chosen the server writes `runtime/track_used.txt` so the dashboard updates `last_used_at`/`times_used`.

The server remembers the last 4 chosen ids and does not repeat them in `library` while other tracks exist. While the bucket is below its limit, library tracks are not selected at all — every race generates a new one, so a freshly generated route is not immediately replayed from the library; once full, favourite only breaks ties among equally fresh candidates. The exception is the fallback on a rejected local route/start in `countdown` for `rally`, `sprint`, `heat_final`, `ring` and `drag`: the server forcibly takes an enabled track of the same format (for rally of the required surface) even below the limit (`selectForRace(format, surface, true, minLen)`), with the same recent/favourite/last_used ordering; then it retries the picker (up to 2 attempts) or cancels. Normal below-limit generation stays. The track format, name, route and `LENGTH` come from the track, while `finish_radius`, pool and other rules come from the applied config (a `.trk` `RADIUS` differing from `finish_radius` does not reject the track). In `library` generation/fallback the `avoid=` list for the finish/start pickers uses enabled library tracks plus recent accepted submits; in `generate` it uses only recent generated finish/start points kept in session memory. Both lists reset on a map context change. `START_RANDOM_RACE` with a full bucket in `library` launches the library track immediately without a finish picker.

`heat_final` reuses the heat track in the final only with a shared start; with per-player starts (`startByPid`) the final runs without the `.trk` cache. `derby` is not cached, and `drag`/`rally`/`ring` use the same format and surface buckets. While the bucket is below its limit, the server normally sends a context-only header, the client builds the route locally and sends `ke_track_submit`; with a full bucket and no valid enabled tracks no header is sent and local generation writes nothing. Broken, repeated or foreign submissions never break the race, and a bad first `H|`/`C|` or timeout does not occupy the slot forever: the next valid participant may submit. Ring tracks are validated for 600–2000 m length, CP>=1, geometry and race finish/radius match; drag tracks for a 1/4 or 1/8 mile straight and direction. The `.trk` v1 protocol and modes are in [contracts/track-cache.md](../contracts/track-cache.md).

The cached track name goes into `state.finish.label`, then into `race_start` and `race_end` (the `track` field) and into the HUD: the server sends `ke_race_track` before `ke_prepare` (start, late join, recovery, `heat_final` final), on player join and on `ke_race_format_request`, and sends an empty string for duels and the roulette to clear the previous name. The HUD shows it in the intro, as a header chip and in the results table. Before `ke_prepare` the server also sends the optional `ke_car_stats` `model|config|hp` from `active_pool.txt` metadata (the same power as the dashboard, including estimated mod stats derived from `.pc`/`jbeam`); the client caches it for the race intro, and without the event falls back to BeamNG `core_vehicles` `Power` or `NNN HP` in the config name.

In the dashboard "Track library" a specific track can be started with the Play button: `POST /api/events/tracks/<id>/run` (operator+) checks enabled, the current map context, a supported format and that the track is part of the active projection (not hidden by the limit), republishes the projection, writes the active pool and queues `START_TRACK|<id>|<rep>|<rad>|1`. The server takes exactly that id through `KE_TRACK.selectById` (no rotation or recent list; works in `generate` too), applies the track format, name and route, and passes `rad` from the command as the finish radius; the pool and other rules come from the applied config. `ke_track` and `ke_race_track` are sent to clients. An unknown, disabled or foreign id does not start a race; the id is one-shot and does not affect the next start. Details: [contracts/track-cache.md](../contracts/track-cache.md).

## Track ratings

After a race on a library track (including a forced launch from the dashboard and a library fallback) participants get a short 30-second vote: three buttons in a row under the results — Like, Dislike and Skip. Every race participant can vote, including DNF and DQ; there is one vote per player and race, and a repeated vote in the same window is ignored. The row lives in the results footer; if the results are already hidden or the player did not finish, the "Results" button in the header stays available while the vote is open. The RU/EN labels come from the standard HUD translation.

The vote is not shown for derby, duels, `/roll`, a manual race stop (`stopped`), the `heat_final` heat (the pause between stages) or a local `generate` race without a forced track from the dashboard. In `heat_final` the vote appears only after the final or a single race (and after a cancelled final whose result is scored from the heat). The window closes on a new start, `/roll`, map change, race stop and when the 30 seconds expire.

A track generated in `library` arrives through `ke_track_submit`: the server writes the vote with `track_id=0` and the race id, and the dashboard links it to the track through `track_seen` by race after ingest (for a `heat_final` final it uses the heat race). A library track is voted on directly by its `track_id`.

Votes affect only library selection when the bucket is full (or a forced fallback runs) and do not cancel the hard rotation rules: the last 4 tracks are still not repeated while others exist, and a favourite track still has priority. Among the remaining candidates the server takes the oldest window by last use, use count and id (`K = max(3, ceil(N/4))`) and picks a track at random weighted by the smoothed rating `base = (5 + likes) / (10 + likes + dislikes)` plus an exploration bonus up to `+0.15` for tracks with fewer than three ratings. With no valid weights (no votes yet or the ratings file does not match the map context) selection keeps the earlier order.

The server appends accepted votes to `runtime/track_votes.ndjson`; the dashboard consumes the file into SQLite (`track_votes`) and rebuilds `runtime/tracks_rating.txt` for the current map. In the track library a row shows the percentage and vote count (`{percent}% · {count} votes`) or "No ratings yet", and tracks with fewer than three ratings get a "New" badge («Обкатка» in Russian). A skip is stored but is not counted in the rating. Contract and formulas: [contracts/track-cache.md](../contracts/track-cache.md).

## Race formats

The format is chosen in the dashboard rules and arrives in the HUD as a separate chip.

The KE chat and client message language is chosen on the "Race settings" tab too: English by default, Russian can be switched in the dashboard. The server broadcasts `ke_language` and the HUD follows without a reconnect; a local `/ke` choice changes only the HUD.

- `sprint` — a normal race with the current rules. The start picker does not take a point closer than 400 m to the finish (conservative; the 500 m fast-car threshold is enforced in `ke_prepare`). On a start picker `NONE`, invalid reply, disconnect or timeout the server asks the next candidate; once candidates are exhausted, the race starts from current positions with a clear chat message. A route shorter than 400 m (500 m for cars from 500 hp) or a missing route when `routePlanner` is available is not started: the client sends `ke_sprint_unavailable` (`length|minimum`). In `countdown` the server tries a library track/new finish-start with `avoid` (up to 2 attempts), then cancels the start with a chat message; a late countdown joiner with a bad route is removed alone. `MIN_FINISH_SECONDS=5` is not lowered.
- `drag` — drag on an automatically found straight road: 1/4 mile (402.336 m), falling back to 1/8 mile (201.168 m). Start and finish are chosen by the plugin, spheres and boosts (including catch-up) are off, and there are no checkpoints. Criteria: tier A — lateral <=3 m, every segment <=3° off the chord, `|dz| <=1%`, runoff >=150 m; tier B — <=6 m, <=5°, <=2%, runoff >=100 m; at least 35 m of straight road is required before the start for the grid respecting one-way; runoff is checked in the same direction (course <=7°, lateral <=6 m); the search has a time budget under the server deadline. The server validates finite coordinates, `start != finish`, normalized `dx/dy` along `finish-start`, a 1/4 or 1/8 mile `dragDist` and `hdist` within tolerance, and the tier; on `NONE`/invalid reply it asks the next candidate and cancels at exhaustion (no sprint from the old finish; the saved finish changes only on a successful launch). When placing the grid the client updates the position only for an on-road point, tries shifting back down to the line and on a miss snaps the car to the nearest road or the start point; without a road graph it keeps the old slot, and the grid never cancels the race. In `ke_prepare` the client validates the route (length/straightness/direction/end points) and sends `ke_drag_unavailable` on failure: the server tries a library track/next picker or cancels. Library drag tracks are validated for straight geometry/direction/length. The drag grid always forces slot teleport; `_snapToRoad` does not move a drag/duel finish; 1/8 mile allows a 3 s minimum finish and 1/4 keeps 5 s; chat announces the actual 1/4 or 1/8 length.
- `rally` — rally: the stage surface (gravel or asphalt) is picked at random, the finish, start and route follow that surface, and car configs match the track (gravel configs are not used on asphalt and vice versa). Only roads whose open node edges all belong to the required surface are used (mixed junctions are excluded; if there are no pure roads the picker replies `NONE` with diagnostics instead of substituting a mixed node). Stage length: hard bounds 1.2–6 km, target 1.5–4 km on gravel and 2–5 km on asphalt (outside the target gives a warning). Stages with detour factor `length / straight > 3`, a finish not on a straight (last 60–100 m, turn >25°), runoff <80 m or a crest are rejected; the finish picker checks these rules before replying and never sends an invalid finish. If there is no valid finish in the initial 700–3200 m window, a server retry searches the whole map (`0|100000`); rally candidate collection and runoff checks also keep roads in disconnected map components. The shared `_rallyStageIssue` check is used both by `ke_prepare` and by the start picker: for rally the start is never taken blindly — the picker tries up to 12 candidates from a non-collapsing straight-road pool (2.5 s deadline), builds the full route to the finish and keeps the first valid one; if no valid start exists it replies `ke_send_start NONE` with diagnostics and never falls back to a POI or the current position. If the picker found a road of the other surface, it logs a warning and returns the actual surface in `ke_send_pos`, so the server re-syncs `ke_rally_surface` and the car config. A rejected stage in `ke_prepare` sends `ke_rally_unavailable` (`reason`). The server does not cancel rally immediately: on `NONE`/`ke_rally_unavailable` it keeps `state.rally_retry` (surface, allow_repair, radius, avoid list, roster), tries an enabled library track of the chosen surface (when full, or forced below the limit with the same ordering; with `skipReady` in the countdown), otherwise asks for a new finish of the same surface with the previous finish in `avoid` (up to 2 retries, then the existing cancellation message). Cancelled rally countdowns write no `race_start`/`race_end`: rally logs `race_start` only at `GO`. Duplicate `ke_rally_unavailable` reports from several clients are ignored (one responder per attempt plus a short guard). A failed or cancelled rally restores the previous saved finish (`state.finish` and `finish_point.txt`); a successful launch, including the library fallback, saves the new finish. The pool uses rally car configs only (the stock/beaten filter does not remove them), and checkpoints are on.
- `ring` — "Ring": a real simple closed loop through the road graph, 600–2000 m long (target ~1000 m, soft range 800–1500 m with a 4× penalty). Repeated nodes, XY self-intersections at the same level (a bridge/tunnel crossing with `|Δz| > 8 m` is allowed) and out-and-back are rejected; parallel branches on the same level are allowed only when opposite legs are at least 18 m apart (a narrow 7–12 m out-and-back along one road is rejected, while 25 m race-park branches pass); edges up to 2000 m are used and long edges (>80 m) are densified via `routePlanner` only as cosmetics while the total stays within 600–2000 m. The finish is snapped onto the nearest road edge within 20 m and, if the line sits on a corner, shifted 50–100 m along the loop to a straight (with a toast). The synthetic square and out-and-back fallback are removed: without a valid loop the picker replies `NONE` (never a plain road/old finish), the server tries candidates/a library ring track and otherwise cancels the launch before ready-check/teleport; `ke_ring_unavailable` in `countdown` goes through `state.route_retry`. Checkpoints per lap: 3–8 (`round(length/200)`), the random start is not used. Laps: 2–5 (default 3, the "Laps (ring)" dashboard setting, `ring_laps` in `pool_config.json`/`settings.txt`, `SET_RING_LAPS|N` command); live ring races freeze the lap count and format (`SET_RING_LAPS`/`SET_RACE_FORMAT` cannot break them). A lap counts after all lap checkpoints and crossing the finish plane (`ke_lap`); the finish is after the last lap. The ring grid always forces its slot teleport; ring library/`ke_track_submit` tracks are validated for length/CP/geometry/finish/radius and no narrow opposite-leg overlap (`ring_overlap`), and a library track without CP gets CP generated locally. The HUD shows "LAP X/Y", the current lap timer and the best lap. Spheres refresh for each player on every new lap: a new layout of positions and effects is generated (identical for everyone currently on that lap); there is no refresh after the final lap.
- `derby` — a normal derby. Checkpoints are forced off (even with `checkpoints_enabled=1`/`repair_mode=checkpoint`) and the client never holds the finish for CP; a finish earlier than 5 seconds after `GO` is rejected; one collision pair scores/burns a shield only for one validated report (2 s pair dedup, victim report rejected by direction); `state.mode` is reset after the derby.
- `heat_final` — a qualifying heat followed by a final for the fastest. If the final is cancelled after a heat with >=2 finishers, the heat result is rescored and awards season points/`/top`; cancellation messages for `heat_final` say "Heat+final…". Details below.

A rejected finish (`too_fast`, `checkpoints`, `cut`, `invalid`) is reported only to that player with the `ke_finish_rejected|reason` event; the client clears the local finish, freeze and premature result so the player can cross the finish again. A successful finish sends no such event; a client without a handler for it ignores the event.

An unknown or old format value in the settings falls back to `sprint`.

### Heat + final

The mode is for lobbies that are too large for one interesting race. First everyone runs a heat under the current sprint rules. The server then takes the best: `N = max(2, ceil(participants / 2))`, capped at eight. The winner and the result are decided by the final.

With fewer than three starters there is no heat: it is a single race without a final. If fewer than two players finish, or fewer than two finalists remain online at the final start, the final is cancelled and the heat result stands.

There is a 10-second break between stages with a countdown. Chat shows who advanced, who is out, the final start time and warnings at 5, 3 and 1 seconds. Eliminated players stay in free roam: the server does not teleport them or touch their car. Joining the final from the finish area is not allowed.

The heat and the final (when it happens) are stored as two separate `heat_final` records. The stage is visible in the track label: "… · отбор" (heat) and "… · финал" (final), because the server labels are Russian. So the history table and notifications do not confuse the qualifier with the result. A player profile counts both stages as races; the event winner is the winner of the final record.

The final reuses the heat car. The shared random start is always on, so finalists start from the same point. If there is no shared start, the server remembers the participants' pre-heat positions and puts the finalists back there. If the server cannot provide positions and there is no shared start, the final is cancelled with a message and the heat result stands. Changing the format in the dashboard mid-event does not affect the running heat+final.

Season points are awarded for the final result or for a single race; the intermediate heat scores nothing while the final runs. If fewer than two drivers finish or the final is cancelled after a heat with >=2 finishers, the heat stands as the result: places, season points and `/top` are rescored from the heat, and a corrective `race_amend` event is written to `events.ndjson` (the dashboard updates SQLite results and season points; no second `race_end` or duplicate notifications are written). The journal rotates at 8 MB into separate generations `events.ndjson.<epoch>-<seq>` only between races; an unclosed `race_start` after a server restart is closed with `race_end` carrying `reason=server_restart` and empty results.

## Player car choice

The global `car_pick_mode` setting on the "Race settings" tab is `random` (default — one random car for everyone, as before), `player` (each player chooses their own car) or `vote` (everyone votes for one shared car). It is stored in `pool_config.json` and `settings.txt` (`car_pick_mode=`), and the server command is `SET_CAR_PICK_MODE|random|player|vote`. Race configs and calendar snapshots leave it unchanged. The mode is frozen for the race: changing the setting during a picker or vote does not break the current race and applies to the next launch without a server restart (retries after a route or rally rejection in `countdown` and the `heat_final` final keep the current race's mode; a fresh rally library-track fallback before the countdown is a new launch, so the mode and car are chosen anew).

![Race lifecycle: idle → ready → countdown → racing → finished; inside ready the ready-check and the random, player or vote car choice](../diagrams/02_race-lifecycle.en.png)

*Sources: `plugins/server/KunetskaEvents/main.lua` (`KE.proceedAfterReady`, `KE.carPick`, `KE.carVote`), `docs/contracts/race-formats.md`.*

With `player`, a normal group race opens the picker after ready-check (when it is enabled: after everyone is ready or the timeout leaves at least two players) or immediately when ready-check is off, before `ke_prepare`. The HUD gets a large choice window with car cards. The server fixes one random config and seed per shown model in advance (format, rally surface, winter and `bomzh_filter` rules), and the card shows that exact config: its name, config preview and specs — power, weight, drivetrain, transmission, top speed, 0–100, torque and induction type where the car has them. The card also shows the power class using the same thresholds as the dashboard (`D`…`X`), with specs split into a primary row (power, 0–100, top speed) and a secondary row (weight, drivetrain, transmission, torque, induction). The player picks a card and gets exactly that config, so the specs are no longer a surprise. The list comes from the same pool as the random pick: active class, power and gearbox filters, seasonal (winter) and rally configs are applied; duplicate models are removed and the list is capped at 40 cars. If only one eligible model exists, the picker is skipped and that car is granted at once.

Players choose in turn in a random order, with 30 seconds per turn. The first player picks from the full list; their car's power becomes the base, and every later pick is limited to configs within ±15% of it. If a single option remains in the window, it is granted to everyone left immediately. A player who does not answer within 30 seconds gets a random car from the current list and the turn passes on. The window shows the turn timer, the acting player's name and, after the first pick, the power window bounds.

When everyone has chosen, the race starts immediately. A player who disconnects is removed from the pick and their turn passes to the next player. Cancellation, stop, map or format change, a new start and `/roll` close the picker and clear the choice.

The picker is not used in duels, `/roll` and the `heat_final` final: finalists keep the cars from the heat. The heat and a single `heat_final` race use the picker. A late countdown joiner gets a random car and `ke_prepare` at once, without the roulette. Retry launches after a rejected route or rally in `countdown` reuse the already chosen cars without a new picker; a fresh rally library-track fallback before the countdown starts car selection in the current mode.

Each participant has their own car record (`state.car_by_pid`), so `ke_prepare` is built per pid (the same 26 fields, the first four from the player's car), and `ke_roulette` is not sent in `player` mode: the client spawns the car immediately, as in a duel. The ability class and roster come from the participant's car. In `race_start` participants carry a `car` field; the global `car` is the first participant's car, and in `random` mode it is the previous shared car. After `swap_car` the participant record and the saved `ke_prepare` are updated with the new car. With `car_pick_mode=random` behaviour is unchanged: one car for everyone and the roulette.

## Car vote (vote)

The third `car_pick_mode=vote` mode ("Race settings" tab, `pool_config.json`/`settings.txt`, command `SET_CAR_PICK_MODE|vote`). Unlike `player`, every participant sees the same random list of `K = max(3, min(9, N+1))` models from the filtered pool (N is the number of participants) and votes for one shared car. As in `player`, each model already has a fixed random config and seed; the card shows the preview and specs, so everyone gets that exact config. The ±15% power window is not applied: everyone drives the same car.

The vote runs after ready-check (or immediately when it is off) and before `ke_prepare`. A round lasts 20 seconds; the vote can be changed until the end. Cards show live vote counters without voter names (only numbers are sent by the server), plus "Voted X of Y", your own vote and the "Leading" badge. When everyone has voted and there is a sole leader, the round closes early; on a full tie the timer is not cut short. There is no quorum: the sole leader among cast votes wins, 0 votes picks a random card from the list.

A tie for first place (`top = max(count)`, several leaders): if it is the first round and at least three votes were cast, one 15-second run-off is held among the leaders with the same cards; a 1–1 tie between two players and a repeated tie are resolved by a random pick among the leaders. At most two rounds. A disconnect removes the vote and recounts; the last remaining participant gets their choice (or waits for the deadline if they have not voted). 0 models in the pool starts like `random`; 1 model is granted to everyone immediately without a vote.

The winning card (model + config + seed) is written to the shared `state.car_model/name/config/seed` and granted to everyone through the regular `random` path: the roulette, the shared `ke_prepare` (26 fields), and a late `countdown` joiner gets the same car. The vote is not used in duels, `/roll`, the `heat_final` final (finalists keep the cars from the heat) and retry launches; the heat and a single `heat_final` race vote. Cancellation, stop, map/format change, a new start, `/roll` and duels hide the overlay.

![Car vote sequence: ke_car_vote, KunetskaCarVote, ke_vote_car, a 15 s run-off on a tie, and the winner becoming the shared car](../diagrams/03_car-vote-flow.en.png)

*Sources: `plugins/server/KunetskaEvents/main.lua` (`KE.carVote`), `hud/carVote.js`, `docs/contracts/race-formats.md`.*

Protocol: `ke_car_vote` (`show|1|<seq>|<round>|<maxRounds>|<seconds>|<blind>|<voted>|<total>|<myVote>|<counts>|<items>` / `hide`) and `ke_vote_car` (`<seq>|<model>`); `blind` and config re-rolling (1.1) are not used in the MVP and are left for later. Details: `docs/contracts/race-formats.md`.

## Car pool

By default (`car_pick_mode=random`) the server picks one random car for everyone and fixes a concrete config. Each player gets a unique body color. So the model and config match, while the paint does not. In `player` mode each player picks a model from the same filtered pool (see "Player car choice"); in `vote` mode everyone votes for one shared car from a random list (see "Car vote").

The pool consists of mod cars in `Resources/Client/*.zip` and 42 stock vehicles, including trucks and buses. The "stock / beaten only" checkbox removes drag, race and powerful tunes.

If an active zip mod adds configs to a stock model (`vehicles/<model>/*.pc`), they join that car's pool entry instead of becoming a duplicate mod. Power, transmission and the other specs (weight, drivetrain, top speed, 0–100, torque, induction) plus the config preview filename come from the mod's `info_<config>.json` and zip files; for stock cars the same data lives in `dashboard/vanilla_stats.json` (generator `scripts/generate_vanilla_stats.py`). If a mod's `info_<config>.json` has no `Power` (or there are no info files at all), power is estimated from the engine torque curve in `jbeam` (the `.pc` points to the engine part; an ECU with an explicit power rating wins when it is higher), and missing transmission, drivetrain, torque and induction type are filled from `.pc`/`jbeam`. Such power is marked `power_source=jbeam_config` and shown as an estimate in the UI; exact `info_<config>.json` data always takes precedence. Mod class comes from `info.json` and the model/display name (for example `GAZelle` maps to pickups and vans). Without data the usual filter rules apply and the picker card shows only what is known.

### Winter tyres

Winter maps use a stock config pack `KunetskaWinterStock.zip` (protected system mod with `ke_winter_*` winter configs for stock models and stock-model overlays plus `ke_winter_*` tire parts with stronger grip) and one config pack per modded vehicle model, `KunetskaWinterMod_<model>.zip` (`1GazNexKV`, `ariahatch`, `bete86`, `cxseven`, `jena_passagier`, `kajzercolt`, `tenor70`). Each mod pack holds configs only for its own model and merges into that model in the dashboard; if the original vehicle mod is disabled, the pack is ignored. Source previews are copied as `ke_winter_<config>.jpg/.jpeg/.png/.webp`, each with a black snowflake and a thin white halo in the top-right corner. They are built with `scripts/build_winter_packs.py --game-dir <BeamNG> --client-dir <Resources/Client> --out-dir plugins/client/winter` (Pillow is required for previews) and are not stored in git: the zips in `plugins/client/winter/` are ignored and live in `Resources/Client/` on the server. The winter tyres mode is selected in the dashboard on the "Race settings" tab: `Auto by map`, `Always on (manual)` or `Always off`. In auto mode the winter map list is edited there too (BeamNG `Map` paths, one per line or comma-separated; `/levels/snowy_mountain/info.json` by default). The settings live in `pool_config.json` (`winter_tires_mode`, `winter_maps`); the dashboard writes `winter_tires=1/0` to `settings.txt` and sends `SET_WINTER_TIRES` on save and map change. The server picks only `ke_winter_*` configs, and they are hidden on normal maps. Config-pack mods with `ke_config_pack.json` merge into existing models instead of creating duplicates.

### Vehicle abilities

The dashboard "Races" section has a "Track mode" selector. It chooses what runs on the track: spheres (`Spheres: arcade`, `Spheres: hardcore`, `Spheres: mixed`, `Spheres: ???`), class abilities (`Vehicle abilities (class-based)`) or `Disabled`. Spheres and abilities are never on together; in derby the sphere modes use the separate derby sphere set, while the abilities mode uses class abilities.

In abilities mode each car has 3–5 active abilities with their own server-checked cooldowns. Passenger cars: `Nitro` (forward burst +55 km/h, 25 s), `Shield` (10 s protection from sabotage and the first ram, 45 s), `Freeze Rival` (freezes a rival for 2 s, 55 s), `Engine Misfire` (10 s misfire, 40 s), `Trampoline` (launches the car at 25° upward, 90 s). Pickups/vans: `Nitro`, `Shield`, `Engine Misfire`, `Fuel Leak` (15 s leak, 50 s), `Trampoline`. Trucks: `Nitro`, `Shield`, `Freeze Rival`, `Trampoline`. Buses: `Shield`, `Freeze Rival`, `Engine Misfire`, `Trampoline`. Offroad: `Nitro`, `Shield`, `Freeze Rival`, `Flat Tire` (55 s), `Trampoline`. Other: `Nitro`, `Shield`, `Freeze Rival`, `Trampoline`. Offensive abilities hit the best rival (or a random rival — dashboard setting); if the target is shielded the ability fails and its cooldown is not spent.

Abilities are available only during a race/derby (not drag) when the `powerups` module is on and "Vehicle abilities (class-based)" is selected; the server validates class, slot, phase, cooldowns and target shield, tracks per-player cooldowns and sends the roster/state to the HUD. Activate by clicking the HUD icon or with `Alt+1…Alt+5` (`Kunetska Ability 1..5` actions, rebindable in controls). The panel sits at the bottom between chat and the speedometer and shows the icon, hotkey and remaining cooldown seconds.

Pickups on the road in race modes are drawn as pictograms: a round dark plaque with a coloured neon symbol of the effect and a ground pad. The old translucent spheres are no longer drawn.

Dashboard filters:

- class: passenger cars, pickups and vans, trucks, buses, SUVs, other;
- power: minimum and maximum from the set 100, 200, 300, 500, 700, 900 hp;
- transmission: automatic, manual, CVT, DCT, sequential, other.

Data comes from `info_<config>.json`, and for mods without `Power` from the `jbeam` torque-curve estimate (see "Car pool"). If a car has no power data, the maximum filter keeps it and the minimum filter excludes it. Configs without transmission data are not filtered.

## The race

### Route and start

There is no manual finish control in the dashboard: on every race or derby start the server requests a random finish on a straight road. If a launch starts without a saved point (fresh install, map change), the server picks a random finish first and then the shared random start; a ring starts at the picked finish, drag and rally pick their own road. The finish point survives a server restart.

A random start is placed 1–4 km from the finish. Cars line up in a 2×N grid (first row 5.5 m behind the line, row gap 8 m, 11.5 m for vehicles longer than 5.5 m, lateral ±2.2 m, ±2.5 m for drag; one column on a narrow road) and face the forward tangent of the first real route segment, not the finish. On a ring the rows follow the loop tail. A slot is checked against road segments: if it misses the road, the lateral offset is reduced or the row is shifted toward the line. A 3–30 second countdown runs before the start; its length is set in the dashboard.

Spawn on the grid, recovery and a checkpoint/start return after repair place the car along the route tangent forward (along the loop for a ring, the first edge at the start, the stored CP direction at a checkpoint), not toward the finish. Without a route yet (lobby, free roam, derby) the fallback is the car or road heading.

The first 12 seconds after `GO` use temporary ghosting: cars pass through each other. The client enables `obj:setGhostEnabled(true)` for its own car and every local `BeamNGVehicle` via `be:queueObjectFastLua`; the server sets `ghost_until` on participants and ignores contacts in that window. After 12 seconds ghosting is turned off; on `ke_stop`, `ke_disq`, leaving the map or a new `ke_prepare` it is cleared early.

### Checkpoints

A unified generator is used for `sprint`/`rally`/`ring`: a ring gets `clamp(round(length/200), 3..8)` checkpoints, sprint and rally `clamp(ceil(length/300), 3..16)`. Ideal positions are `length·i/(n+1)`, the window is `lo = max(previous+80, ideal−60)`, `hi = min(length−60, next−80, ideal+60)`; a ring uses a 60 m start margin, 70 m finish margin and a >=85 m step. If the window does not fit, the checkpoint count is reduced, but a point is never placed outside the window (the 250–290 m short-route bug is fixed). A point is chosen by penalties: +1000 within 20 m of a junction, a penalty for a turn >35° in the next 220 m, for a crest (`|z(d+15)−2z(d)+z(d−15)| > 2.5 m`) and a slope >9%, a bonus for a straight 20–45 m after a turn/fork; straight sections are preferred.

The checkpoint trigger is a 18 m radius (20 m on rally), direction `dot(pos−cp, dir) >= -2`, `|dz| <= 6 m` and a route progress window of ±120 m for all formats (sprint/heat_final/ring); each CP stores `pos`, `dir`, `routeDist`. On routes that double back alongside themselves the matcher can stay on the opposite leg: a physical gate pass still counts, the matcher re-anchors to the passed CP, and when the mismatch is over 120 m the client sends `ke_cp_realign`. New "out-and-back along the same road" routes (legs within 36 m, opposite directions) are rejected at generation as `self_overlap`; already saved tracks stay playable thanks to the re-anchor. A swept plane crossing between the previous and current frame is checked too (segment up to 150 m, no teleports) so a frame hitch at speed cannot jump over the zone; a refusal near a CP writes client diagnostics with the reason, `lastAt`, `routeDist`, `dz`, `dot`, `dt`, speed and format. The finish is a plane through the finish point with the normal from the last 12 m of the route: `dot(pos−finish, normal) >= 0`, lateral offset <=13 m, `|dz| <= 4.5 m`; a ring also requires progress near the end of the lap (`lastAt >= length−120`) and no more than 60 m beyond the plane. Behind, to the side or on a neighbouring branch the finish does not trigger. While unpassed checkpoints remain in sprint/rally, the green finish gate is hidden (a valid route may pass near the finish early) and crossing the finish zone does nothing: the race does not end, no "finish closed" toast appears, and no `ke_cut` or penalty is sent. The gate appears after the last checkpoint, and only then does the finish plane apply.

The client sends `ke_cp_total` after generating checkpoints and `ke_cp` on every pass. The server checks the order: a gap writes a `cut` incident and gives a penalty per missed checkpoint (`+10 sec` by default, capped at 6 missed checkpoints per event). Refused `ke_cp` packets (phase, non-participant, finished/disqualified, malformed, duplicate index) and `cp_total` changes are logged as a throttled `cp_ignored` incident; `total` in `ke_cp` does not overwrite an already set `p.cp_total`, and `race_finish`/`race_end` include `cp_progress`/`cp_total`. `ke_arrived` with `cp_progress < cp_total` is rejected (2 second cooldown); the server still accepts `ke_cut` if a client sends it, but the stock client no longer sends it when crossing a closed finish. The server also flags an impossible sector time between checkpoints (`> 150 m/s` with `dt >= 2` sec), an off-route shortcut (`ke_offroute` from the client: more than ~35 m off the route while advancing more than 100 m along it; the "OFF ROUTE" warning shows after 3 s, returning within 25 m resets the episode, and the check is off outside `sprint`/`rally`/`ring`/`heat_final` and when `cut_mode=off`) and an impossible forward route jump (more than `max(100 m, 150 m/s × dt)`). A route jump counts as one cut violation and the new distance is accepted immediately, so one jump is never penalized again and the sector baseline is reset. If a cut was already penalized, the next skipped checkpoint does not charge for the same checkpoint twice, and a repeated finish attempt without newly passed checkpoints does not charge for already covered checkpoints again. After re-anchoring on a self-overlapping track the client sends `ke_cp_realign` with the new route remainder so the server rebases distance and the sector baseline without a false `route jump`; a short route-jump grace also covers an ordinary reset/repair. It applies to `sprint`, `rally`, `ring` and `heat_final`; `derby` and `drag` are excluded.

In the dashboard under "Честность" the cut rule has a mode (`Off` / `Penalty` / `Disqualify`), a per-checkpoint penalty (`5–20 sec`) and a cut limit before DQ (`0` — no DQ, default `3`). In penalty mode DQ triggers at the configured number of confirmed violations; in disqualify mode on the first one. Contract: [contracts/checkpoint-evidence.md](../contracts/checkpoint-evidence.md).

### Pulling the car with Ctrl

BeamNG lets you pull a car by its nodes with `Ctrl` + LMB (nodegrabber). During a race the client watches for such a grab: after ~0.25 seconds of holding or ~1.5 m of car movement it sends `ke_nodegrab` and releases the node. The server applies a penalty per violation (`+20 sec` by default), writes a `drag` incident, and by default disqualifies on the third violation (`nodegrabber_drag`). Ctrl-drag is not penalized outside a race, before `GO`, after the finish, or after disqualification.

The dashboard configures the mode (`Off` / `Penalty` / `Disqualify`), penalty (`10–45 sec`) and violation limit before DQ (`0` — no DQ, default `3`). In `Off` mode the client does not release the node or send `ke_nodegrab`, and the server does not penalize. On every violation the HUD shows the counter and reason (`cut 1/3`, `ctrl drag 2/3`, penalty seconds); a violation that triggers a limit disqualification is sent with the DQ mode. `state.json` participants include `dq_reason` (`cut`, `cut_limit`, `nodegrabber_drag`, etc.).

### Power class

The class is calculated like in Forza:

| Class | Power |
|---|---|
| D | up to 100 hp |
| C | up to 200 hp |
| B | up to 300 hp |
| A | up to 500 hp |
| S1 | up to 700 hp |
| S2 | up to 900 hp |
| X | more than 900 hp |

The class is visible on pool cards in the dashboard. At the race start it appears in the center of the screen together with the car name; its power comes from `ke_car_stats`/`active_pool.txt` (so it also works for mods without `Power` in `info_*.json`), otherwise from BeamNG `core_vehicles`. For the last three seconds the card is replaced by the countdown `3 → 2 → 1 → GO`.

### Finish and time limit

After the finish the player's car is locked and a full-screen leaderboard appears. It updates while the others finish.

The first finish starts a 30–120 second limit: 30, 45, 60, 90 or 120. Those who do not make it are disqualified, after which the race stops. If everyone finished earlier, the screen clears after a few seconds.

### Repair

The repair button is `R` or `Insert`. The dashboard has five modes:

- allowed without limits;
- +15 second penalty;
- 5 second stop;
- drop back to the last checkpoint;
- disqualification.

In the "to checkpoint" mode there is no disqualification at the start. Before the first checkpoint the player gets two returns to the starting grid, and only after them a disqualification. The "Field repair" sphere has been removed from the pools.

Returning to the checkpoint or starting grid in this mode gives 12 seconds of temporary ghosting: the player's car passes through rivals. The server sets `ghost_until = now + 12` on the participant and broadcasts `ke_ghost` with payload `pid|12`; clients enable `obj:setGhostEnabled(true)` on that player's cars and turn it off after the payload duration. During the window the server ignores both the player's own hits and contacts against them.

There is also a reset limit: `0` disables the rule, `1-5` sets the allowed count, the default is `2`. After exceeding it comes a disqualification. Only server resets during a race count, without the start grace and sphere time windows.

When a mechanical part breaks completely — engine, gearbox, driveshaft or half-shaft, wheel or rim — repair and reset are free: no time penalty, no reset limit, no return to the checkpoint, no freeze, no disqualification and no derby score deduction. Partial wear and a flat or punctured tire do not count as a breakdown. After a free repair, the next ordinary repair follows the selected mode again. The "Free repair after a mechanical breakdown" toggle controls this (enabled by default): when it is off, a repair after a breakdown follows the selected mode, reset limit and derby points.

### Car recovery

When the car is stuck and Ctrl-drag is not allowed, the HUD "Recover" button or the `Y` key (the `Kunetska Recover` action, remappable in controls) can put it back during a race. The client sends `ke_recover_req`; the server allows recovery only in the racing phase for an active participant with a 5 second cooldown and answers with `ke_recover_ok` or `ke_recover_denied` (`not_racing`, `unavailable`, `cooldown`).

The car returns to the nearest safe point on the already-driven part of the route or to the last passed checkpoint/start. A route point is safe when it is on a straight (direction change over ±12 m <= 15°) and at least 10 m from a junction; if the closest point is inside a turn or junction, recovery rolls back along the route 10–15 m (down to 120 m in 5 m steps) to the nearest safe straight. A safe straight on the driven route is preferred over a checkpoint/start; without one, recovery falls back to the last CP or start. Its heading follows the forward route tangent / CP direction, not the finish. It never moves forward along the route, so it cannot be used to cut the course. Damage is not repaired and speed is zeroed; recovery does not change penalties, the reset limit, repair counters or incidents. For 3 seconds after the teleport, off-route and telemetry checks are skipped. For 12 seconds temporary ghosting is enabled: the server sets `ghost_until = now + 12` and broadcasts `ke_ghost` `pid|12`; the client enables `obj:setGhostEnabled(true)` on its own car and other clients on that player's cars. While ghosting is active the server ignores `ke_player_hit` from and against the player, and the client does not send the hit itself. `state.json` participants carry a `recoveries` counter.

### Collisions

The server detects collisions by OBB. Modes: off, +10 second penalty, 2.5 second stop, disqualification. A separate "penalize both" checkbox punishes both the culprit and the victim.

Temporary ghosting works only in 12-second windows: at the start after `GO`, after car recovery and after a checkpoint/start return. In derby a ghost scores no ram points and cannot be rammed for points. Permanent ghosting, blue flags and auto-DQ for contact are not done. BeamMP does not provide server physics, a client message remains evidence, not proof; permanent collision rules come back only after a two-client prototype.

### Breakdowns

When the engine, driveshaft or half-shafts break completely, the player is eliminated automatically after the delay selected in the dashboard: 0, 5, 10 or 15 seconds, 10 seconds by default. That leaves time to press repair and fix the car for free; if the player does not, the DNF applies as before. With a 0-second delay the DNF fires on the first tick after the breakdown is detected, and the "Off" option disables auto-DNF entirely (manual elimination with `/dnf` remains). The "Eliminate on damage" toggle disables auto-DNF regardless of the selected delay.

## Race points

In a non-derby race, finishers receive season points by place: 1st — 10, 2nd — 8, 3rd — 6, 4th — 4, 5th — 2, 6th — 1, plus 1 finish point each. From 7th place on only the 1 finish point is awarded. DNF and disqualification score 0. The points go into race history and are summed in the season table.

## Derby

In derby, points come from ramming and finish time, while repair removes them. The result is damage + time − repair.

Derby automatically enables a separate set of spheres: "ЯРОСТЬ" (ram ×1.5), "Ремонтный щит" (free repair), "Хроно-бонус" (+30 time), "Броня" (12 seconds of protection from sabotage), "Отжать очки" (steal points), "Стопор" (hold), "Поджог" (arson), "Трамплин" (ramp), "Прокол" (puncture) and "Таранный разгон" (ram acceleration).

## Race balance

Balance helps those who fall behind. A player accumulates up to three boost charges, and the bigger the leader's gap, the faster the accumulation: 10, 8 or 6 seconds per charge.

A charge is spent with the "БУСТ" (boost) button in the HUD or the `T` key. The key is rebindable in controls. An empty reserve answers with "Нет зарядов буста" (no boost charges).

The leader periodically gets a shield to hold first place. Balance is turned on and off in the dashboard and no longer requires checkpoints.

## Spheres

When BeamMP reports a vehicle position, the server checks the claimed sphere is nearby; derby hits use available vehicle positions and speed. Fallback checks apply when data is unavailable. This is a plausibility check, not anti-cheat: movement data still comes from clients. In a ring, spheres refresh for each player on every new lap (new positions and effects, lap-prefixed ids), so a pickup on one lap does not block a player on another lap.

### Modes

- Arcade: shield, time bonus, leader stop, penalty removal, refuel, "Dynasty".
- Hardcore: sabotage against a rival. Overheat, fuel leak, misfire, stop, jump, ramp, panel loss, arson, puncture, "Night". Plus track traps and distance-based debuffs. Self-debuff spheres are removed.
- Mixed: each row has a buff and a debuff, so there is a choice. Buffs can roll "Dynasty", debuffs can roll "Night".
- ???: random-color spheres with a "???" label. On pickup a wheel-of-fortune sound plays, a mini-roulette spins in the corner, and only after the sound ends does the effect drop: buff, debuff, joke or sabotage. Effects are drawn from a shuffled bag without repeats; "Night" and "Dynasty" can drop too.
- Abilities: track spheres are off; class vehicle abilities work in the HUD.
- Off: neither spheres nor abilities appear.

### Sabotage target

The dashboard has two options: "Random player" or "1–2 place or the player themselves". The target decides targeted sabotages: overheat, fuel leak, misfire, stop, jump, 25° ramp, panel loss.

### Shield

The shield blocks sabotage and leader stop for 10 seconds. The first ram on a shield gives the attacker no points. In derby "-5 sec" gives +5 time points, with a maximum of 90 points.

### Night and "Dynasty"

In a race the night sphere spawns in hardcore, mixed and "???". Through the server time sync it turns on night for 20–30 seconds and restores the previous time. The server syncs the launch of the local `ke_night` track at 100% volume for every player; without the track installed, the time-of-day effect runs silently. During a temporary time event the map's `DynamicLights`/`MissionLights` groups stay off so maps with hundreds of lights do not crush FPS; the sky and clock still change. If the `time` module is off, the server time effect does not run.

In a race the "Dynasty" sphere spawns in arcade, mixed and "???". It turns on evening (18:30) for 22 seconds and, if the local `ke_dynasty` track is installed, plays the `0:54–1:16` segment of "VILLIAN, madk1d — ДИНАСТИЯ". After it ends the time returns. During a temporary time event the client suppresses the map's `DynamicLights`/`MissionLights` groups: race parks have hundreds of shadow-casting lights there that crush FPS, while the sky and clock still change. With the `time` module off, the effect does not run.

## Duels and votes

### Duels

A 1×1 duel starts from the HUD: the lobby "Duel" button opens the online player list (excluding yourself) and sends the chosen rival a 30-second invite. The same flow is available through the old `/duel Nick` → `/accept` or `/decline` commands; chat commands and the HUD share the invite logic. You cannot challenge yourself, or start a challenge during a race, ready check, duel, race/map vote or an unfinished start/finish/track pick. One active invite per player and per target is replaced with a notice to both sides; an expired invite (30 s), decline, cancel or disconnect clears the prompt and sends `ke_duel_status`. Accepting during someone else's track/start pick, vote or race proposal is rejected with a message and keeps the invite available until TTL or explicit cancel.

HUD protocol: client events `ke_duel_request`, `ke_duel_challenge|targetPid`, `ke_duel_respond|fromPid|1|0`, `ke_duel_cancel|targetPid`; server events `ke_duel_players` (`pid|name~...`, without the recipient, names cleaned of `|`, `~`, `;` and newlines), `ke_duel_invite` (`show|fromPid|fromName|seconds` or `hide`), `ke_duel_status` (`sent|pid|name|seconds`, `accepted|pid|name`, `declined|name`, `expired`, `cancelled|name`, `error|text`). Names never break protocol separators.

After accepting, the server sets `duel_active=true`, `duelState.phase="picking"` and asks the challenger's client with `ke_duel_pick_route` to build a route. The client searches the road graph for a small flat straight: target 1/4 mile (402.336 m), fallback 1/8 mile (201.168 m), slope 1.5–3%, deviation 4–7°, runoff 40–60 m and at least 35 m of straight before the start for the grid. The `ke_duel_finish` reply is `sx|sy|sz|fx|fy|fz|dx|dy|length|tier` or `NONE`. The server checks finite numbers, length 150–1000 m, `dz <= max(6, 3% of length)`, length against the chord and direction; `tier` in the reply is a client hint and is not verified on the server. `NONE`, an error or an 8-second picking timeout cancels the duel with a clear message. The saved race finish is untouched and the track cache (`ke_track`/`ke_track_submit`) is not used by duels.

Both players get the same random pool car; `ke_prepare` carries a shared start (`hasStart=1`, equal coordinates and `dx/dy`, slots 0 and 1, `mode=race`, `cp=0`, spheres and collisions off, repair/reset `freeze5`) and `ke_race_format "duel"`. No roulette is sent: cars spawn immediately and the client places them in their grid slots 5.5 m behind the line on the straight. The server holds the grid and sends `ke_countdown` 3-2-1-GO (9 seconds from `ke_prepare` to `GO`); cars stay frozen and finishes are ignored before `GO`. After `GO` the duel runs to the route finish plane without checkpoints (`ke_cp_total` is not required). Repair/reset during the race gives a 5-second freeze; `/dnf`, surrender, disconnect and the 20-minute timeout end the duel. A finish earlier than 3 seconds after `GO` is rejected. The winner is announced in duel chat, never enters `/top` and awards no season points; the shared race results overlay is not shown for a duel (the result stays in chat) and is hidden on `ke_stop`; the previous race leaderboard is cleared when a duel starts and stops. Cancelled/timed-out duels are also announced in the shared chat when more than two players are online. Races, race proposals, map votes and duels do not overlap; a new race clears pending invites.

### Race proposal

Any player in the waiting state or after the finish can press "Propose race" in the HUD, pick a race config and send the proposal to everyone. The list shows all built-in and user configs from `runtime/race_configs.json`, plus a separate "Random race" option: the server picks a random built-in config. An unknown or empty id is rejected. The vote window shows the config name, format and a short rule/pool summary.

The vote runs 20 seconds. The threshold is a majority of online players, but not fewer than two votes. A vote can be changed. If the threshold is reached, the server closes the vote, writes `runtime/race_request.json` with the id and metadata of the chosen config and waits for the dashboard: a watcher applies the config rules and pool, then queues the race. While the request is being processed (up to 15 seconds), new proposals, map votes and duels are blocked. If the dashboard rejects the request (config removed, server busy, server stopped or phase snapshot stale, apply/start failure), the reason is posted to chat. The applied server settings stay active after the race. If time runs out and there are more "yes" than "no" votes, the race also starts; otherwise the proposal is cancelled.

Drag and rally pick their own road according to the config format: drag finds a straight with runoff, rally picks the surface and a stage. For sprint, derby, ring and heat the server requests a random finish; a ring starts at the finish line. The random finish (race proposal and auto start) is chosen on the road graph on a straight section: POI labels such as a house or a yard are ignored, while junctions, dead ends and short curved driveways lose to a long straight. If no suitable road is found, the race is cancelled with a chat message.

No admin is needed. The server keeps a 60 second cooldown after the proposal closes and a 10 second limit on attempts from one player. During a race or duel the proposal is rejected.

### Map change vote

In the lobby, next to "Propose race", the "Map" button opens the list of available maps (stock plus enabled mod maps, current one marked) and sends `ke_propose_map` to the server. The server reads the list from `runtime/map_options.txt`, which the dashboard keeps up to date.

The vote runs 30 seconds and passes only with 100% agreement of all online players: everyone must press "Yes"; any "No" or missing vote is not enough. A vote can be changed, and the proposer votes like everyone else. On success the server writes `runtime/map_request.json`, the dashboard schedules the map change with a 30-second restart (clearing the saved finish), and players get a chat message. Cooldown is 60 seconds and the per-player attempt limit is 10 seconds; during a race, duel or another vote the proposal is rejected.

## See also

- [Client mod and HUD](client-mod.md)
- [In-game commands](commands.md)
- [Web dashboard](dashboard.md)
- [Format contracts](../contracts/race-formats.md) (Russian)
- [Release v1.8.6](../releases/v1.8.6.md) (Russian)
