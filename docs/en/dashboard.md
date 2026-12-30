**English** | [Русский](../dashboard.md)

# Web dashboard

The Flask dashboard controls the BeamMP server: it shows state, switches power, reads logs, sends chat and configures events. It is built for a local network and protected by login.

You do not need to publish port `8080`. If you need outside access, put a TLS proxy in front.

The dashboard and plugin share temporary state, commands and the event log in `Resources/Server/KunetskaEvents/runtime` (mode `0700`). Both processes must run as the same user. If `runtime` is unavailable, the dashboard and plugin look for the private `$XDG_RUNTIME_DIR/kunetska_events_runtime` (0700, owned by the current user, not a symlink); without it file exchange is disabled. Predictable `/tmp/kunetska_*` paths are no longer used.

## Login

System Linux accounts are checked through PAM. A session lives 12 hours. There is brute-force protection (behind a trusted proxy the limit keys on the right-most `X-Forwarded-For` hop), an `Origin`/`Sec-Fetch-Site` CSRF check and security headers, including phase 1 CSP (`script-src` and `style-src` still allow inline).

By default the installer allows the user who ran the installation; if `DASHBOARD_ALLOWED_USERS` is unset, the dashboard allows only its own process user. The list is set with `DASHBOARD_ALLOWED_USERS`. Details and PAM setup are in [installation.md](installation.md).

An admin can add panel-only users with roles at System → Access → Users. The roles are `admin`, `operator` and `viewer`. The password is stored as a hash in `kunetska.db`; these accounts are not Linux users. A local account does not need `DASHBOARD_ALLOWED_USERS`. If a local account has the same name as a PAM account, the local password wins.

## Status

The main page shows whether the process is alive, the current state and uptime, power controls, and the CPU, RAM and disk summary. Current players are in the Players card; the map and race phase stay on their own tabs (the Races nav item carries the race phase badge).

A separate “Load” card draws CPU, RAM and player sparklines for the last 30 minutes; all three lines use one theme accent colour. The sampler writes one point every 10 seconds to `dashboard/data/metrics.db` and keeps 24 hours; the API is `GET /api/p0/metrics?minutes=30`, available to viewers. There is no external chart library: the lines are inline SVG. CPU percentages are per core: 100% is one core, and the card shows the share of all cores next to the number.

### Metrics

`GET /metrics` returns Prometheus text: server state, CPU, RAM, uptime, players, module flags, time, race phase, the notification queue and disk. The endpoint is public, without a session, and carries aggregates only: no names, IPs, chat, race ids or webhook URLs. Prometheus and Grafana are not bundled; if you want long-term graphs, point your own instance at this endpoint. Short history stays in `metrics.db`.

## Quick actions

Clicking a player name in Online, history, moderation or the leaderboard opens a card: BeamMP ID, races/wins/podiums, best time, ban/mute/whitelist and quick actions. The card caches profile requests while it is open. Kick, mute and ban ask for a reason and duration in the panel's modal input (the duration is validated before sending), while unmute/unban and whitelist actions use the same confirmation dialog; the card does not use native `prompt()` or `confirm()`.

Power restart, map change with restart and config save use a 30-second countdown: chat warning, Cancel button, and a second restart is blocked. Cancel stops the restart only; files already written for the map/config stay for the next start.

The Race settings tab chooses the mod language: English by default, Russian can be switched and is stored in `settings.txt`. This is the KE chat and client message language, not the dashboard UI or Discord/Telegram notifications.

The dashboard interface language is chosen on the "System and access" tab in the "Interface" card (EN/RU/DE/ES/PT-BR/FR/PL); the sidebar no longer has a switcher.

The same card chooses the visual theme: BeamNG Classic by default, the colour schemes Graphite, Ocean, Emerald, Motorsport and Violet, and the full Liquid Glass, Material You 3, BeamNG Modern and BeamNG Legacy themes. The list is grouped into `optgroup` sections: BeamNG (Classic first, Modern, Legacy), full themes (Liquid Glass, Material You 3) and colour schemes (Graphite, Ocean, Emerald, Motorsport, Violet); a compact static swatch of the active theme sits next to the selector and is built on CSS variables. The choice is stored in `localStorage` (`kunetska_theme`) and applied before first paint on both the login page and the dashboard. Themes change only palette, radii, shadows and glass; logic and APIs do not depend on the theme.

