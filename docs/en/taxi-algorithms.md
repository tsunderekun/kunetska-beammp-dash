# Taxi app algorithms and the TaxiDriver Reloaded UX reference

Updated: 2026-12-30.

## Scope and sources

The goal is to compare our solo mission model with how real taxi marketplaces work and decide what fits the game. Public descriptions and documentation were used, plus an independent static review of the TaxiDriver Reloaded archive by three agents: each returned only a description of logic, algorithms and UX without code lines; the mod's code, text and assets were not copied or used as a codebase.

- **Yandex.Taxi / Yandex Pro:** buffered (batched) order dispatching and maximising completed orders; route ETA rather than straight-line distance; driver priority and priority-point losses for cancellations/skips; rating over the last 300 reviews with unfair reviews filtered out; free and paid waiting, the "arrived" status; order chaining before the current ride ends; rider trip index.
- **Uber:** batched matching optimising total pickup time; surge pricing driven by local supply/demand imbalance; acceptance and cancellation rates over the last 100 requests; a Wait Time fee after a grace period (2–15 minutes depending on product); driver rating over the last 500 ratings with exclusions; cancellation and no-show rules.
- **Bolt:** fare estimate as base fare + minute rate + kilometre rate + dynamic pricing; the price is shown before ordering for the optimal route and ETA.
- **TaxiDriver Reloaded (public BeamNG page):** UX observations only — a gradually populated pool of 10–12 mixed orders sortable by fare, pickup distance, duration, income per minute and per kilometre; rush orders with extra pay and a tighter target; passenger mood in percent reacting to speeding, collisions, harsh manoeuvres and lateness; a detailed penalty list and a rating bonus of up to 15%; random events (cancellations, no-shows, destination changes, extra stops, tips); dedicated boarding/alighting screens and door animations; cargo weight and trunk opening; optional fuel/repair economy and a hired fleet.

## Real-world algorithms

- **Order matching.** The nearest driver is only a first approximation. Mature services use road-network ETA and batched matching to reduce average pickup time and empty driving; ties are broken by priority/rating. The driver sees a limited set of offers, not an endless feed.
- **Pricing.** Base + minutes + kilometres + a dynamic multiplier. Once a driver accepts, the price for that trip is fixed from the route and tariff; demand/surge multipliers depend on local supply/demand and are capped. Urgent/rush orders are a special case of higher pay for a tighter deadline.
- **Timers.** Arrival time (driving to A), the passenger grace period at the pickup point, and the transport time to the final point are separate. Late pickup or trip penalises score and rating; waiting beyond the grace period can be paid. Real apps avoid abruptly cancelling a ride and prefer penalties; cancellations and no-shows have separate rules.
- **Rating and satisfaction.** Driver rating uses a sliding window of reviews (for example, 300 for Yandex Pro or 500 for Uber), not an all-time average; a single bad review does not tank the rating, and reasons/unfair cases are filtered. Current client satisfaction is a separate value that changes during the ride with driving style, damage and lateness.
- **Cancellations and discipline.** Uber tracks acceptance and cancellation rates over the last 100 requests; Yandex lowers driver priority for cancelling after acceptance and for skipping offers, with cancellation after acceptance costing more than skipping. Passenger no-shows and rider-side cancellations normally do not penalise the driver.
- **Chaining and stops.** Large services offer the next order before the current trip ends (chaining) and support multi-stop rides; for a small game server this is a later step rather than the foundation.

## What we adopt

