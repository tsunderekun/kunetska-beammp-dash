**English** | [Русский](../events.md)

# Races, derby and spheres

`KunetskaEvents` starts races and derbies, hands out cars, builds the route, and counts checkpoints and points. Settings live in the dashboard on the "Events" tab; chat commands are collected in [commands.md](commands.md).

## Start

The list has four modes: a normal race, derby, random race and random derby. A separate "Auto mode" button picks a race or derby itself and sets a random finish.

There is one start button. Before launching, the server checks online players, the car pool and the finish point, so an empty pool or a missing finish gives a clear error instead of a silent start. Stop is a separate button and works only during the countdown or the race.

Optionally you can enable ready-check: after the lineup is chosen and the start is pressed, players confirm readiness in the HUD. After 30 seconds those who are not ready are dropped; if fewer than two are ready, the race is cancelled. It is off by default.

You can select participants with checkboxes in the dashboard. The checked players get a car and count in the standings. The rest stay in free roam, and their spheres do not disappear.

The dashboard has ready-made race config cards: "Standard", "Friendly", "Hardcore", "Rally", "Drag", "Heat + final", "Abilities" and "Custom rules". A card applies a bundle of parameters at once (format, spheres, repair, resets, cuts, Ctrl-drag, collisions, checkpoints, DNF, readiness, countdown and finish) without changing the car pool, language or winter settings. "Custom rules" reveals the fine tuning of every parameter.

"Abilities" is a regular sprint with the standard rules, except that class vehicle abilities (`powerup_mode: abilities`) work instead of track spheres.

A rule set together with the selected car pool, classes, power and transmissions can be saved as a scenario under "My scenarios". A scenario card shows the pool and rule summary and lets you apply it, start it right away or delete it. Ready-made config cards above change only rules, while a scenario also switches the car pool.

The event calendar is a separate dashboard tab. It can schedule races (by scenario or format), free roam and custom events with a description, a start time and an optional end time; each event has an announcement lead time. A race starts the race at the scheduled time, while free roam and custom events are only marked started and announced in chat, regardless of the server phase. While a race event has not ended, it can be launched again with "Launch another race"; any started event can be finished manually with "Finish", and events finish automatically at their end time.

A race event has an opt-in "Auto-start with 2+ players" flag (`auto_start`, off by default). With it the scheduler starts the race at the scheduled time when the server phase is `idle` or `finished` and the fresh `players.json` snapshot has at least two players. While fewer than two players are online or the snapshot is stale, the event stays `pending` and waits, writing `calendar.wait_players` to the audit once; later it starts without a manual run. If the server is busy in another phase at the scheduled time, the event becomes `missed` as before. The flag is toggled on a pending event from its card (`POST /api/p0/calendar/<id>/auto-start`); free roam and custom events ignore auto-start.

## Race formats

The format is chosen in the dashboard rules and arrives in the HUD as a separate chip.

The KE chat and client message language is chosen there too: English by default, Russian can be switched in the dashboard. The server broadcasts `ke_language` and the HUD follows without a reconnect; a local `/ke` choice changes only the HUD.

- `sprint` — a normal race with the current rules.
- `drag` — a 1/4 mile (402 m) drag on an automatically found straight road. Start and finish are chosen by the plugin, spheres and boosts (including catch-up) are off, and there are no checkpoints.
- `rally` — rally: the stage surface (gravel or asphalt) is picked at random, the finish, start and route follow that surface, and car configs match the track (gravel configs are not used on asphalt and vice versa). The pool uses rally car configs only (the stock/beaten filter does not remove them), and checkpoints are on.
- `ring` — "Ring": a classic circuit with start and finish at the same point (the saved finish). A closed loop is built around the finish from the road graph, checkpoints are placed around the loop (3–6 per lap), and the random start is not used. Laps: 2–5 (default 3, the "Laps (ring)" dashboard setting, `ring_laps` in `pool_config.json`/`settings.txt`, `SET_RING_LAPS|N` command). A lap counts after all lap checkpoints and crossing the start/finish line (`ke_lap`); the finish is after the last lap. The HUD shows "LAP X/Y", the current lap timer and the best lap from the client-side `KunetskaRing` event.
- `derby` — a normal derby.
- `heat_final` — a qualifying heat followed by a final for the fastest. Details below.