BeamNG Classic follows the pre-0.39 BeamNG.drive interface: dense charcoal panels (#333 on #202020), nearly square corners (2–6 px), hairline borders and an orange accent. BeamNG Modern follows the 0.39+ interface: neutral charcoal surfaces (#1e1f22–#2a2c31), rounded cards and navigation (4–12 px), soft elevation, bright BeamNG orange and blue secondary accents. BeamNG Legacy is the light old BeamNG interface after the 0.8 launcher and the Options screen: white panels (#ffffff on #edf0f2), a blue-grey header and active navigation item (#4f7088), dark text, orange buttons (#e86a00) and nearly square 0–2 px corners; the console, chat and tables stay light, while the mobile bottom navigation is dark.

Liquid Glass is translucent glass over a dark backdrop: panels and cards keep a dense translucent fill with a thin light rim and a soft inner glow, while buttons and fields get a specular top edge and an accent glint on focus and hover. Backdrop blur stays only on chrome and overlays — the sidebar (only the open drawer on phones), the mobile top bar and bottom navigation, the floating chat, the modal card and toasts; cards, tables, the terminal and nested panes get only the dense fill, rim and sheen, and the modal dim layer stays a dense scrim without a second blur. Hover effects apply only on fine-pointer devices (`@media (hover: hover) and (pointer: fine)`), without swapping `background-image` or animating large outer shadows. Where the browser supports `corner-shape: squircle`, corners become superellipses; otherwise the plain `border-radius` stays. Under `prefers-reduced-transparency: reduce`, `prefers-contrast: more` or without `backdrop-filter` support the theme falls back to dense opaque surfaces, and `prefers-reduced-motion: reduce` turns off transitions and animations. At widths up to 900 px the fixed background (`background-attachment: fixed`) of Liquid Glass and BeamNG Classic becomes scrollable. Liquid Glass and Material You 3 use a more compact sidebar navigation so all items and section titles fit on 1280×800 screens.

The same card lets an administrator upload a custom panel logo: PNG, JPEG or WebP up to 2 MB. The file is picked with the “Choose file” button and the chosen name is shown next to it; the file input itself is visually hidden but stays keyboard accessible. The file is checked by its image signature and header, stored in `dashboard/data/` under a fixed name `brand_logo.png` / `brand_logo.jpg` / `brand_logo.webp` (override the directory with `KUNETSKA_BRAND_LOGO_DIR`). A custom logo replaces the login page and favicon icon and appears next to the server name in the sidebar only after it is uploaded, keeping the theme's rounding; without a custom logo the sidebar header shows only the server name. “Reset” removes the custom logo and returns the stock SVG icon on the login page. Upload and reset require the `admin` role.

### Players and moderation

The same page has a “Players” card: online name, BeamMP ID and a masked IP. `operator` can kick with a reason, ban, mute for a number of minutes or permanently, and lift a ban or mute; `admin` can also add to the whitelist. The IP is returned only to `admin`.

Bans, mutes and whitelist live in `Resources/Server/KunetskaEvents/moderation.json` (schema v3). The server plugin checks bans in `onPlayerAuth` and mutes in `onChatMessage`: a muted player cannot send chat or commands and gets a private notice at most once per 10 seconds. A ban wins over the whitelist, `admin`/`moderator`/`owner` bypass the whitelist, and a temporary entry carries an `until` timestamp. The file is read on every check, so a panel change applies without a restart.

Entries are marked as BeamMP ID or IP. IP bans are weak: several players behind NAT can share an address. Ban presets range from one hour to 30 days or permanent; minutes remain editable. Search filters bans, mutes and the whitelist in the browser.

Identity history is admin-only and learns from panel player polls and moderation actions. It keeps up to 1,000 ID and IP pairs; polling writes changes at most once a minute. A ban shows matches as a hint, not proof of evasion: an IP can be shared by different people.

Kick is delivered through the existing command file (`ADMIN|KICK|<pid>|<reason>`), so the panel does not need a second bridge. The whitelist is off by default; an empty whitelist cannot be enabled from the panel. Expired bans and mutes are removed every minute and written to the audit log as `moderation.expire`. Moderation POSTs are limited to 30 per minute per user or IP.

Every moderation action is audited. The notifications card can send `player.kick`, `player.ban`, `player.mute`, `player.unban` and `player.unmute` to Discord, Telegram or a webhook; they are off by default.

Power buttons change state as needed: start, stop and restart `beammp`. Before acting, the dashboard shows a confirmation with the player count. On the Status tab the duplicate sidebar power actions are hidden; they stay on other tabs.

## Logs and console

The log renders append-only so scrolling is not disturbed. Search runs over the last 150 lines and shows the match count. There is pause, command history and echo. The indicator shows `LIVE`, `ПАУЗА` (paused) or `НЕТ СВЯЗИ` (no connection). You can send commands to the BeamMP console from the dashboard. Commands are appended to `cmd.txt` (append protocol with the `cmd.txt.append` marker), the server reads them by offset and never renames the file; while the server is stopped a command is not queued (`server_down`), and commands left unprocessed at startup are kept in `cmd.txt.dropped-*` and logged as `cmd_dropped`.

## Chat

Chat is a floating widget rather than a separate tab. On desktop the button in the bottom-right corner opens a compact popup: the workspace reserves a right gutter so the button never covers buttons, links or fields, and toasts appear in the top-right corner. On phones chat is the fifth item of the bottom navigation, the floating button is hidden, and the panel opens above the navigation. The popup collects `[CHAT]` lines from `Server.log`, splits them into author, time and text, offers explicit quick announcement buttons (“Announce: restart in 5 min”, “Announce: restart in 1 min” and “Welcome”) and lets you send messages and announcements as the server. Messages sent from the dashboard are not duplicated. It closes with the minimize button, the same trigger again or `Esc`; while open the feed refreshes every 2.5 seconds. Toasts keep at most four messages, collapse duplicates, pause their timer on hover or focus, and have a 44px close target on touch screens; on phones they stay above the bottom navigation and do not jump when chat opens.

## Events

The "Events" tab starts races and derbies, selects participants, and configures the car pool, format and rules. The first screen holds the phase and launch/stop controls followed by compact "Race configs" rows. The "Fine-tune rules" section (config rules only, without global settings) with participants, "1×1 duels" and the "Roulette vehicle pool" live in collapsible `<details class="card ev-fold">` sections with a `summary` heading and chevron: they are closed by default and toggle instantly with no height animation, and every field, button, filter and its `id` works after expanding. Global settings live on a separate "Race settings" tab in the "Main" group right after "Events"; the Events tab keeps a hint with a button to it. Background polling does not rebuild the DOM when data is unchanged, so focus on buttons and checkboxes survives the 2–5 second ticks.

A config row is compact: name, type, one line of pool facts (format/classes/gearboxes/power/banger filter) and up to three key rule chips, plus an "Applied" badge after applying. The primary Apply and Start actions stay labelled (icon + text); Start is styled as the primary action only on the applied config. Secondary actions are compact icon buttons with `aria-label` and `title`: Save copy, Overwrite (own configs) and Delete (deletable configs only); built-in configs have no dead delete button. Starting with players online asks for confirmation, an empty server does not. A config load failure is its own state with a Retry button instead of an empty list. A new config name is entered in the form field with an inline field error; copying uses a modal input.

The "Race settings" tab keeps everything that is not part of a race config: the global start countdown (`countdown_sec`, 3–30 sec), ready-check before the start (30 sec), car choice (`car_pick_mode`: "Random from pool" / "Player choice" / "Vote"), the mod language, winter tyres (`winter_tires_mode`, `winter_maps`) and the "Track library" (`tracks_mode`, `tracks_max`, `tracks_dedupe`). Fields save immediately on change through `/api/events/pool`; applying a config, starting, a HUD proposal and the calendar leave these global settings unchanged. Solo missions are not toggled here: their only switch is the `missions` module on the "Modules & plugins" tab (see below); `/api/events/pool` has no `missions_enabled` key, and an extra key in old files is ignored. When a config is applied outside the tab, the panel notices the changed `config` in `/api/events/status` and refreshes the form and pool fields without dropping focus or unfinished input. For viewers both tabs show a read-only banner and disable fields and action buttons; status and track polling works on both tabs.

The track library is collapsed by default and shows counters in its summary. Inside are the mode (`library` "From library" or `generate` "Random"), the per-format limit (10/25/50/75/100, per surface for rally), and collapsible format groups with `active/limit` counters (rally has "Gravel" and "Asphalt" subgroups). Favourites and manual tracks stay pinned inside groups; limit-hidden tracks remain in the database and return when the limit is raised. Duplicate merging is always enabled. While the Events or Race settings tab is open and visible the list refreshes quietly every 4 seconds without overlapping requests or toasts, and only when data changes. Track row actions are compact icons: favourite star, Play and delete with confirmation. A track's meta line shows its rating: `{percent}% · {count} votes` or a neutral "No ratings yet", plus a "New" badge («Обкатка» in Russian) when there are fewer than three ratings. `GET /api/events/tracks` and the track detail return `likes`, `dislikes`, `rating_votes`, `rating_percent` (`0..100` or `null`) and `rating_new`. A library load error is shown inline inside the block with a Retry button.

A config stores rules and pool characteristics (classes, power, transmissions, beater filter); specific models are not saved in the config but selected globally in the pool and preserved when a config is applied — the config only applies its filters on top of the selected vehicles. The "Derby" format is chosen in the race format list; there is no separate derby launch mode. Manual finish and start controls are gone: before the start the panel checks online players and the pool, while the server picks a random finish on a straight road and the shared random start itself. A separate button stops the race. The "1×1 duels" block notes that challenges start from the HUD "Duel" button or `/duel Nick` → `/accept`.

The event calendar lives in its own "Calendar" tab. Desktop keeps two columns: the form on the left and the list on the right. At ≤1000px the "Upcoming" list comes first and the creation form opens from the "Schedule event" button. You can schedule a race by config (built-in or user), free roam, or a custom event with a description, start time, optional end time and announcement. A race event is created only from a config and stores a snapshot of its rules and pool, so later config edits or deletion do not change the scheduled run. Under the config selector a read-only "Format · Config: …" line and chips show that config's rules and pool; the format no longer looks like a grey disabled select. Form errors appear next to the field and move focus there.

Events are shown as cards under "Upcoming" and "Past": one status badge, one meta line and status actions. A race starts the race, while free roam and custom events are marked started and announced in chat without interrupting an active race. While a race event has not ended, its card has "Launch another race"; a started event has "Finish", and it finishes automatically when its end time arrives. Confirmations use proper copy ("Start event “…” now?", "Cancel event “…”?", "Event “…” will be deleted") and the dialog OK button is neutral/primary for reversible actions and danger-ghost for deletion. A calendar load failure offers "Retry" instead of an empty schedule.

By default, a calendar race waits for the organizer to click Start. It stays pending at the scheduled time and any scheduled chat announcement still goes out. To run a race without an organizer, select “Auto-start with 2+ players”. You can also toggle auto-start on a pending race card. After upgrading, check this flag on existing races.

"Race configs" unify read-only built-in configs and user configs: a user config saves rules and pool characteristics, lives in SQLite and goes through the same checks as a normal pool save. Built-in configs are immutable and can be saved as a copy; an operator can edit and delete owned configs, an admin can manage any user config.

The config Start button applies its settings and queues the race through the same path as a manual calendar run or an event auto-start. The calendar stores future events: time, config snapshot (`config_id`, `config_name`, `config_json`), announcement, `auto_start` flag, status `pending` / `started` / `missed` / `error`. The scheduler checks the calendar every 30 seconds and does not start a second race over an active one. Race auto-start is opt-in per event and requires two or more players online: while fewer players are present, the event stays `pending` instead of becoming `missed`, and the wait is recorded once as `calendar.wait_players`. A busy phase at the scheduled time still marks the event `missed`. If the server is stopped or the active phase snapshot (`ready`/`countdown`/`racing`) is stale (older than 15 seconds), auto-start neither starts the race nor marks the event `missed`: it stays `pending` and the audit gets `calendar.wait_server` once. A manual run and a HUD proposal in this situation are rejected with `server_down` or `state_stale`. In `idle` and `finished` the server does not rewrite `state.json` without changes, so an old mtime is normal there.

The rules set a reset limit: `0` disables the rule, `1–5` is the allowed count, the default is `2`. After exceeding it the player is disqualified. The rule is described in [contracts/fairness-reset.md](../contracts/fairness-reset.md).

The "Race settings" tab enables a ready-check before the start: 30 seconds to confirm, players who are not ready are dropped. It is off by default and is a global setting that configs leave unchanged. Contract: [contracts/ready-check.md](../contracts/ready-check.md).

The same tab has the "Car choice" selector (`car_pick_mode`): "Random from pool" (`random`, default), "Player choice" (`player`) or "Vote" (`vote`). In `player` each player takes turns picking a card from the filtered pool in the HUD before the start; in `vote` everyone votes at the same time for one shared car from a random list (up to 9 cards, live counters, and a leader run-off or random pick on a tie). The card shows the fixed config, its specs (power, weight, drivetrain, transmission, top speed, 0–100, torque, induction) and preview. For this the dashboard writes extended 12-field rows to `active_pool.txt` (`model|name|configs` plus 9 aligned metadata lists `hp|weight|drive|trans|top|accel|torque|induction|preview`): stock data comes from `dashboard/vanilla_stats.json` (generator `scripts/generate_vanilla_stats.py`), mod data from `info_<config>.json` and preview files inside the zips, including config packs and winter configs; when a mod's info files have no `Power`, power and missing specs are estimated from `.pc` parts and `jbeam` torque curves (shown as an estimate in the UI). The setting is global: race configs and calendar snapshots leave it unchanged. Active class, power, gearbox and banger filters limit the list of cars available for selection. `/api/events/pool` returns and accepts the `car_pick_mode` key; the dashboard writes it to `pool_config.json`/`settings.txt` and sends `SET_CAR_PICK_MODE|random|player|vote` to the server. The change saves at once, but a picker or vote already running follows the mode frozen at the race start; the new mode applies to the next race (retries and the `heat_final` final keep the current race's mode). Details: [events.md](events.md).

