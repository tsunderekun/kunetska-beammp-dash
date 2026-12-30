**English** | [Русский](../client-mod.md)

# Client mod and HUD

The client `KunetskaEvents` is installed for players in `Resources/Client/KunetskaEvents.zip`. It draws the HUD, plays music, shows spheres and sends events such as race proposals to the server.

## What is in the mod

- `scripts/KunetskaEvents/modScript.lua` — entry point.
- `lua/ge/extensions/kunetskaEvents.lua` — main logic.
- `ui/modules/apps/KunetskaLeaderboard/` — HUD app: `app.vue`, `hud/*.js`, `styles/app.scss`.
- `art/sound/` — sounds and optional race music.
- `settings/inputmaps/keyboard_kunetska.diff` — boost binding.
- `lua/ge/extensions/core/input/actions/kunetska.json` — the `kunetska_boost` action.

## HUD leaderboard

The `KunetskaLeaderboard` app shows place, derby points or distance, time and penalty in a race. It updates once per second; distance is measured along the route, not in a straight line.

The HUD is split inside the app folder: `app.vue` keeps the template and imports relative `hud/*.js` modules (settings, music, roulette and mystery, car choice, boost and recovery, abilities, ring, lobby, duels, results, races, isolated clocks) plus one stylesheet at `styles/app.scss` loaded via `<style scoped lang="scss" src>`. Do not split styles into SCSS partials with `@import`/`@use`: BeamNG compiles mod UI SCSS with dart-sass but only prefetches SCSS files from its own file index (`/ui/ui-vue/src/`), so imports of mod-local partials do not resolve. The client zip build packs the whole `ui` folder.

The header title with the race format, the ready-check window and the reset counter live in it too. These are separate `Kunetska*` events inside one app; there is no separate app per badge.

With `hud=0`, only ready-check, car selection and car voting remain visible. If the layout is empty, the client adds the app when the server requests one of these prompts. The original deadlines still apply. The leaderboard and settings stay hidden even if the app was already installed. With the roulette animation disabled, the car spawns without waiting for it.

With `hud=1`, you can add the app from the Gameplay category in the HUD menu. The mod also checks the layout when the extension loads, the server sends module flags, a mission starts or a HUD event arrives (ready-check, car pick/vote, track rating or `/ke`). If the layout API is unavailable the client retries every 0.5 seconds, up to 12 times. New events can trigger another attempt. The app restores current prompts via `ke_uiHudReady` and `ke_readyCheckHudReady`.

The HUD is split into two switchable screens: "Races" (leaderboard table, propose/map/duel buttons) and "Work" (solo taxi and delivery missions, driver profile). `‹` and `›` buttons in the panel header cycle between them. Joining a race auto-switches to the Races screen; starting a mission switches to Work. The `/ke` settings and server-driven prompts (ready-check, car pick, car vote) work on both screens.

## Solo missions in the HUD

On the Work screen there is a local driver radio: the `‹` / `▶⏸` / `›` buttons above the screen content (shown when the `art/sound/race` playlist exists and music is on in `/ke`) play the same music as races, but switching and pause are local and never sync with the server or other players. The `ke_radio_request()` bridge hands the track list to the HUD via `KunetskaMusic { action = "radio", tracks = [...] }`. The music player has a single owner: a race start takes it over for the race soundtrack, radio controls are ignored while the race is active, and a race server `stop` never silences the local radio (an `empty` event means the `art/sound/race` playlist is gone and clears the radio too); a full failure of all tracks stops the radio. On the Work screen the square Taxi and Delivery tile buttons with icons start an order search; the server sends offers gradually (up to three), the driver picks a card, and the order can be cancelled before accepting. An offer card shows the passenger/cargo, pickup → dropoff route, distance, ETA, fare and a purple "⚡ Urgent" label for urgent orders; accepting sends the `order_id`, and cards stay visible until the server answers. The client builds routes from the actually driven car (`be:getPlayerVehicle(0)`), checks the road graph and estimates length via `routePlanner` (fallback `straight × 1.3`), skipping unreachable pairs. The active card shows distance to target, fixed fare, a timer (client wait or trip time), a star client satisfaction indicator and a Cancel order button. The Profile button in the Work header expands the driver profile inside the HUD panel itself (no overlay): average rating, mission count, earnings, best streak and failures. The profile stays in flow under the header; offers and an active mission take priority and close it; loading/error show a status and Retry. The destination shows the nearest POI name (up to 150 m) or "Map point" / «Точка на карте». After an abnormal order completion (passenger left, timeout, cancel, `browse_timeout`) the Work screen shows the reason; a normal `completed` shows no notice. With ready-check disabled or a race started with `skipReady`, a player on an active mission is not included in the race, gets a chat notice, and the HUD keeps showing the active mission without `abandoned`; missions of race participants are cancelled without a failure in the `ready`/`countdown`/`racing` phases. Broken and stale offers (not 14 fields per record and not exactly 18 fields of the legacy format) are dropped.