`figure8` is excluded from the backlog: the server does not know the map geometry, and manual checkpoints for a single format are not worth it. It cannot be selected in the dashboard; old values safely fall back to a normal race.

### Heat + final

The mode is for lobbies that are too large for one interesting race. First everyone runs a heat under the current sprint rules. The server then takes the best: `N = max(2, ceil(participants / 2))`, capped at eight. The winner and the result are decided by the final.

With fewer than three starters there is no heat: it is a single race without a final. If fewer than two players finish, or fewer than two finalists remain online at the final start, the final is cancelled and the heat result stands.

There is a 10-second break between stages with a countdown. Chat shows who advanced, who is out, the final start time and warnings at 5, 3 and 1 seconds. Eliminated players stay in free roam: the server does not teleport them or touch their car. Joining the final from the finish area is not allowed.

The heat and the final (when it happens) are stored as two separate `heat_final` records. The stage is visible in the track label: "… · отбор" (heat) and "… · финал" (final), because the server labels are Russian. So the history table and notifications do not confuse the qualifier with the result. A player profile counts both stages as races; the event winner is the winner of the final record.

The final reuses the heat car. With a shared random start, finalists start from the same point. Without it, the server remembers the participants' pre-heat positions and puts the finalists back there. If the server cannot provide positions and there is no shared start, the final is cancelled with a message and the heat result stands. Changing the format in the dashboard mid-event does not affect the running heat+final.

Season points are awarded for the final result or for a single race; the intermediate heat scores nothing. If fewer than two drivers finish and the heat stands as the result, points are awarded from the heat.

## Car pool

The server picks one random car for everyone and fixes a concrete config. Each player gets a unique body color. So the model and config match, while the paint does not.

The pool consists of mod cars in `Resources/Client/*.zip` and 42 stock vehicles, including trucks and buses. The "stock / beaten only" checkbox removes drag, race and powerful tunes.

If an active zip mod adds configs to a stock model (`vehicles/<model>/*.pc`), they join that car's pool entry instead of becoming a duplicate mod. Power and transmission come from the mod's `info_<config>.json`; without data the usual filter rules apply.

### Winter tyres

Winter maps use a stock config pack `KunetskaWinterStock.zip` (protected system mod with `ke_winter_*` winter configs for stock models and stock-model overlays plus `ke_winter_*` tire parts with stronger grip) and one config pack per modded vehicle model, `KunetskaWinterMod_<model>.zip` (`1GazNexKV`, `ariahatch`, `bete86`, `cxseven`, `jena_passagier`, `kajzercolt`, `tenor70`). Each mod pack holds configs only for its own model and merges into that model in the dashboard; if the original vehicle mod is disabled, the pack is ignored. Source previews are copied as `ke_winter_<config>.jpg/.jpeg/.png/.webp`, each with a black snowflake and a thin white halo in the top-right corner. They are built with `scripts/build_winter_packs.py --game-dir <BeamNG> --client-dir <Resources/Client> --out-dir plugins/client/winter` (Pillow is required for previews) and are not stored in git: the zips in `plugins/client/winter/` are ignored and live in `Resources/Client/` on the server. The winter tyres mode is selected in the dashboard under "Заезд": `Auto by map`, `Always on (manual)` or `Always off`. In auto mode the winter map list is edited there too (BeamNG `Map` paths, one per line or comma-separated; `/levels/snowy_mountain/info.json` by default). The settings live in `pool_config.json` (`winter_tires_mode`, `winter_maps`); the dashboard writes `winter_tires=1/0` to `settings.txt` and sends `SET_WINTER_TIRES` on save and map change. The server picks only `ke_winter_*` configs, and they are hidden on normal maps. Config-pack mods with `ke_config_pack.json` merge into existing models instead of creating duplicates.

### Vehicle abilities

The dashboard "Races" section has a "Track mode" selector. It chooses what runs on the track: spheres (`Spheres: arcade`, `Spheres: hardcore`, `Spheres: mixed`, `Spheres: ???`), class abilities (`Vehicle abilities (class-based)`) or `Disabled`. Spheres and abilities are never on together; in derby the sphere modes use the separate derby sphere set, while the abilities mode uses class abilities.