The full description of modes, formats, rules and spheres is in [events.md](events.md).

## Work

The menu has two separate items: the "Work" tab (`nav-tab-missions` / `#pane-missions`) shows only statistics — the summary (total missions, completed, failed, earnings, average rating, average distance, drivers), recent missions, top drivers and a stats refresh button. When the "missions" module is off, this tab shows a banner saying the Solo missions module is off and asking to enable it in the Modules tab, restart the server and reconnect clients; with `pending_restart` it adds that the changes take effect after a BeamMP restart and client reconnect. Saved statistics stay visible. A load error offers Retry; an empty database shows "Миссий пока нет" / "Водителей пока нет" (no missions / no drivers yet). The summary, history and top list come from the `mission_results` table in SQLite through `GET /api/p0/missions` (see [contracts/p0.md](../contracts/p0.md)); `runtime/mission_stats.json` is separate server-side driver profile stats for the HUD and is not used by the tab.

The "Work settings" tab (`nav-tab-mission-settings` / `#pane-mission-settings`, i18n key `nav.mission-settings` in all 7 languages, same icon as race settings) contains the `#p0-missions-settings` card with all Work settings (vehicle classes for taxi and delivery, offer/active mission timeouts, mod vehicle classes with manual overrides), a read-only banner for `viewer`, Retry and Save buttons, a note and a separate config refresh button. Settings are read and saved through `GET`/`POST /api/p0/missions/config` (written to `mission_config.txt` next to `settings.txt`; operator/admin can save, viewer can only read). Loading is separate: `onShowMissions` loads statistics, `onShowMissionSettings` loads config; saving happens on the "Work settings" tab.