The mod opens and closes the doors/trunk in a targeted way via `advancedCouplerControl` (`queueLuaCommand`: `detachGroup`/`tryAttachGroupImpulse`, about 1.8 s): taxi uses the front right passenger door, delivery uses the trunk/rear/cargo doors (`trunk`/`tailgate`/`barndoor`/`reardoor`/`sidedoor`); the hood and unrelated doors are not opened. If no matching controller exists, there is no animation (global `latchesOpen` is not used). When the server rejects the close, the client restarts it near the target (up to 5 times), then retries every 2.5 s while the car stays within 25 m of the target. A dummy passenger is seated in taxi via `gameplay_seatOccupants.setDummyOccupant` (BeamNG 0.40+); without the API the mission runs without one. The target marker is a native `ringMarker`, like the race finish; when the module is unavailable or markers are off, a debug beam is used instead. The `state|stars|score|damage_pct` event updates stars and score in place.

`/ke` opens the HUD settings grouped into sections: "Show" (leaderboard, boost, music, intro/results, BeamNG markers), "Layout" (compact mode, 100/120% scale, 85–100% opacity, abilities panel position) and "Language" (AUTO/EN/RU). Settings persist locally under the same keys; saved 80% and opacity below 85% are raised to 100% and 85% on load. Resetting from `/ke` takes two steps: the first click shows "Confirm reset?" and "Cancel", and closing the panel or cancelling clears the confirmation; `/ke reset` still resets immediately. `/ke compact`, `/ke reset` and `/ke en|ru` are shortcuts. The HUD language is English by default; server `ke_language=ru` switches it to Russian, and a local HUD choice overrides only the HUD.

The HUD is flat, without blur/glass or decorative glows: a dense black backing, a 0.7rem minimum text size, a 0.84rem table with rows from 30px. During a race the header takes two lines: format/mode and phase on one, timer and buttons on the other; the track name is hidden while racing. In the lobby the primary "Propose race" button spans the full width above the table, with "Map" and "Duel" as secondary actions. Compact mode hugs its content and hides the table header row, chips and the last-lap line. The 120% scale compensates the root inside the HUD slot, hides the Dist./Pen. columns and the track chip, and caps the height of `/ke` and the overlays. Every teleported panel uses the same monospace font.

Results are a compact table (up to 52rem) with column headers aligned to their data, 40px rows, a highlighted winner and top three, and a separate close button. The results table is marked up as an ARIA table with `role="table"`, `row`, `columnheader`, `cell`, `aria-label`, `aria-rowcount` and `aria-colcount`; the finish and disqualification marks are decorative and hidden from screen readers with `aria-hidden`. Ready-check shows a large `N/N`, a "Need X more" or "Ready to start" line, a remaining-time bar and a secondary timer; "Not ready" stays neutral until selected. The race, map and duel votes have a remaining-time bar; the map rule reads "Нужно 100% (согласие всех): X из Y" / "All players: X/Y must agree". An ability cooldown keeps the icon visible: the icon stays in place, a conic arc and the remaining seconds show progress, and the Alt+N key hint is hidden while cooling down. Boost shows charges with one pip row, progress with one bar, and the `T` key as a keycap.

The race config, map and duel pickers are mutually exclusive (opening one closes the others), show loading/empty/error states (with a Retry button) and support arrow keys/Home/End with a roving tabindex. Long config and map lists are filtered by format/type chips (no text input). Only local dialogs opened by the player (settings, pickers, duel waiting) and the results in `finished`/`idle` take and return focus; server-owned ready-check, votes and the duel invite never take focus, and neither do results shown while `racing`. Results pause auto-hide on hover/focus, have a separate close button and can be reopened with the "Results" button in the header. The 10 Hz lap clock and 1 Hz race elapsed timer live in separate child clock components, so their ticks do not re-render the table and overlays; the ring `aria-label` has no running time.

Track rating lives in the results footer (`.kr-foot`): the client turns the server event `ke_track_vote` (`show|<race_id>|<seconds>` for 30 seconds or `hide`) into the HUD event `KunetskaTrackVote` `{ show, race_id, seconds, vote? }` through `M._trackVote` and re-emits it on `ke_uiHudReady`. The results show a compact "Rate this track" row with Like / Dislike / Skip buttons (RU/EN via `t(ru, en)`, the chosen option is highlighted); a click calls `engineLua('ke_vote_track(1|-1|0)')`, and the `ke_vote_track(vote)` bridge sends `ke_vote_track` to the server. One vote per player and race; a repeated choice before `hide` is ignored by the server. State clears on `ke_prepare`, mission end, `hide` and timer expiry. DNF and DQ players do not get the finish overlay, but an active vote keeps the "Results" button in the header available (and brings it back after auto-hide), so the table and rating row can be reopened manually. Without a vote the results and the "Results" button work as before.

## Time

The clock lives on the server: `base_todo`, `base_epoch`, `day_length` and `frozen`. ChronosMP is not needed for this and is not part of the core. The server stores state in `time_state.json` next to `main.lua`, so time survives a restart.

The client accepts `ke_time_sync` and sets the time through `ge_utils.setTimeOfDay` and `core_environment.setTimeOfDay`, passing `play` and `dayLength`. While frozen `play=false`, otherwise `true`. Allowed day lengths: 900, 1800, 7200 and 86400 seconds. If applying fails, the client does not consider the sync successful and repeats the request.