In abilities mode each car has 3–5 active abilities with their own server-checked cooldowns. Passenger cars: `Nitro` (forward burst +55 km/h, 25 s), `Shield` (10 s protection from sabotage and the first ram, 45 s), `Freeze Rival` (freezes a rival for 2 s, 55 s), `Engine Misfire` (10 s misfire, 40 s), `Trampoline` (launches the car at 25° upward, 90 s). Pickups/vans: `Nitro`, `Shield`, `Engine Misfire`, `Fuel Leak` (15 s leak, 50 s), `Trampoline`. Trucks: `Nitro`, `Shield`, `Freeze Rival`, `Trampoline`. Buses: `Shield`, `Freeze Rival`, `Engine Misfire`, `Trampoline`. Offroad: `Nitro`, `Shield`, `Freeze Rival`, `Flat Tire` (55 s), `Trampoline`. Other: `Nitro`, `Shield`, `Freeze Rival`, `Trampoline`. Offensive abilities hit the best rival (or a random rival — dashboard setting); if the target is shielded the ability fails and its cooldown is not spent.

Abilities are available only during a race/derby (not drag) when the `powerups` module is on and "Vehicle abilities (class-based)" is selected; the server validates class, slot, phase, cooldowns and target shield, tracks per-player cooldowns and sends the roster/state to the HUD. Activate by clicking the HUD icon or with `Alt+1…Alt+5` (`Kunetska Ability 1..5` actions, rebindable in controls). The panel sits at the bottom between chat and the speedometer and shows the icon, hotkey and remaining cooldown seconds.

Pickups on the road (race modes and free roam) are drawn as pictograms: a round dark plaque with a coloured neon symbol of the effect and a ground pad. The old translucent spheres are no longer drawn. Free-roam "Pranks" remain a separate mechanic.

Dashboard filters:

- class: passenger cars, pickups and vans, trucks, buses, SUVs, other;
- power: minimum and maximum from the set 100, 200, 300, 500, 700, 900 hp;
- transmission: automatic, manual, CVT, DCT, sequential, other.

Data comes from `info_<config>.json`. If a car has no power data, the maximum filter keeps it and the minimum filter excludes it. Configs without transmission data are not filtered.

## The race

### Route and start

The finish is set by hand, picked randomly on a road or in a POI, or comes from a saved point. The finish point survives a server restart.

A random start is placed 1–4 km from the finish. Cars line up in a 2×N grid and face the start → finish route direction so they do not stand backwards. A 3–30 second countdown runs before the start; its length is set in the dashboard.

The first 5 seconds after `GO` use temporary ghosting: cars pass through each other. The client enables `obj:setGhostEnabled(true)` for its own car and every local `BeamNGVehicle` via `be:queueObjectFastLua`; the server sets `ghost_until` on participants and ignores contacts in that window. After 5 seconds ghosting is turned off; on `ke_stop`, `ke_disq`, leaving the map or a new `ke_prepare` it is cleared early.

### Checkpoints

Checkpoints are built along the real route, from 3 to 16 points. They do not let you cut the course.

A point is chosen at the straightest place in the window: at least 30 m from an intersection and without sharp turns for about 220 m ahead. If a turn is close, the point moves past it so you do not hit a 90-degree corner right after the trigger at speed.

If you reach the finish without passing every point, the HUD shows "Финиш закрыт: X/Y" (finish closed).

The client sends `ke_cp_total` after generating checkpoints and `ke_cp` on every pass. The server checks the order: a gap writes a `cut` incident and gives a penalty per missed checkpoint (`+10 sec` by default, capped at 6 missed checkpoints per event). A finish attempt without checkpoints (`ke_cut` and `ke_arrived`) is rejected while `cp_progress < cp_total` (2 second cooldown so the events do not double-penalize). The server also flags an impossible sector time between checkpoints (`> 150 m/s` with `dt >= 2` sec), an off-route shortcut (`ke_offroute` from the client: more than 40 m off the route while advancing 120 m along it) and an impossible forward route jump (more than `max(100 m, 150 m/s × dt)`). A route jump counts as one cut violation and the new distance is accepted immediately, so one jump is never penalized again and the sector baseline is reset. If a cut was already penalized, the next skipped checkpoint does not charge for the same checkpoint twice, and a repeated finish attempt without newly passed checkpoints does not charge for already covered checkpoints again. It applies to `sprint`, `rally`, `ring` and `heat_final`; `derby` and `drag` are excluded.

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

