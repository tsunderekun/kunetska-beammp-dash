[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

<p align="center"><img src="docs/logo.svg" alt="Kunetska logo" width="128" height="128"></p>

# Kunetska BeamMP Dashboard & KunetskaEvents

[![Version](https://img.shields.io/badge/version-v1.8.6-3B82F6)](docs/en/releases/v1.8.6.md)
[![CI](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml/badge.svg)](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml)
[![License](https://img.shields.io/badge/license-MIT-2EA44F)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)

A self-hosted web dashboard and race-event mod suite for BeamMP servers in BeamNG.drive: server status and power, logs and chat, maps and time of day, race configs and calendar, track library, RBAC, notifications, plus the `KunetskaEvents` server and client mods for races, derby, spheres and duels.

The dashboard is built for a local network and protected by login: Linux PAM accounts and optional panel-only users with roles. Do not publish port `8080` to the internet without TLS and a reverse proxy.

## Features

- **Web dashboard:** server status and power, logs and console, floating chat, maps and time of day, history, seasons, analytics and telemetry, modules and mods, moderation, backups, notifications, Prometheus `/metrics`, roles and access. Ten themes with BeamNG Classic by default, a custom panel logo, and a phone layout with bottom navigation.
- **Server mod (`KunetskaEvents`):** `sprint`, `rally`, `ring`, `drag`, `derby` and `heat_final` races, unified race configs and calendar snapshots, config-based race proposals, pre-countdown route validation with library fallback, swept checkpoints, ready-check, countdown, temporary 12-second ghosting, repair and DNF rules, spheres and class abilities, duels, track ratings and cache, time sync.
- **Car choice and HUD:** `car_pick_mode` with three modes (`random`, `player`, `vote`), a HUD car picker with fixed configs, previews, power class, two-row stats and 30-second turns, a live car vote with a tie rerun, HUD leaderboard, result and track pickers, music, boost, recovery, abilities, sounds and markers.
- **Solo missions:** the Work screen in the HUD runs taxi and delivery jobs on a shared order market (up to three offers arriving gradually, accepted by order id), with a map-bound route library, Work settings in the panel (vehicle classes, timeouts, mod class overrides), power-based taxi fares, a 5-star rating, a passenger dummy, local driver radio and a GPS route with a target marker. The Work tab in the dashboard shows a summary, recent missions and top drivers; the `missions` module on the Modules & plugins tab is the only on/off switch.
- **Optional music module:** the race music library is an optional panel module (`dashboard/audio_module.py`, `dashboard/static/js/audio.js`). It is enabled by default; set `KUNETSKA_AUDIO=0` or omit `audio_module.py` and the rest of the panel keeps working with `/api/audio/*` returning 404.

## Quick start

If BeamMP Server is already installed on Linux (Debian/Ubuntu installers use `apt-get`, `systemd` and `screen`):

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Installation from scratch, PAM setup, environment variables and updates are described in [docs/en/installation.md](docs/en/installation.md). Docker deployment is described in [docs/en/docker.md](docs/en/docker.md).

After installation the dashboard opens at `http://<server-ip>:8080`. System Linux accounts sign in through PAM. An admin can also create panel-only users with roles at System → Access → Users.

## Documentation

- [Documentation index](docs/README.md) — all user guides, development notes, architecture and contracts.
- [Installation](docs/en/installation.md) · [Docker](docs/en/docker.md) · [Web dashboard](docs/en/dashboard.md)
- [Races, derby and spheres](docs/en/events.md) · [Client mod and HUD](docs/en/client-mod.md) · [In-game commands](docs/en/commands.md)
- [Notifications](docs/en/notifications.md) · [Roadmap](docs/en/roadmap.md) · [UI audit](docs/en/ui-audit.md) · [Game smoke test](docs/en/game-smoke.md)
- [Architecture](docs/architecture/modules.md) (Russian) · [Contracts](docs/README.md#architecture-and-contracts) (Russian)
- [Release notes v1.8.6](docs/en/releases/v1.8.6.md) · [Changelog](CHANGELOG.md)

English documentation is canonical; the Russian docs in `docs/` are the original source. Architecture notes and protocol contracts are Russian-only. The non-English READMEs are community translations.

## Screenshots

![Server status](docs/screenshots/status.png)

| Races | Race settings | History |
|---|---|---|
| ![Races](docs/screenshots/events.png) | ![Race settings](docs/screenshots/race-settings.png) | ![History](docs/screenshots/history.png) |

| Ocean | Liquid Glass | Material You 3 |
|---|---|---|
| ![Ocean](docs/screenshots/theme-ocean.png) | ![Liquid Glass](docs/screenshots/theme-liquid-glass.png) | ![Material You 3](docs/screenshots/theme-material.png) |

| Car picker | Car vote |
|---|---|
| ![Car picker](docs/screenshots/car-picker-3.png) | ![Car vote](docs/screenshots/car-vote.png) |

More screenshots of modules, system, time, mods, chat, notifications, themes and mobile layouts are listed in [docs/README.md](docs/README.md).

## Architecture

![Two contracts: the BeamMP network and one runtime directory — BeamNG client, BeamMP server, runtime files, Flask dashboard and SQLite](docs/diagrams/01_runtime-files.en.png)

*Sources: `plugins/server/KunetskaEvents/main.lua`, `plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua`, `dashboard/events_api.py`, `dashboard/p0_core.py`, `docs/contracts/p0.md`.*

The server mod and dashboard exchange state, commands and the event journal through `Resources/Server/KunetskaEvents/runtime` (mode `0700`) with a private fallback when the runtime directory is unavailable. Protocol details live in [docs/contracts/](docs/README.md#architecture-and-contracts); design notes live in [docs/architecture/](docs/README.md#architecture-and-contracts).

## Repository structure

```text
├── dashboard/                       # Flask dashboard
│   ├── app.py                       # entry point, security, shared paths, background threads
│   ├── panel_api.py, server_control.py, mods_api.py, events_api.py,
│   │   events_journal.py, events_state.py, track_api.py, map_vote.py
│   ├── race_configs.py, race_proposal.py
│   ├── p0_backend.py                # compatibility facade over p0_*.py
│   ├── p0_*.py                      # core, history, analytics, manifest, backups, modules, calendar,
│   │                                # presets, crash, mods, admin, scheduler, runtime
│   ├── audio_module.py, audio_store.py, background.py, db.py, fsutil.py,
│   │   game_admins.py, metrics.py, mod_versions.py, moderation.py, notify.py,
│   │   prometheus.py, proxy.py, track_library.py
│   ├── vanilla_stats.json, vanilla_power_ps.json, vanilla_transmission.json, vendor/
│   ├── static/                      # CSS tokens/themes, JS modules, i18n, previews/placeholders
│   ├── templates/                   # dashboard and PAM login
│   └── requirements.txt
├── deploy/                          # Linux installers, systemd example, Docker
├── docs/                            # user docs, contracts, architecture, releases, diagrams, screenshots
├── plugins/
│   ├── server/KunetskaEvents/       # main.lua, modules.json
│   └── client/KunetskaEvents/       # Lua client, HUD app, sounds, input maps
├── scripts/                         # LuaJIT check, asset builders, UI audit, game smoke, tests
├── .github/                         # CI, issue and PR templates
├── AGENTS.md                        # instructions for AI agents working in the repository
├── CHANGELOG.md, CONTRIBUTING.md, SECURITY.md
└── README.md
```

## Operational notes

- Do not publish port `8080` to the internet without TLS and a reverse proxy; see [SECURITY.md](SECURITY.md).
- Power buttons work through sudoers; `deploy/install.sh` creates the rule.
- After a client mod update, restart `beammp` and ask players to reconnect.
- Client Lua runs into LuaJIT limits: 200 top-level `local` declarations and 60 upvalues per function. Details in [docs/en/client-mod.md](docs/en/client-mod.md).
- Mod and map previews are cached in `dashboard/cache/previews/` and are not committed. The panel logo is kept in `dashboard/data/`; the theme choice lives in the browser's `localStorage`.
- Optional external integrations (Telegram/Discord webhooks, Prometheus, Docker, music) are not required by the core.

## Contributing and security

Contributions are welcome: read [CONTRIBUTING.md](CONTRIBUTING.md) for development setup, checks and documentation rules. Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md); do not open a public issue for secrets or exploits. Release history is in [CHANGELOG.md](CHANGELOG.md).

## Documentation languages

- English: [`docs/en/`](docs/en/installation.md), this README.
- Russian: [`docs/`](docs/installation.md) and [README.ru.md](README.ru.md).
- Index: [docs/README.md](docs/README.md).
- Community translations: [Deutsch](README.de.md), [Español](README.es.md), [Português (BR)](README.pt-BR.md), [Français](README.fr.md), [Polski](README.pl.md).

## License

MIT. You can take the code, change it and use it in your own projects as long as the copyright and the license text are kept. The full text is in [LICENSE](LICENSE).