## Modules and plugins

The "Modules & plugins" tab shows the `KunetskaEvents` registry (dependencies, versions, state and restart policy) and module presets; below that, admin-only, is the `Resources/Server` server plugins card with upload, enable, edit and delete. There is no separate "Server plugins" tab. `powerups`, `history`, `time`, `hud` and `missions` can be disabled; `race` and `admin` remain on. In the registry table enabled modules show one state badge, warnings (`Waiting for restart`, `Degraded`, etc.) appear next to it, and "Always enabled" is not duplicated in the actions column. The bulk-selection strip appears only for admins and after a module is selected, and a registry load error offers Retry instead of an endless loading row.

A toggle writes `modules.json` and `modules.runtime`. `powerups`, `time`, `hud` and `missions` apply after a BeamMP restart and client reconnect; `history` applies immediately: ingest stops, History endpoints return 409, data and offset are kept. The `missions` module is the only switch for solo missions: with `missions=0` the server ignores all mission handlers and does not tick active missions, the client receives `missions=0` in `ke_modules` and blocks the HUD Work screen, the "Work" tab shows a banner, and the stats in `runtime/mission_stats.json` and `mission_results` are kept. The flag contract is in [contracts/modules-runtime.md](../contracts/modules-runtime.md).

When `time` is off, the time card is unavailable and POST `/api/time` returns 409 `module_disabled`. Turning off `hud` hides the leaderboard and other panels except for three prompts: ready-check, car selection and car voting. All three work on the first race after connecting.