- **Shared order market with atomic acceptance** — a simplified batched-matching analogue for several players: one order, first accept wins, the others see the updated list. For a small online population this is fairer and simpler than greedy dispatch.
- **Route library and reuse** — like the race track cache: clients feed the shared `runtime/mission_routes.txt`, the server deduplicates and reuses routes instead of regenerating the world.
- **Gradual offers** — 1–3 offers spaced over time instead of 10–12 at once: it simulates a dispatcher and fits the compact HUD. Each card shows pickup/dropoff, POI labels, route length, ETA, fare and urgency.
- **Urgent orders** — a purple lightning label, a ×1.1–2.0 coefficient and shorter arrival (×0.65) and transport (×0.8×2.0 = ×1.6 of ETA vs ×2.0 for regular orders; canonical base ETA = `routeEtaFor(dist) = clamp(round(dist / 12), 10, 1800)` with `MISSION_TRIP_SPEED=12`, computed by the server from distance only; `clampRouteEta(eta, dist)` ignores input/saved eta; a 5 km route gets ETA=417 s, `trip_limit=834` s regular and 668 s urgent) limits. This is the game analogue of rush/dynamic pricing without a full surge market.
- **Fixed price after acceptance** — base + kilometres by the PS tariff × urgency coefficient; the price does not shrink as the target gets closer.
- **Timers.** Separate arrival time (from acceptance to pickup; expiry fails the order with `wait_timeout`, late pickup within the grace period gives a `late_pickup` penalty) and transport time after the loading doors close until arrival at the dropoff (unloading time is not counted): early arrival gives up to +15% score, lateness penalises score down to −50% and takes 1–2★ without aborting the order. This aligns with the reference's rush bonus and late penalty.
- **Satisfaction = order stars.** Start at 5★; damage >3%, harsh driving (`harsh`) and lateness reduce stars; stars set the fare multiplier; driver rating is the average over the rolling window of 1..5★ ratings (failures and 0★ count in mission/failure counters but never enter the rating window or `avg_stars`). The HUD has an explicit satisfaction indicator.
- **Penalties without needless aborts.** Taxi: the passenger leaves when damage exceeds `taxi_damage_limit` (default 50%, range 20..90; `passenger_left`). Delivery: damage does not abort the order and reduces pay by cargo condition (down to 0 at 100% damage; the order still completes as `completed`). This follows the "penalise with money/rating instead of cancelling the ride" principle.
- **Targeted doors/trunk and the dummy passenger** — part of the boarding/unloading scenario, without mandatory complex screens and without blocking the order when an animation is unavailable.
- **Order chaining, multi-stops, rare events, cargo weight, paid waiting and a rolling rating window** — already implemented as optional `mission_config.txt` settings: chaining (`chaining_enabled`), multi-stops (`multi_stop_enabled`), no-shows/address changes and client cancellation during pickup (`events_enabled`, `no_show_chance`), cargo weight (`weight_kg`, `cargo_weight_bonus_max`), paid waiting after arrival (`waiting_free_seconds`/`waiting_pay_per_sec`), and the rolling `rating_window` with `recent` history only for 1..5★ ratings (0★/failures do not enter the rating; see [contracts/missions.md](../contracts/missions.md)).

## What we do not adopt yet

- **Full batched matching and the Hungarian algorithm** — with 2–5 players the gain is not worth the complexity; the shared market with first-accept covers the core behaviour.
- **Zone-based surge and demand heatmaps** — the fixed urgency coefficient is enough for now; surge can come later as a capped setting.
- **10–12 offers, sorting and income per minute/kilometre** — the compact HUD needs 1–3 cards; extended sorting could move to the panel later.
- **Forgotten items, percentage passenger mood, fleet, fuel/repair** — interesting UX ideas from the reference, but separate large subsystems; chaining, multi-stops, rare events (no-shows, address changes), cargo weight and paid waiting are already implemented.
- **Unfair-review filtering** — the rolling `rating_window` and review history with reasons already exist; automatic unfair-review filtering is not done yet.

## Reference UX observations

The mod's public page describes a more "simulator" layer: a big sortable order pool, rush orders, percentage passenger mood with messages, random events, dedicated boarding/alighting screens, cargo weight requirements, optional fuel/repair economy and a hired fleet. What is valuable for us is not copying the UI or code but the principles:

- orders should be comparable (fare, pickup, ETA, income);
- urgency should be visually obvious and economically meaningful;
- the consequences of bad driving should be clear (a penalty/reason breakdown, not just a final number);
- waiting and lateness are different timers with different consequences;
- boarding/unloading is part of the scenario, but a missing animation must not break the order.

