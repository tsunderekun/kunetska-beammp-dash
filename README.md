**English** | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

[![Version](https://img.shields.io/badge/version-v1.8.5-3B82F6)](docs/en/releases/v1.8.5.md)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)
[![License](https://img.shields.io/badge/License-MIT-2EA44F)](LICENSE)

A Flask dashboard for a BeamMP server and the `KunetskaEvents` mods for races, derby and spheres. The dashboard holds status, power, logs, chat, maps, time, mods, themes and a custom panel logo. The mod adds tracks, checkpoints, unified race configs, config-based race proposals and a HUD leaderboard.

The dashboard is built for a local network and locked behind login: Linux PAM accounts plus optional panel-only users with roles. There is no need to publish port `8080`.

The current version is `v1.8.5`: the `vote` car-pick mode plus a stabilization wave (power class and two-row HUD stats, readable picker cards, server event guards and frozen `car_pick_mode`, reliable command queue and journal rotation, dashboard CSP/security hardening, refreshed UI and screenshots). What changed and how to update: [docs/en/releases/v1.8.5.md](docs/en/releases/v1.8.5.md).

English documentation is canonical. The Russian docs are the original source; other languages are community translations.

![Server status](docs/screenshots/status.png)

## What is inside

- Web dashboard: server status, start and stop, logs and console, chat, maps, time of day, history and seasons, analytics, modules, mods, moderation, notifications, backups, roles, telemetry, statistics and Prometheus `/metrics`. A separate "Race settings" tab holds global race options that never go into race configs (countdown, ready-check, mod language, winter tyres, track library). Ten themes (Graphite, Ocean, Emerald, Motorsport, Violet, Liquid Glass, Material You 3, BeamNG Classic, BeamNG Modern and BeamNG Legacy), a custom panel logo, and a phone layout with bottom navigation for Status, Races and Logs.
- Server mod: `sprint`, `rally`, `ring` (2–5 laps over a road-graph loop), `drag`, `derby` and `heat_final` races, unified race configs (rules and pool characteristics), calendar snapshots, config-based race proposals, pre-countdown route validation with library fallback, swept checkpoint detection, global start countdown and ready-check, temporary 12-second ghosting at the start and after recovery, free repair after a mechanical breakdown, calendar auto-start with 2+ players online, car pool, random finish, checkpoints, spheres and class abilities, collisions, own time sync.
- Client mod: HUD leaderboard with a two-line race header and compact mode, isolated ring/elapsed timers, ready-check and vote progress, ability/boost timers, filterable result and track pickers, `/ke` settings groups, HUD opacity/scale and ability-bar position, race music, boost charges, race voting, duels, sounds and markers.

The race music library is an optional panel module (`dashboard/audio_module.py` and `dashboard/static/js/audio.js`). It is enabled by default; set `KUNETSKA_AUDIO=0` or omit `audio_module.py` and the rest of the panel keeps working with `/api/audio/*` returning 404.

## Themes

Pick a theme in System → Interface: Graphite (default), Ocean, Emerald, Motorsport, Violet, Liquid Glass, Material You 3, BeamNG Classic, BeamNG Modern or BeamNG Legacy. The choice is stored in the browser and applied to the login screen before the first paint. Graphite and the colour schemes keep square corners; Liquid Glass adds translucent surfaces with blur and light edges, Material You 3 uses tonal surfaces, state layers and raised cards, and both round the corners. BeamNG Classic follows the dense pre-0.39 BeamNG interface with tight 2–6 px corners and orange accents; BeamNG Modern follows the 0.39+ look with charcoal surfaces, soft 4–12 px rounding, light elevation and bright BeamNG orange on buttons; BeamNG Legacy is the light old BeamNG look with a blue-grey header, white panels, orange buttons and 0–2 px corners. Admins can upload a PNG, JPEG or WebP logo (up to 2 MB) in the same card; it replaces the stock icon in the sidebar and on the login screen and is stored in `dashboard/data/`.

## Quick start

If BeamMP Server is already installed:

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Installation from scratch, PAM, environment variables and updates are described in [docs/en/installation.md](docs/en/installation.md).

After installation the dashboard opens at `http://<server-ip>:8080`. System Linux accounts sign in through PAM. An admin can also create panel-only users with roles at System → Access → Users.

## Documentation

| Section | What it covers |
|---|---|
| [Installation](docs/en/installation.md) | Requirements, install, PAM, environment variables, update |
| [Docker](docs/en/docker.md) | BeamMP and the dashboard in one container |
| [Web dashboard](docs/en/dashboard.md) | Status, power, logs, chat, maps, time, mods, themes, logo, telemetry |
| [Races, derby and spheres](docs/en/events.md) | Configs, calendar, pool, checkpoints, finish, repair, spheres, race proposals |
| [Client mod and HUD](docs/en/client-mod.md) | Leaderboard, music, boost, voting, LuaJIT |
| [In-game commands](docs/en/commands.md) | Chat commands for races and duels |
| [UI audit](docs/en/ui-audit.md) | Playwright layout and accessibility check |
| [Architecture](docs/architecture/modules.md) | Modules, boundaries and the toggle model (Russian) |
| [Roadmap](docs/en/roadmap.md) | P0–P3: own stack, priorities and what we do not build |
| [Release v1.8.5](docs/en/releases/v1.8.5.md) | Vote stabilization, reliability, security and refreshed UI |
| [Release v1.8.4](docs/en/releases/v1.8.4.md) | Third car pick mode: voting |
| [Release v1.8.3](docs/en/releases/v1.8.3.md) | Checkpoint route matching fix |
| [Release v1.8.2](docs/en/releases/v1.8.2.md) | Sphere sounds volume and new race playlist |
| [Release v1.8.1](docs/en/releases/v1.8.1.md) | 3x3 car picker grid with shrink and scroll |
| [Release v1.8.0](docs/en/releases/v1.8.0.md) | Car picker with fixed configs, specs, previews and turns |
| [Release v1.7.0](docs/en/releases/v1.7.0.md) | Track ratings, player car choice and notification cleanup |
| [Release v1.6.2](docs/en/releases/v1.6.2.md) | Picker reliability, finish handling and LuaJIT headroom |
| [Release v1.6.1](docs/en/releases/v1.6.1.md) | Race settings, format reliability and nightly smoke |
| [Release v1.6.0](docs/en/releases/v1.6.0.md) | Unified race configs and config-based proposals |
| [Release v1.5.8](docs/en/releases/v1.5.8.md) | Dynasty FPS and event track loudness |
| [Release v1.5.7](docs/en/releases/v1.5.7.md) | Shared ring route and reliable checkpoints |
| [Release v1.5.6](docs/en/releases/v1.5.6.md) | Ring checkpoints from the grid start |
| [Release v1.5.5](docs/en/releases/v1.5.5.md) | Drag finish direction, rally runoff and ring picker fixes |
| [Release v1.5.4](docs/en/releases/v1.5.4.md) | Duel finish direction and stuck-duel fix |
| [Release v1.5.3](docs/en/releases/v1.5.3.md) | Single-sided map graph normalization for ring/rally |
| [Release v1.5.2](docs/en/releases/v1.5.2.md) | Ring/rally pickers on race-park maps, track library fill |
| [Release v1.5.1](docs/en/releases/v1.5.1.md) | P0 backend split, installer/Docker fixes, graph cleanup |
| [Release v1.5.0](docs/en/releases/v1.5.0.md) | Floating chat, named tracks, HUD palette, cleanup, fresh screenshots |
| [Friend settings](docs/friend-settings.md) | Player questionnaire: modes, rules, pool (Russian) |

## Architecture

![Two contracts: the BeamMP network and one runtime directory — BeamNG client, BeamMP server, runtime files, Flask dashboard and SQLite](docs/diagrams/01_runtime-files.en.png)

*Sources: `plugins/server/KunetskaEvents/main.lua`, `plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua`, `dashboard/events_api.py`, `dashboard/p0_core.py`, `docs/contracts/p0.md`.*

## Screenshots

![Race settings](docs/screenshots/race-settings.png)

| Status | Races |
|---|---|
| ![Status](docs/screenshots/status.png) | ![Races](docs/screenshots/events.png) |

| History and analytics | Modules |
|---|---|
| ![History](docs/screenshots/history.png) | ![Modules](docs/screenshots/modules.png) |

| System and access | Time of day |
|---|---|
| ![System](docs/screenshots/system.png) | ![Time](docs/screenshots/time.png) |

| Mods | Chat |
|---|---|
| ![Mods](docs/screenshots/mods.png) | ![Chat](docs/screenshots/chat.png) |

| Status on a phone | Races on a phone | History on a phone |
|---|---|---|
| ![Mobile status](docs/screenshots/status-mobile.png) | ![Races on a phone](docs/screenshots/events-mobile.png) | ![History on a phone](docs/screenshots/history-mobile.png) |

| Ocean | Liquid Glass | Material You 3 |
|---|---|---|
| ![Ocean](docs/screenshots/theme-ocean.png) | ![Liquid Glass](docs/screenshots/theme-liquid-glass.png) | ![Material You 3](docs/screenshots/theme-material.png) |

| BeamNG Classic | BeamNG Modern | BeamNG Legacy |
|---|---|---|
| ![BeamNG Classic](docs/screenshots/theme-beamng-classic.png) | ![BeamNG Modern](docs/screenshots/theme-beamng-modern.png) | ![BeamNG Legacy](docs/screenshots/theme-beamng-legacy.png) |

![Notifications form](docs/screenshots/notifications.png)

### HUD car picker and vote

| 3 models → 3 columns | 12 models → 3×3 with scroll |
| --- | --- |
| ![3 models](docs/screenshots/car-picker-3.png) | ![12 models](docs/screenshots/car-picker-12-scroll.png) |

![2 models → 2 columns](docs/screenshots/car-picker-2.png)

![Car vote → live counters](docs/screenshots/car-vote.png)

## Structure

```text
├── dashboard/
│   ├── app.py                       # Flask entry point, shared routes and background threads
│   ├── panel_api.py, server_control.py, mods_api.py, events_api.py,
│   │   track_api.py, map_vote.py    # domain API modules
│   ├── race_configs.py, race_proposal.py  # unified race configs and proposal watcher
│   ├── p0_backend.py                # compatibility facade over p0_*.py
│   ├── p0_*.py                      # SQLite/RBAC/audit, history, analytics, backups, modules,
│   │                                # calendar, presets, crash, mods, admin, scheduler, runtime
│   ├── audio_module.py, audio_store.py, notify.py, proxy.py, moderation.py,
│   │   game_admins.py, metrics.py, prometheus.py, mod_versions.py, track_library.py
│   ├── vanilla_power_ps.json, vanilla_transmission.json, vendor/
│   ├── requirements.txt
│   ├── static/                      # tokens, themes, JS modules, i18n, previews/placeholders
│   └── templates/                   # dashboard and PAM login
├── deploy/                          # installers, systemd example, Docker
├── docs/                            # docs, contracts, releases, diagrams, screenshots
├── plugins/
│   ├── server/KunetskaEvents/       # main.lua, modules.json
│   └── client/KunetskaEvents/       # Lua client, HUD app, sounds, input maps
├── scripts/                         # LuaJIT check, asset builders, UI audit, game smoke, tests, pack builders
├── .github/workflows/checks.yml     # CI checks
├── AGENTS.md                        # working memory for agents
└── README.md
```

## Important

- Do not publish `8080` to the internet without TLS and a proxy.
- Power buttons work through sudoers; the installer creates the rule.
- After a client mod update, restart `beammp` and ask players to reconnect.
- Client Lua runs into LuaJIT limits: 200 top-level `local` declarations and 60 upvalues per function. Details in [docs/en/client-mod.md](docs/en/client-mod.md).
- Mod and map previews are cached in `dashboard/cache/previews/` and are not committed.
- The panel logo is kept in `dashboard/data/`; the theme choice lives in the browser's `localStorage`.

## Documentation languages

- English: [`docs/en/`](docs/en/installation.md), this README.
- Russian: [`docs/`](docs/installation.md) and [README.ru.md](README.ru.md).
- Index: [docs/README.md](docs/README.md).

## License

MIT. You can take the code, change it and use it in your own projects as long as the copyright and the license text are kept. The full text is in [LICENSE](LICENSE).