`ke_time_request` goes to the server on extension load, after the mission start, and with retries every 3 seconds. The server answers with the current computed time. It also sends a sync on player join, on `GO`, after a restart and on a dashboard command. After a map change the client requests time again through `onClientStartMission`.

## Race format

The format arrives as the `ke_race_format` event and is shown in the HUD header title instead of the neutral "ЗАЕЗД"/"RACE" (derby stays "ДЕРБИ"). Labels: "СПРИНТ", "ХИТ+ФИНАЛ", "ДРАГ", "РАЛЛИ", "КОЛЬЦО", "ДЕРБИ" (sprint, heat+final, drag, rally, ring, derby). An unknown value keeps the mode title.

Before `ke_prepare` the optional `ke_car_stats` `model|config|hp` arrives (power from the dashboard `active_pool.txt`, including mods estimated from `.pc`/`jbeam`); the client caches it and uses it in the race intro for power and class, falling back to BeamNG `core_vehicles` `Power` or `NNN HP` in the config name when the event is absent.

The track name arrives as the `ke_race_track` event (a plain string). The server takes it from `state.finish.label`: the cached track name (`.trk` `NAME|…`, with a stage suffix for `heat_final`), the drag label, or an empty string for duels and the roulette. The client cleans the string (drops `|` and control characters, collapses spaces, caps at 80 characters), sends the HUD event `KunetskaRaceTrack` `{ name }` and duplicates the `track` field in `KunetskaRaceIntro` and every `KunetskaLeaderboard` packet. The HUD shows the name in the intro card (`.ki-track`), as a chip in the header (`.kl-track`, hidden during an active race, countdown and in compact mode) and as a line under the results table heading (`.kr-track`); an empty name hides all three. When the HUD mounts late, the client re-emits `KunetskaRaceTrack` on `ke_uiHudReady` and after auto-adding the HUD.

The dashboard selects `sprint`, `rally`, `ring`, `drag`, `derby` and `heat_final`.

For `ring` the client builds only a real simple closed loop through the road graph, 600–2000 m long (target ~1000 m): no repeated nodes, no same-level self-intersections and no out-and-back; parallel branches on the same level are allowed only when opposite legs are at least 18 m apart (a narrow out-and-back along one road is rejected, and a library track with it is refused as `ring_overlap`). The finish is snapped to an edge within 20 m and, when the line sits on a corner, shifted 50–100 m along the loop to a straight (with a toast). The synthetic square and out-and-back are removed: if no loop exists, the picker replies `NONE` (the server tries candidates/a library track and otherwise cancels the start); `ke_ring_unavailable` is sent from `ke_prepare` in `countdown` through `state.route_retry`. Each lap gets 3–8 checkpoints (`round(length/200)`), a lap counts on the finish plane after all CPs: the client sends `ke_lap` (`lap|laps_total`), resets local checkpoints on an intermediate lap and finishes locally on the last lap without `ke_arrived`. The distance in `ke_pos_update` decreases monotonically across laps: `(laps_total - lap) * loopLen + local_remaining`. The server checks `cp_progress >= cp_total`, keeps its own lap counter and broadcasts `ke_lap` with the payload `pid|laps_done|laps_total|lap_time|best_lap`.

For `drag` the chip shows "ДРАГ": on `ke_pick_drag` the client looks for a straight 1/4 mile road (402.336 m) and then 1/8 mile (201.168 m) using strict tiers A (lateral <=3 m, course <=3°, slope <=1%, runoff >=150 m) and B (<=6 m, <=5°, <=2%, runoff >=100 m), with >=35 m straight before the start and runoff in the same direction (course <=7°, lateral <=6 m). The `ke_send_drag` reply has 10 required fields: `sx|sy|sz|fx|fy|fz|dx|dy|length|tier` (`length` 150..500, `tier` `A` or `B`); when the server sent the optional `seq=N` in the request, the client appends `|seq=N` as the 11th field (as in the other picker replies; without `seq` the format is unchanged). The server rejects a short or invalid reply, and `NONE` cancels the drag with a message (no sprint starts). For `rally` the server picks the stage surface (`gravel` or `asphalt`) and sends `ke_rally_surface`; the finish and start pickers search a road of that surface, the route planner penalises the opposite one, and on a mismatch the picker logs a warning and returns the actual surface in the 5th field of `ke_send_pos` so the server re-syncs `ke_rally_surface` and the car config. The stage is checked for length (hard 1.2–6 km, target 1.5–4 gravel / 2–5 asphalt), detour factor <=3, a straight finish in the last 60–100 m, runoff >=80 m and no crest; otherwise `ke_rally_unavailable` cancels the start. For `sprint` a route shorter than 400 m (500 m for cars from 500 hp) is cancelled via `ke_sprint_unavailable`.

The random finish and start are chosen only from the road graph, without POI labels (`SpawnSphere`): a point in a yard, near a house or in a parking lot no longer becomes a finish. Candidates are ranked by straightness: the turn at the node, the straight run in both directions (up to 90 m) and the absence of a junction or dead end; the best group of straight sections is chosen. Maps without usable geometry keep the old road fallback. When the server sends the optional `avoid=x:y;...` field (library finish/start spots already used), the client drops candidates near those points (180 m for finish, 250 m for start), halves the radius if needed and finally keeps the farthest candidates; straight ranking is unchanged and `avoid` is optional.