The class is visible on pool cards in the dashboard. At the race start it appears in the center of the screen together with the car name. For the last three seconds the card is replaced by the countdown `3 → 2 → 1 → GO`.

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

Returning to the checkpoint or starting grid in this mode gives 5 seconds of temporary ghosting: the player's car passes through rivals. The server sets `ghost_until = now + 5` on the participant and broadcasts `ke_ghost` with payload `pid|5`; clients enable `obj:setGhostEnabled(true)` on that player's cars and turn it off after 5 seconds. During the window the server ignores both the player's own hits and contacts against them.

There is also a reset limit: `0` disables the rule, `1-5` sets the allowed count, the default is `2`. After exceeding it comes a disqualification. Only server resets during a race count, without the start grace and sphere time windows.

When a mechanical part breaks completely — engine, gearbox, driveshaft or half-shaft, wheel or rim — repair and reset are free: no time penalty, no reset limit, no return to the checkpoint, no freeze, no disqualification and no derby score deduction. Partial wear and a flat or punctured tire do not count as a breakdown. After a free repair, the next ordinary repair follows the selected mode again. The "Free repair after a mechanical breakdown" toggle controls this (enabled by default): when it is off, a repair after a breakdown follows the selected mode, reset limit and derby points.

### Car recovery

When the car is stuck and Ctrl-drag is not allowed, the HUD "Recover" button or the `Y` key (the `Kunetska Recover` action, remappable in controls) can put it back during a race. The client sends `ke_recover_req`; the server allows recovery only in the racing phase for an active participant with a 5 second cooldown and answers with `ke_recover_ok` or `ke_recover_denied` (`not_racing`, `unavailable`, `cooldown`).

The car returns to the nearest safe point on the already-driven part of the route (the nearest segment behind the current progress) or to the last passed checkpoint/start, whichever is closer. It never moves forward along the route, so it cannot be used to cut the course. Damage is not repaired and speed is zeroed; recovery does not change penalties, the reset limit, repair counters or incidents. For 3 seconds after the teleport, off-route and telemetry checks are skipped. For 5 seconds temporary ghosting is enabled: the server sets `ghost_until = now + 5` and broadcasts `ke_ghost` `pid|5`; the client enables `obj:setGhostEnabled(true)` on its own car and other clients on that player's cars. While ghosting is active the server ignores `ke_player_hit` from and against the player, and the client does not send the hit itself. `state.json` participants carry a `recoveries` counter.

### Collisions

The server detects collisions by OBB. Modes: off, +10 second penalty, 2.5 second stop, disqualification. A separate "penalize both" checkbox punishes both the culprit and the victim.

Temporary ghosting works only in 5-second windows: at the start after `GO`, after car recovery and after a checkpoint/start return. In derby a ghost scores no ram points and cannot be rammed for points. Permanent ghosting, blue flags and auto-DQ for contact are not done. BeamMP does not provide server physics, a client message remains evidence, not proof; permanent collision rules come back only after a two-client prototype.

### Breakdowns

When the engine, driveshaft or half-shafts break completely, the player is eliminated automatically after the delay selected in the dashboard: 0, 5, 10 or 15 seconds, 10 seconds by default. That leaves time to press repair and fix the car for free; if the player does not, the DNF applies as before. With a 0-second delay the DNF fires on the first tick after the breakdown is detected, and the "Off" option disables auto-DNF entirely (manual elimination with `/dnf` remains). The "Eliminate on damage" toggle disables auto-DNF regardless of the selected delay.

## Race points

In a non-derby race, finishers receive season points by place: 1st — 10, 2nd — 8, 3rd — 6, 4th — 4, 5th — 2, 6th — 1, plus 1 finish point each. From 7th place on only the 1 finish point is awarded. DNF and disqualification score 0, bots are not classified. The points go into race history and are summed in the season table.

## Derby

In derby, points come from ramming and finish time, while repair removes them. The result is damage + time − repair.

Derby automatically enables a separate set of spheres: "ЯРОСТЬ" (ram ×1.5), "Ремонтный щит" (free repair), "Хроно-бонус" (+30 time), "Броня" (12 seconds of protection from sabotage), "Отжать очки" (steal points), "Стопор" (hold), "Поджог" (arson), "Трамплин" (ramp), "Прокол" (puncture) and "Таранный разгон" (ram acceleration).

## Race balance