## History and seasons

The "History and seasons" tab shows recent races: format, winner, participants, time and stop reason. The same tab has the season table, player profiles with best times, and incidents in one card with "Feed" and "Table" modes. The leaderboard sums race points and solo mission points from `mission_results` in both the overall standings and the active season. Compact jump links at the top ("Analytics", "Standings", "Race history", "Players", "Incidents") move straight to the needed block without scrolling the whole sheet.

The panel flags implausible results: a short finish, a time far below the track and format median, or many cuts or resets. The badge is a hint, not proof, and does not disqualify anyone. Thresholds are constants in `dashboard/p0_history.py`; for an even sample, the median is the average of the two middle values.

History keeps the original `вручную` marker for a manual finish; the “finish set manually” translation affects notifications only.

The "Analytics" card computes KPIs for 7/30/90 days: races, average duration, sessions, retention, incidents per race, DNF/DQ, formats and leaders. Retention is computed for 7 and 30 days only. The metrics are live and use existing tables; the API itself reports the limits of each calculation.

History is read from SQLite; incidents, contacts, resets, cuts and DQ come from the server NDJSON log and survive a dashboard restart. The log grows to 8 MB and rotates into a separate generation `events.ndjson.<epoch>-<seq>`; old generations are kept until both cursors (history and notifications) pass them. Rotation happens only between races so a `race_start` / `race_end` pair stays in one file. History and notifications are advanced by the shared background ingest every 5 seconds. If the server restarted mid-race, an unclosed `race_start` is closed at startup with a `race_end` carrying reason `server_restart` and empty results.