??? spheres draw from a per-player random bag and send `ke_mystery_used` so the server can broadcast `ke_mystery_penalty` and keep other players from rolling the same effect.

The ring HUD shows a compact panel under the header: "LAP X/Y", a large current lap timer `m:ss.s`, the best lap and the last lap (the last lap turns green when it is also the best; compact mode hides the last-lap line). The client keeps the local lap clock (`os.clock()`), resets it on `GO` and after every completed lap, and freezes it on the final lap. Lua pushes the state with the `KunetskaRing` event and payload `{ show, lap, total, lap_time, last_lap, best_lap, finished, running }`: `running=false` during the countdown, `finished=true` with `lap=total` on finish, and `show=false` on `ke_stop`, disqualification, `clearMarkers` and a new `ke_prepare` without the ring format. The server `ke_lap` broadcast still goes to `KunetskaRingLap`. The panel lives inside the HUD root, so it follows `kl-zoom-*`, compact mode and `--kl-hud-opacity`, and never covers the table, abilities or speedometer. The 10 Hz tick updates only the child clock component, not the HUD root.

## Ready check

Ready-check is a separate phase before `ke_prepare`. It is off by default and enabled in the dashboard.

The server sends `ke_ready_check` with the payload `race_id|deadline_epoch|ready_count|total|required`. The HUD shows a large `N/N` counter, a "Need X more" or "Ready to start" line, a remaining-time bar, a secondary timer and "Готов" / "Не готов" (ready / not ready) buttons (the latter stays neutral until selected). The vote goes out as the `ke_ready` event (`race_id|1` or `race_id|0`), and it can be changed until the deadline. The server counts the result: everyone ready means an immediate start, on timeout those not ready are dropped, and with fewer than two ready the race is cancelled.

Ready-check runs before `ke_prepare` and queues the HUD auto-add, so the window is visible in the first race of a session too: after mounting, the app requests the stored state via `ke_readyCheckHudReady`. The HUD only mirrors state. If the client did not understand the event or the HUD is not installed, it simply does not vote and drops on timeout. The overlay closes on `ke_stop` and `ke_prepare`.

## Car choice

With `car_pick_mode=player` the server sends `ke_car_pick` before `ke_prepare` (after ready-check or immediately): `show|2|<seq>|<seconds>|<acting>|<turnName>|<baseHp>|<windowPct>|<items>` (30 seconds per turn, sequential) or `hide`. `items` are `~`-separated cards with 12 `|` fields: `model|name|config|hp|weight|drive|trans|top|accel|torque|induction|preview`, where `config`, specs and preview belong to the config fixed in advance. Client Lua (`M.ke_car_pick`, state `M._carPick`) parses the event, clamps the timer to 1..120 seconds, validates numbers, lengths and the preview path, drops invalid entries and emits the HUD event `KunetskaCarPick` `{ show, seq, seconds, acting, turnName, baseHp, windowPct, models, sent?, model? }` (`hide` sends `{ show=false }`). On `ke_uiHudReady` an active `show` is re-emitted (with `sent`/`model` when the choice was already made). State clears on `ke_prepare`, `ke_stop`, mission end, `hide` and timer expiry.

The HUD overlay lives in `hud/carPick.js` (`createCarPick`) and `app.vue`/`app.scss`: a large dialog with a card grid (`role="listbox"`, `role="option"`), a config preview (from `preview`, with fallbacks to `/vehicles/<model>/<config>.jpg` and `default.jpg`), the power class (`D`/`C`/`B`/`A`/`S1`/`S2`/`X` on the dashboard thresholds: ≤100/200/300/500/700/900 hp, above 900 is `X`) and two spec rows — primary (power, 0–100, top speed) and secondary (weight, drivetrain, transmission, torque, induction). The per-turn timer bar and number, "Your turn" / "Turn: name" and the ±15% power window share one status row; cards are disabled outside the player's turn and after sending, but their text and specs stay readable — only the preview is dimmed. Packets with the same `seq` and the same card list refresh state without rebuilding cards and previews. Arrow/Home/End navigation and RU/EN labels via `t()` are kept. Clicking a card calls `engineLua("ke_send_car('...')")`; after sending it shows "Choice sent" / «Выбор отправлен». The `ke_send_car(model)` bridge (global function and `M.ke_send_car`) accepts only a model from the current list, only on the player's turn, once and before the deadline, and sends `ke_send_car` `<seq>|<model>` to the server; `modScript.lua` has a no-op `ke_send_car` stub while the extension loads. The overlay closes on unmount, timer expiry and `hide`, and is never shown together with the roulette. On desktop the grid has up to 3 columns: 3×3 = 9 visible cards, with a vertical scroll beyond; fewer cars shrink the panel and grid (2 models → 2 columns, 3+ → 3), with 2 columns on medium screens and 1 on narrow screens. Previews have a fixed height and rows are even.

### Car vote (vote)