Balance helps those who fall behind. A player accumulates up to three boost charges, and the bigger the leader's gap, the faster the accumulation: 10, 8 or 6 seconds per charge.

A charge is spent with the "БУСТ" (boost) button in the HUD or the `T` key. The key is rebindable in controls. An empty reserve answers with "Нет зарядов буста" (no boost charges).

The leader periodically gets a shield to hold first place. Balance is turned on and off in the dashboard and no longer requires checkpoints.

## Spheres

When BeamMP reports a vehicle position, the server checks the claimed sphere is nearby; derby hits use available vehicle positions and speed. Fallback checks apply when data is unavailable. This is a plausibility check, not anti-cheat: movement data still comes from clients.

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

In a race the night sphere spawns in hardcore, mixed and "???". Through the server time sync it turns on night for 20–30 seconds and restores the previous time. The server syncs the launch of the local `ke_night` track at 100% volume for every player; without the track installed, the time-of-day effect runs silently. If the `time` module is off, the server time effect does not run.

In a race the "Dynasty" sphere spawns in arcade, mixed and "???". It turns on evening (18:30) for 22 seconds and, if the local `ke_dynasty` track is installed, plays the `0:54–1:16` segment of "VILLIAN, madk1d — ДИНАСТИЯ". After it ends the time returns. With the `time` module off, the effect does not run.

In free roam "Night" and "Dynasty" also go through the server time sync: the client sends `ke_froam_time` (`night` or `dynasty`), the server starts night for 20–30 seconds or evening for 22 seconds and syncs the track for every player. The event is accepted only in free roam (not during a race, derby, duel, potato or intermission), with free-roam spheres enabled and with a per-player throttle. With the `time` module off, the effect does not run.

### Jokes in free roam

The "Jokes" tab enables auto-spheres in free roam. You configure the interval, radius, count and respawn, the pool "Jokes / Arcade / Mixed / Hardcore", and quick actions "Confetti for all", "Disco for all" and "Toss everyone".

Spheres are local to each player. They appear within up to 350 m along roads, disappear at the race start and return after the finish. The "Jokes" pool includes "Dynasty" and "Night", the "Arcade" pool includes "Dynasty". In free roam "Night" and "Dynasty" change the sky and time for everyone through the server time sync and launch the track; with the `time` module off, the effect does not run.

Spheres do not disappear before pickup. The interval only returns already collected spheres and does not erase standing ones. In hardcore there is targeted sabotage against a random player, and the shield blocks it.

## Mini-games

### Hot potato

A round lasts 45 seconds. If a player moves more than 150 m away from the holder, they are returned to the arena: a penalty teleport and a freeze.

### Duels

A 1×1 duel is started with `/duel Nick`, including after a completed race. A race, a duel and potato do not run at the same time. If the client does not answer the finish choice within 8 seconds, the duel is cancelled.

### Race proposal

Any player in the waiting state or after the finish can press "Propose race" in the HUD. Everyone gets a "Yes / No" vote with a timer and counters.

The vote runs 20 seconds. The threshold is a majority of online players, but not fewer than two votes. A vote can be changed. If the threshold is reached, a random race starts immediately. If time runs out and there are more "yes" than "no" votes, the race also starts; otherwise the proposal is cancelled.

No admin is needed. The server keeps a 60 second cooldown after the proposal closes and a 10 second limit on attempts from one player. During a race, duel or potato the proposal is rejected.

### Map change vote

In the lobby, next to "Propose race", the "Map" button opens the list of available maps (stock plus enabled mod maps, current one marked) and sends `ke_propose_map` to the server. The server reads the list from `runtime/map_options.txt`, which the dashboard keeps up to date.

The vote runs 30 seconds and passes only with 100% agreement of all online players: everyone must press "Yes"; any "No" or missing vote is not enough. A vote can be changed, and the proposer votes like everyone else. On success the server writes `runtime/map_request.json`, the dashboard schedules the map change with a 30-second restart (clearing the saved finish), and players get a chat message. Cooldown is 60 seconds and the per-player attempt limit is 10 seconds; during a race, duel, potato or another vote the proposal is rejected.

## See also

- [Client mod and HUD](client-mod.md)
- [In-game commands](commands.md)
- [Web dashboard](dashboard.md)
- [Format contracts](../contracts/race-formats.md) (Russian)
- [Release v1.1.0](../releases/v1.1.0.md) (Russian)