## System and access

The "System and access" tab is split into four sub-tabs: "Interface", "Status and notifications", "Releases and files" and "Access". The switcher at the top is a `role="tablist"`: `role="tab"` buttons carry `aria-selected`/`aria-controls`, the `role="tabpanel"` panels hide via `hidden`; Left/Right arrows, Home/End and Enter/Space work, and the roving tabindex skips hidden or role-unavailable sub-tabs. "Interface" is open by default; switching is instant with no height animation. "Interface" holds language, theme, swatch and logo; "Status and notifications" holds failures, backups, notifications and restart/backup schedules; "Releases and files" holds bundle versions, snapshot/rollback and the shared client mods/integrity table; "Access" holds `admin` / `operator` / `viewer` roles, in-game permissions and audit. The old top anchors ("Interface", "State", "Releases and files", "Access") are replaced by sub-tabs, while card and group `id`s stay for links and jump navigation. The mod table and the audit trail scroll inside their cards with a sticky header instead of stretching the whole tab. The two role editors are labelled explicitly: the "PAM and RBAC" table changes system account roles and shared overrides, while "Local panel accounts" creates and manages local accounts; PAM users are listed there for reference only.

Under Access → Game permissions, a dashboard admin can enter a BeamMP ID or select an online player. The list is stored in `Resources/Server/KunetskaEvents/admins.txt`, one ID per line; changes apply without restarting the server. An empty list leaves the command cooldown in place instead of denying commands.

Crash-loop events and pre-crash snapshots are shown separately: config, KunetskaEvents settings, mod manifest and log tail. The “Scan” button refreshes crashes and snapshots on demand. There is a mod integrity baseline: `ok`, `changed`, `missing`, `unknown`. Archive SHA-256 hashes and versions are cached in `dashboard/data/mod_manifest_cache.json` by size and mtime, so repeated checks and dashboard restarts do not rehash every zip; the first scan waits up to 60 seconds.

Bundle versions are managed there too: the current version and hashes of `main.lua`, `modules.json`, `settings.txt` and the client zip. You can take a manual snapshot, roll back to it and delete an old snapshot. There are no automatic update downloads.

Before every restart the panel initiates, it takes an automatic backup: power control, `restart-schedule`, a config save with the restart flag, mod and plugin upload or removal, and a bundle rollback. The archive format is the same as a manual backup, the file name carries an `auto` marker and the backup list shows an "auto" badge. Only the five newest automatic copies are kept; they never remove manual backups or bundle snapshots. Client zips are not part of the automatic archive, use a manual backup with the full archive for them. If the archive cannot be written, the restart is still planned: the reason goes to the dashboard log, the audit trail and the notifications.

A viewer gets true read-only access: the sidebar and mobile topbar show a role badge, Events and Race settings show a read-only banner, launch/stop buttons and rule and global setting fields are disabled, and the calendar's "New event" form is replaced by a banner while the event data stays visible. An operator runs races, moderates players, sends chat and reads logs, history and analytics. Everything that manages the server — `ServerConfig.toml`, notifications, backups, snapshot/rollback, server plugins, client mods, modules, power and restart, roles and the audit trail — needs `admin`.

### Notifications