With `car_pick_mode=vote` the server sends `ke_car_vote` before `ke_prepare` (after ready-check or immediately): `show|1|<seq>|<round>|<maxRounds>|<seconds>|<blind>|<voted>|<total>|<myVote>|<counts>|<items>` or `hide`. The `items` cards are the same as in `player` (12 fields, a fixed random config, specs, preview) but shared by everyone; `counts` holds vote counts by 1-based card index, voter names are never sent, and `blind=1` (not used yet) hides the counters. Client Lua (`M.ke_car_vote`, state `M._carVote`) parses the event, validates `seq`/`round`/`seconds`/`counts`/`items`, emits the HUD event `KunetskaCarVote` `{ show, seq, round, maxRounds, seconds, blind, voted, total, myVote, counts, models }` (`hide` sends `{ show=false }`) and re-emits an active `show` on `ke_uiHudReady`. `ke_vote_car(model)` accepts only a model from the current list before the deadline, allows changing the vote (repeating the same one is a no-op) and sends `ke_vote_car` `<seq>|<model>`. The vote deadline and the `ke_vote_car` check use the local monotonic `os.clock`, not `os.time`, so changing the system clock neither extends nor cuts the round. State clears on `ke_prepare`, `ke_stop`, mission end, `hide` and timer expiry. The HUD (`hud/carVote.js` plus the shared overlay in `app.vue`) shows the same card grid with the same power class and two spec rows, live vote counters ("Votes: N" only when N > 0), "Leading", "Your vote", "Voted X of Y" and "Round N/2", without the power window and without locking after the first click; the vote can be changed until the round ends. "Your vote" is highlighted only after `ke_vote_car` is confirmed (ack from Lua), with no optimistic highlight; packets of the same `seq`/round with the same card list refresh counters and the timer without rebuilding cards. After a winner is picked the server starts the regular roulette and `ke_prepare` (26 fields) with the winning car.

![Car vote: three cards, timer and live counters](../screenshots/car-vote.png)

### Picker screenshots

| 3 models | 12 models, 3x3 + scroll | 2 models |
| --- | --- | --- |
| ![3 models](../screenshots/car-picker-3.png) | ![12 models](../screenshots/car-picker-12-scroll.png) | ![2 models](../screenshots/car-picker-2.png) |