Our implementation remains independent: a different protocol, HUD and balance, with no borrowed code, text or assets from the mod.

## Three independent reviews of the reference

The TaxiDriver Reloaded archive was reviewed separately by three agents (logic, UI/UX, and a combined logic/UX analysis); their findings were returned as descriptions, not code. Common observations:

- **The reference logic is client-side and single-player.** A pool of 10–12 orders is built from quotas (delivery share, 2–3 multi-stops, 2–4 urgent), fills gradually with a ~1 ms per-frame budget and an 8 s limit per order, pauses 4–7 s after two failures and can fall back to a cached route from up to 96 per-map entries. Variety is kept by a 400 m grid, a 280 m end-point radius, a history of 20 pairs and 48 recent points; POIs projected to the road edge with a 60 m open-sky check are preferred. Pickup is 0.4–3.5 km, a ride 1–25 km, delivery 2–25 km.
- **Lifecycle and checks.** Stages are "search → pickup → boarding/loading → trip → stops → alighting/unloading → settlement". Arrival radius is 10 m for a passenger and 14 m for cargo/finish, speed at most 0.5 km/h; a 10 s stop wait resets on movement. The pickup deadline is 1.35× estimated time + 60 s clamped to 120–600 s; lateness does not close the order but adds a small capped percentage deduction and raises dissatisfaction. The urgent bonus of 22–42% expires after 72–86% of estimated time, but the ride continues.
- **Economy and quality.** The fare is base + minutes + kilometres, a rating bonus up to 15%, and cargo is 82% of the fare plus a weight bonus; passenger ride quality combines three measurable signals (speed, collision, harsh manoeuvre) with tolerances, cooldowns and merged episodes. Mood, stress and the final rating are separate values; the order score derives from accumulated deductions, while the profile rating is a separate average.
- **Events and persistence.** Random events (cancellations, no-shows, address changes, extra stops, tips, a police check, etc.) are off by default and chosen by a roll among triggered conditions. The current order, timers and queue are not restored across sessions; settings, profile, rating, shift history and the route cache are saved.
- **UX.** A phone shell with a dark theme and orange accent, an order card with comparable metrics and sorting, short dedicated boarding/unloading screens, a collapsible violation journal, a compact mode, clear consequences and confirmation of destructive actions. The mod has no built-in music player or radio station control — only sound notification groups.

**What is worth adopting (without copying code or layout):** client-side point selection preferring POIs, road checks and spatial pair variety; measurable violations with hysteresis and merged episodes; a transparent penalty journal with a forecast payout; a soft pickup deadline with a capped penalty instead of an instant failure; next-order chaining with mandatory server-side reservation; difficulty presets plus advanced settings; independent sound notification groups; unified server-side pause/timer rules.

**What not to copy literally:** a 10–12 card pool and phone shell inside the compact HUD; a five-second next-order popup while driving; a hidden random chance to forgive a penalty and probabilistic amplification by "character"; losing 30–45% of accumulated rating for one trip; forced alighting from accumulated stress without a clear warning; client-authoritative timers; fleet, AI driver, fuel/repair, physical cargo, police chases and LAN phone as separate heavy subsystems.

## Conclusions and next candidates

The current implementation already covers the core of real taxi mechanics: a shared market, a route library, urgent orders, a fixed price, separate timers, satisfaction, penalties, order chaining, multi-stops, rare events, cargo weight, paid waiting, a rolling rating window and driver discipline (acceptance/cancellation rate and priority). Priority for future work:

1. **Unfair-review filtering** — the rating window and review reasons already exist; the next step is excluding/adjusting unfair reviews.
2. **Optional zone-based demand/urgency** with a capped coefficient if more dynamics are needed, replacing the fixed urgency coefficient.
3. **Batched matching / ETA-based dispatch** for a larger online population — once the shared first-accept market no longer covers demand.
4. **Forgotten items, percentage passenger mood and extended economy** (fuel/repair/fleet) — only as separate toggleable subsystems.
5. **Extended offer sorting and income per minute/kilometre** in the panel — if more than 3 search cards are needed.