System → Status and notifications → Notifications sends server events to Generic JSON, Discord and Telegram at the same time; targets are enabled independently. The card stores the webhook or bot settings, per-event switches, an optional proxy (`http`, `https`, `socks5`, `socks5h`), a test button and the delivery status. Event switches are grouped into Players, Server, Races and System sections: each group has a master toggle, a counter shows “Enabled N of 15”, and delivery status is rendered as chips (queue, sent, failed, last success and targets). Webhook URLs are checked before sending: only public `http`/`https` addresses without userinfo and without local/private IPs are allowed, and redirects are not followed. URLs, tokens and proxy passwords are masked. A race finish arrives once with the final standings, and a manual finish is shown as “finish set manually”. Setup details, payloads, race fields and limits: [notifications.md](notifications.md).

## Maps and time

The map is picked with a preview. Time of day is set through `KunetskaEvents`: the server sends `ke_time_sync`, clients apply the time, `play` and `dayLength`. ChronosMP is not needed.

Time can be frozen and unfrozen, the day length can be set (900 / 1800 / 7200 / 86400 seconds, default 1800), and clients can be force-synced. Large time jumps require confirmation. The time base and settings survive a server and dashboard restart.

The time contract and fields are in [contracts/time-v2.md](../contracts/time-v2.md).

## Mods and plugins

Mods and plugins are enabled and disabled as a list. You can upload a `.zip`, make a backup, sync a folder through a diff, and clear the player cache through a `.bat`.

Map and mod previews come from zip mods, stock maps and cars. If there is no image, an SVG placeholder is shown. The preview cache lives in `dashboard/cache/previews/` and is not committed.

The mod list shows `version`, `author` and `title` from the archive’s `info.json`. When versions differ, a warning under `KunetskaEvents.zip` shows the server version. A dash in the version column means the client version is unknown. Rebuilding the archive records the version from `modules.json` at build time.

“Check updates” compares the GitHub Releases tag for `tsunderekun/kunetska-beammp-dash` with the server’s `bundle_version`. The result is cached for six hours. The request uses the notification proxy when configured. It never downloads or installs anything.

### Local music

Music lives in an optional panel module: `dashboard/audio_module.py` registers the `/api/audio/*` blueprint and `dashboard/static/js/audio.js` drives the card. The module is enabled by default and `deploy/install.sh` copies both files. If `audio_module.py` is not installed or `KUNETSKA_AUDIO=0` is set in the panel environment, the core panel and the rest of the API keep working, `/api/audio/*` returns 404, and the “Race music” card stays hidden. `KunetskaMusic.zip` is still built by the module from `audio_store.py`.

The “Race music” card in the mods tab is a local library. It accepts `.ogg` and `.mp3` files, up to 60 MB each and 400 MB total. Tracks are stored in `dashboard/data/audio/` and packed into a separate client mod, `Resources/Client/KunetskaMusic.zip`.

- `Заезды` becomes `art/sound/race/race_NN.<ext>`; the playlist plays in upload order.
- `Ночь`, `Династия` and `Сфера ???` become `art/sound/ke_night.<ext>`, `ke_dynasty.<ext>` and `ke_mystery.<ext>`; one track per slot, a second upload replaces it.
- The archive is rebuilt from the manifest and never edited in place. Deleting the last track removes the zip.
- Upload and rebuild need `operator`; delete and clear need `admin`.
- Players must reconnect to receive the new zip. The panel does not restart BeamMP unless `restart=true` is sent explicitly.

No audio ships with the repository. The night and dynasty effects work without a track; the race HUD shows `♪ нет треков` instead of a broken player.

## Telemetry and statistics

The Telemetry tab shows session statistics and nominations: mileage, top speed and crash count, plus a crash kill-feed. In game `/stats` returns the same data. Empty states explain that data appears after the first laps and crashes; nomination cards use normal theme tokens without emoji or inline colours.

## Mobile version

At 900px and below the sidebar moves off-screen and opens from the top menu button or the bottom “More” button. A fixed top bar shows the section name, a role badge and server status, and a bottom quick nav offers Status, Races, Logs, Chat and More; Chat opens and closes the floating chat panel, while the floating button is hidden on phones. The active tab stays highlighted when a section is picked from the drawer too. The bottom nav respects `env(safe-area-inset-bottom)`, content gets bottom padding, and toasts and the restart banner sit above it.

Status collapses to one column: the status rail, metrics and player list wrap, and long addresses and names break inside their cards. Races stack the phase, compact config rows (labelled primary actions, secondary icon buttons with `aria-label`/`title`, touch targets at least 44px), then collapsible rules/participants, duels and vehicle pool sections; Race settings holds the global settings, winter tyres and the collapsed track library; the vehicle pool goes one card per row. System sub-tabs scroll horizontally with an edge fade and never cause horizontal overflow. On mobile Calendar shows the event list first and opens the form with the “Schedule event” button. Logs fill the height between the top bar and the bottom nav, long lines wrap inside the terminal, and the command field and send button stay reachable. Inputs and selects use 16px text so iOS does not zoom the page, modals are constrained to the viewport and scroll inside. Tables and closed settings disclosures do not stretch the page horizontally: at 320–390px `scrollWidth` matches the screen width, and wide tables scroll inside their own container.