In `player` mode the server sends no `ke_roulette`: the per-player `ke_prepare` (first four fields are the player's car) spawns the car immediately, as in a duel. In `random` mode the roulette stays as before. On `ke_stop` and `ke_prepare` the roulette is explicitly hidden (`KunetskaRaceRoulette` `{ show=false }`), so a leftover reel never covers the car pick or vote overlay of the next race.

## Reset limit

The server sends `ke_fairness_reset` with the payload `resets|limit|action`. The HUD shows a "resets N/limit" counter, and on `warn` and `dq` a short notice. With `limit=0` the rule is off, the counter and notice are hidden.

Only server resets during a race count. The start grace, sphere windows and checkpoint repair do not count toward the limit. After exceeding it the server disqualifies the player once and sends `dq`.

Every 0.5 seconds the client checks for a complete failure of the engine, gearbox, driveshaft/half-shaft or wheel (never tires) and sends `ke_mech_broken` with the payload `1|engine`, `1|gearbox`, `1|shafts` or `1|wheels`, repeating a heartbeat about once a second. The server lets the next repair or reset through without a penalty or reset-limit charge only when the `free_mech_repair` toggle is on (field 25 of `ke_prepare`: `1`/`0`; when off the server ignores `ke_mech_broken` and the repair follows the selected mode); a `0` event and stale timestamps do not make the repair free. `ke_prepare` always has 26 fields: field 23 is the repair mode, field 24 is the auto-DNF delay (`0`, `5`, `10`, `15` or `off`), field 25 is `free_mech_repair` and field 26 is the ring lap count. The client rejects a payload shorter than 26 fields. The client retires via `ke_dnf` after 1, 7, 13 or 19 ticks of 0.8 seconds (0, 5, 10, 15 seconds); with `off` no auto-DNF is sent, and the `dnf_broken=0` toggle still disables auto-DNF completely.

## Checkpoint evidence

The shared generator uses `clamp(round(length/200), 3..8)` checkpoints for a ring and `clamp(ceil(length/300), 3..16)` for sprint/rally. Windows around ideal positions are never violated (if space is missing, the CP count is reduced); junctions within 20 m, turns >35° in the next 220 m, crests and slopes >9% are penalized, and straights after a turn are preferred. The CP trigger is an 18 m radius (20 m on rally), direction `dot(pos−cp, dir) >= -2` and route progress ±120 m; every CP stores `pos`, `dir`, `routeDist`. The finish is a plane with the normal from the last 12 m of the route, half-width 13 m and `|dz| <= 4.5 m`; a ring also requires progress near the end of the lap: `lastAt >= length−120` and no more than 60 m beyond the plane. Grid: first row 5.5 m behind the line, gap 8 m (11.5 m for long vehicles), lateral ±2.2 m (±2.5 m drag), one column on a narrow road; slots are checked against road segments.

When checkpoints are enabled, after generating them the client sends `ke_cp_total` (`#checkpoints`, or `0`), and after every actual pass it sends `ke_cp` with the payload `index|total`. The server stores progress: a gap writes a `cut` incident and gives a `+10 sec` penalty per missed checkpoint (capped at `+60 sec` per event). Passing a checkpoint resets the client's duplicate `ke_cut` guard.

While unpassed checkpoints remain in sprint/rally, the client hides the green finish gate (a valid route may pass near the finish area early) and ignores the finish zone: crossing the finish before the last CP does not complete the race, does not show "finish closed" and sends no `ke_cut`/penalty. The finish gate appears after the last checkpoint, and `ke_arrived` is sent only after all CPs. The server still rejects `ke_arrived` with incomplete `cp_progress` and accepts `ke_cut` if a client sends it.

During a race the client checks `extensions.core_nodegrabberGamepad.state.grabbing` only for its own vehicle (`state.vehId` must match the player's vehicle id): grabbing a node with Ctrl + LMB for more than ~0.25 seconds or moving the car by ~1.5 m sends `ke_nodegrab`, forcibly releases the node via `be.nodeGrabber:onMouseButton(false)` and shows a warning. With `drag_mode=off` the check is disabled and the node is not released. Outside an active race the check sends nothing.

The client requests the rule settings via `ke_fairness_req` and receives `ke_fairness_config` (`cut_mode|cut_penalty_sec|cut_limit|drag_mode|drag_penalty_sec|drag_limit`). Until the config arrives, the request is repeated every 3 seconds. For every confirmed violation the server sends `ke_fairness_violation` (`kind|count|limit|penalty_sec|mode`); the HUD shows a `cut N/M` or `ctrl drag N/M` chip and a notice with the reason and penalty seconds.

If the car is more than 35 m off the route for 3 seconds, the client shows an "OFF ROUTE!" warning. If the route progress advances by more than 100 m while off route and the car is not heading back to the route, the client sends `ke_offroute` (`advanced|offset`) once; returning within 25 m of the route resets the episode. Outside `sprint`/`rally`/`ring`/`heat_final`, with `cut_mode=off`, before `GO`, after the finish/DQ, during the recovery grace window and on recovery/point return the check is suppressed.

## Car recovery

During a race the HUD header has a "Recover" button (also the `Y` key, the `Kunetska Recover` action in controls). It sends `ke_recover_req`; the server answers `ke_recover_ok` or `ke_recover_denied`. On success the car moves to a safe straight point of the already-driven route (direction change over ±12 m <=15°, at least 10 m from a junction; if the closest point is in a turn, it rolls back 10–15 m along the route, up to 120 m) or to the last checkpoint/start when no safe straight exists; speed is zeroed and damage is not repaired. Its heading follows the forward route tangent (first edge at the start, stored CP direction at a checkpoint, the loop on a ring), not the finish. The same heading is used for a checkpoint/start return after repair and for the grid teleport (the same first segment for every car). The local cooldown is 5 seconds; for 3 seconds after the teleport off-route and telemetry checks are disabled. Outside a race the button is hidden and the key shows a hint that recovery is only available during a race.

## Temporary ghosting

For 12 seconds after `GO`, car recovery and a checkpoint/start return, cars pass through each other. The client enables and disables ghosting via `be:queueObjectFastLua(vid, "obj:setGhostEnabled(true)")` / `"obj:setGhostEnabled(false)"`. At the start ghosting is enabled for the player's own car and every local `BeamNGVehicle` for 12 seconds. After recovery or a checkpoint return ghosting is enabled for the player's own car; the server event `ke_ghost` with payload `pid|12` enables ghosting for every local car of player `pid` for the payload duration (ownership comes from the `MPVehicleGE.getServerVehicleID` prefix; 12 seconds without a duration). While the player is ghosted, `checkPlayerCollision` does not send `ke_player_hit`. After 12 seconds, on `ke_stop`, `ke_disq`, `onClientEndMission` and a new `ke_prepare`, ghosting is turned off on all cars.

## Music

The current release ships no audio. The race playlist is an optional local set: tracks in `art/sound/race/` from a separate client mod or uploaded through the dashboard (Mods → Race music), which builds `KunetskaMusic.zip`. An empty folder is a normal state: races run without music and the HUD shows that there are no tracks.

With tracks present, music plays from the `GO` signal to the finish. Track order is shuffled by the race seed, so every player hears the same track. Tracks change automatically.

Music goes through HTML5 audio in the HUD app (CEF), so the interior filter does not touch it. The "Night" and "Dynasty" spheres use optional local `ke_night` and `ke_dynasty` tracks; without them the effect is silent. The night track plays at 100% volume and Dynasty is level-matched to it (its master is about 4.7 LU louder), so both sound equally loud. In a race the server time sync changes the time of day (including when "Night" or "Dynasty" is rolled from `???`) and syncs the track launch for every player. With the `time` module off, the server time effect, including from `???`, does not run.

Volume is adjusted with the `♪` slider in the leaderboard and saved between sessions. A mute button is next to it. During the night sphere the music is lowered. When the local player finishes, the track does not stop: music plays until the race ends for everyone.

## Boost

A player who falls behind accumulates up to three charges. The "БУСТ" (boost) panel sits at the bottom left: a button, three indicators and a charge bar. The button spends a charge and gives a forward burst; an empty reserve answers "Нет зарядов буста".

By default boost is bound to `T`. It is a separate `keyboard_kunetska.diff` and does not overwrite the user's `keyboard.diff`. The key is changed in the controls settings, the action is called `Kunetska Boost`.

## Race proposal

In the waiting state or after the finish the HUD has a "Propose race" button. It opens a picker with race configs: all built-in and user configs from `runtime/race_configs.json` plus a "Random race" option. The HUD requests the list via `ke_proposal_configs_request()` (`ke_proposal_configs_req`), the server answers with `ke_proposal_configs`, and the HUD receives `KunetskaProposalConfigs`; after a choice it sends `ke_propose_race|id` (empty or `random` means a random built-in config), and every player gets a voting window with the author's name, config name, rule/pool summary, a timer and counters.

The server sends `ke_race_proposal` as `show|author|seconds|yes|no|format|config_id|name|name_en|summary|summary_en`; old short payloads and an unknown format are hidden. The "Yes" and "No" buttons send `ke_vote_race` and stay enabled after the first click: the selected answer is highlighted and marked `aria-pressed`, and the vote can be changed until the window closes (a new proposal resets the choice). The server counts the result, the HUD only shows state. The rule details are in [events.md](events.md).

## Map change vote

In the lobby the HUD has a "Map" button. It requests the available maps from the server (`ke_map_options_req`, response `ke_map_options` → HUD event `KunetskaMapOptions`) and shows a picker with the current map and a `<select>`. The "Propose map change" button sends `ke_map_vote_propose(path)` → `ke_propose_map`.

While the vote is active, the HUD shows a `KunetskaMapVote` window (event `ke_map_proposal`): proposer, target map, timer, "Yes"/"No"/"Online" counters and the 100% agreement rule. The "Yes"/"No" buttons send `ke_vote_map`; the vote can be changed until the window closes. On mount the HUD requests the state via `ke_map_vote_request()` (`ke_map_options_req` + `ke_map_vote_state_req`), so late joiners see an active vote. On success the server writes the map change request and the dashboard restarts the server after 30 seconds.

## Duel in the HUD

In the lobby, next to "Propose race" and "Map", there is a "Duel" button. It asks the server for the online player list (`ke_duel_request` → `ke_duel_players`), shows the rival picker and sends `ke_duel_challenge(pid)` → `ke_duel_challenge`. Waiting for an answer has a 30-second timer and a cancel button (`ke_duel_cancel(targetPid)`). The other player gets the `ke_duel_invite` prompt (`show|fromPid|fromName|seconds`) with Accept/Decline buttons; they send `ke_duel_respond(fromPid, 1)` or `ke_duel_respond(fromPid, 0)` → `ke_duel_respond|fromPid|1|0`. Statuses for the challenger and the target arrive as `ke_duel_status` (`sent|pid|name|seconds`, `accepted|pid|name`, `declined|name`, `expired`, `cancelled|name`, `error|text`).

Lua forwards them to the HUD as `KunetskaDuelPlayers`, `KunetskaDuelInvite` and `KunetskaDuelStatus`; a late-mounted HUD calls `ke_duelHudReady()`. Overlays close on `ke_prepare`, `ke_countdown`, `ke_stop`, a phase change to `countdown`/`racing` and on timer expiry. Escape closes only the local picker and waiting panel (cancelling the challenge); the server-owned invite stays until an answer or a hide packet. The overlay backdrop is click-through (`pointer-events: none`), only the panel takes clicks.

After accepting, the server asks the challenger to build a route with `ke_duel_pick_route`. The client searches the road graph for a small flat straight: target 1/4 mile (402.336 m), fallback 1/8 mile (201.168 m), slope at most 1.5–3%, segment deviation from the chord 4–7°, lateral drift 4–8 m, runoff 40–60 m and at least 35 m of straight before the start for the grid. The reply goes as `ke_duel_finish` in the format `sx|sy|sz|fx|fy|fz|dx|dy|length|tier` (with `|seq=N` as the 11th field when the request carried `seq=N`); if there is no straight, `NONE` (`NONE|seq=N` when requested) cancels the duel. The picker is bounded by a 3.5 s deadline and caches the adjacency list per `minDriv` within the call. The server accepts lengths 150–1000 m and validates finite coordinates, `dz <= max(6, 3% of length)`, length against the chord and direction; `tier` in the reply is a client hint and is not verified on the server.

The full 26-field duel `ke_prepare` carries a shared start (`hasStart=1`, equal `sx/sy/sz` and `dx/dy`, slots 0 and 1, `mode=race`, `cp=0`, spheres and collisions off, repair/reset `freeze5`). The client gets `ke_race_format "duel"`, drops the track cache, sends neither `ke_track_submit` nor `ke_cp_total`, builds a normal route from start to finish without checkpoints, spawns the car immediately (no roulette) and teleports it to its grid slot after a short delay. The car stays frozen until `GO`; the server sends `ke_countdown` 3-2-1-GO, then unfreezes. The finish is checked by the route plane; the winner is announced in duel chat and does not enter `/top` or season points; the shared race results overlay is not shown for a duel and is hidden on `ke_stop`.

## Vehicle abilities

During a race the HUD shows a class ability bar (3–5 square slots) at the bottom between chat and the speedometer: an SVG icon, the `Alt+1…Alt+5` hotkey, a remaining-cooldown overlay and a tooltip with name/description. Clicking a slot calls `ke_use_ability(slot)`; `Alt+1…Alt+5` are bound to the `Kunetska Ability 1..5` actions in `keyboard_kunetska.diff`/`kunetska.json` (rebindable in controls). The server sends `ke_ability_roster` (`class|id:cooldown:remaining|...` or `off`) on `GO`, on `ke_ability_state_req` and after use; the client sends `ke_ability_state_req` when the HUD mounts and the race phase begins. `ke_ability_effect` (`nitro`/`shield`/`trampoline`) applies the local effect to the caster (`trampoline` launches the car at 25°), `ke_ability_denied` shows the denial reason, and `ke_target_debuff`/`ke_freeze_temp` apply effects to the target. The dashboard track mode switches between spheres and abilities: sphere modes restore client pickup generation/collection and hardcore distance debuffs, while abilities mode has no spheres. Pickups on the road are drawn as pictograms — a round dark plaque with a coloured neon glyph of the effect and a ground pad — instead of the old translucent spheres.

## Track cache

The server can send a ready race track with the `ke_track` event before `ke_prepare`: an `H` header and `C` chunks with `.trk` v1 lines joined by `~`, CRC32 and a limit of 64×16 KiB. The client assembles chunks by `race_id`, checks CRC, size and format, and applies `P`, `CP`, `START`, `FINISH`, `RADIUS`, `LENGTH` without `routePlanner` (route, checkpoints, grid, spheres, recovery, off-route and ring laps keep working as usual). For `ring`, start and finish come from the record and are not shifted.

Before applying, the client checks the map (`getMissionFilename`), format, rally surface, radius and start/finish coordinates from `ke_prepare`. On a mismatch, bad CRC, incomplete chunks or an unknown algorithm the cache is silently dropped and the route is built locally as before.

In `library` mode after a local build (context header `parts=0` or fallback), the client sends `ke_track_submit` once per race (an `H|race_id|parts|crc32|bytes` header and `C` chunks) with `P` resampled to ~8 m and `CP` checkpoints. The server substitutes the map and `ALGO`; in `generate` mode no `ke_track` arrives, the route is built locally and `ke_track_submit` is not sent. The submit context only lives until the next `ke_prepare`: when no fresh `ke_track` arrived for that prepare (or the header was malformed), the old `race_id` and cache are dropped. The random finish/start pickers understand the optional `avoid=` field from the server and avoid already used library and recent generated points. Without `ke_track` the route is built locally; without `avoid` the picker behaves as before. The `.trk` format and modes are in [contracts/track-cache.md](../contracts/track-cache.md).

## Sounds and notifications

The `ke_*.wav` sounds live in `art/sound/`. If a file is missing, the mod falls back to a built-in sound. On-screen messages and markers are drawn in the HUD.

The `/ke` HUD settings have a separate "Sphere sounds volume" slider (0–100%, step 5): it controls the `powerup` category — `ke_powerup.wav` and the `event:UI_Checkpoint` fallback (spheres, abilities, checkpoints, laps, boost and part of the bonuses) — without affecting `prepare/countdown/go/finish/penalty/disq/crash`. Default is 100%; at 0% the powerup sound is skipped without errors or log spam. Lua stores the value in `M._audio.sphereVolume` and persists it in `/settings/kunetskaEvents_sounds.json` (`sphereVolume`); bridges `ke_uiGetSphereVolume`/`ke_uiSetSphereVolume` (no-op stubs in `modScript.lua`), HUD module `hud/sounds.js` (`createSounds`), and the music slider works independently.

## Install and update

The installer packages `scripts`, `lua`, `art`, `ui` and `settings` in `Resources/Client/KunetskaEvents.zip`. The archive’s `info.json` records the `bundle_version` from the server’s `modules.json` at build time. Clients receive one archive for all modules.

To build locally without installing, run this from the repository root:

```bash
python scripts/build_client_zip.py artifacts/KunetskaEvents.zip
```

After a mod update, restart `beammp` and tell players to reconnect. The server serves the zip on join; until a player reconnects, they keep the old HUD.

If the HUD does not appear, check that the zip is on the server and ask the player to reconnect after the restart.

## LuaJIT limits

Client Lua runs under LuaJIT with hard limits: no more than 200 top-level `local` declarations and no more than 60 upvalues per function. The `kunetskaEvents.lua` file is checked by a script:

```bash
python scripts/check_lua_limits.py
```

The script counts top-level `local` declarations, estimates upvalues per function and runs the compile through `lupa.luajit21`. Tests: `python -m unittest scripts.tests.test_check_lua_limits -v`.

Add new state as table fields (`racePath`, `raceMusic`, `M`), not new `local` declarations. Otherwise the limit is easy to hit.

## See also

- [Races, derby and spheres](events.md)
- [In-game commands](commands.md)
- [Installation](installation.md)