The interface language is chosen in System → Interface as described above; it applies to navigation, the main screens and their dynamic labels, while server text, logs, HUD and user-entered content are not translated. Toast texts (including `p0Toast`) and dynamic error messages with placeholders such as `{value}` are covered in all 7 locale dictionaries; placeholder templates are translated in `i18n.js` by regular-expression patterns.

## Styling

The palette, buttons, badges, meters and forms live in `dashboard/static/css/tokens.css`; the default Graphite palette and its legacy aliases live there too, and `app.css` no longer keeps a palette copy. `login.html` keeps only a synchronized fallback in case `tokens.css` is unavailable. New elements should use these tokens so the dashboard does not drift in color. Card, row and badge corners use `--radius-panel`, `--radius-card`, `--radius-chip` and `--radius-small`: the Track library card is rounded in the full themes, square in Graphite and the colour schemes, and nearly square (0–2 px) in BeamNG Legacy.

Secondary actions in cards and rows (refresh and retry, closing modals, clearing and deleting, showing AuthKey) use compact icon-only `.btn.btn-icon` controls: a 16px inline SVG in `currentColor`, a translated `title` and `aria-label`, and a 44×44px touch target on mobile. For race configs Apply and Start keep visible labels (icon + short text), while secondary Save copy, Overwrite and Delete are compact icons with `aria-label` and `title`; confirm dialogs, save and form upload actions stay text buttons.

Headings: every tab has one `<h1 class="page-title">` naming the section; the panel brand in the sidebar is not a heading. Navigation group titles and stat labels use sentence case, without `text-transform: uppercase`. Transitions list concrete properties (no `transition: all`); the mobile top bar has a background-colour fallback when `backdrop-filter` is unsupported.

The floating chat is part of the same panel chrome and uses the card tokens; its panel is listed with the other cards in `tokens.css` so Liquid Glass and Material theme it too. The audit trail and the client-mod list are fixed-height scroll areas inside their cards. Motion is restrained: a busy button shows a spinner and `aria-busy`, disabled buttons stay readable, hover applies only on fine-pointer devices, and `prefers-reduced-motion` turns off toast, modal and drawer transitions. Themes and their palettes are kept; per-theme status aliases map success and danger roles to one source each.

The panel markup stays in `dashboard/templates/index.html`, with only a small inline bootstrap for the Jinja role value. Styles live in `dashboard/static/css/app.css`, and the logic is split into classic scripts: `dashboard/static/js/app-core.js`, `app-status.js`, `app-mods.js`, `app-logs.js`, `app-events.js`, `app-mobile.js` and `app-system.js`. They load in order at the end of `body` and share the global scope; `tokens.css`, `p0.css`, `i18n.js`, `p0.js` and the optional `audio.js` stay separate files.

The Python side is split into domain modules around the thin `dashboard/app.py` entry point: guard/CSRF/headers/errors and shared paths stay there, while routes and logic live in `panel_api.py` (login, status, metrics, branding, notifications), `server_control.py` (server, restart, time, maps, chat, logs, config), `mods_api.py` (mods, plugins, previews), `events_api.py` (KunetskaEvents and telemetry), `track_api.py` (track library), `map_vote.py` (map vote), `race_configs.py` (built-in race configs and summaries), `race_proposal.py` (race proposal request watcher), `events_journal.py` (shared event journal reader) and `events_state.py` (`state.json` freshness and server process state). `p0_backend.py` is a thin compatibility facade over the `p0_*.py` domain modules (`core`, `history`, `analytics`, `manifest`, `backups`, `modules`, `calendar`, `presets`, `crash`, `mods`, `admin`, `scheduler`, `runtime`); it forwards attribute reads and writes, so existing imports and `mock.patch` targets keep working. Modules register routes via `register(app, deps)`, and `dashboard.app` re-exports their names for existing imports and `mock.patch`. `deploy/install.sh` copies every module.

## See also

- [Installation and authorization](installation.md)
- [Races, derby and spheres](events.md)
- [UI audit](ui-audit.md)
- [Release v1.8.6](../releases/v1.8.6.md) (Russian)
- [Roadmap](roadmap.md)
