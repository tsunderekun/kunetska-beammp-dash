**English** | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

A Flask dashboard for a BeamMP server and the `KunetskaEvents` mods for races, derby and spheres. The dashboard holds status, power, logs, chat, maps, time and mods. The mod adds tracks, checkpoints, mini-games and a HUD leaderboard.

The dashboard is built for a local network and locked behind login: Linux PAM accounts plus optional panel-only users with roles. There is no need to publish port `8080`.

The current version is `v1.1.82`: ring race format with laps and lap HUD, temporary 5-second ghosting, opt-in calendar auto-start, HUD opacity and ability panel position, operator/admin split and a mobile panel for status, races and logs. What changed and how to update: [docs/en/releases/v1.1.82.md](docs/en/releases/v1.1.82.md).

English documentation is canonical. The Russian docs are the original source; other languages are community translations.

![Server status](docs/screenshots/status.png)

## What is inside

- Web dashboard: server status, start and stop, logs and console, chat, maps, time of day, history and seasons, analytics, modules, mods, moderation, notifications, backups, roles, radars, statistics and Prometheus `/metrics`.
- Server mod: races and derby, car pool, random finish, checkpoints, spheres, repair, collisions, own time sync, mini-games.
- Client mod: HUD leaderboard, race music, boost charges, race voting, sounds and markers.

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
| [Web dashboard](docs/en/dashboard.md) | Status, power, logs, chat, maps, time, mods, radars |
| [Races, derby and spheres](docs/en/events.md) | Modes, car pool, checkpoints, finish, repair, spheres, mini-games |
| [Client mod and HUD](docs/en/client-mod.md) | Leaderboard, music, boost, voting, LuaJIT |
| [In-game commands](docs/en/commands.md) | Chat commands for races, radars and mini-games |
| [UI audit](docs/en/ui-audit.md) | Playwright layout and accessibility check |
| [Architecture](docs/architecture/modules.md) | Modules, boundaries and the toggle model (Russian) |
| [Roadmap](docs/en/roadmap.md) | P0–P3: own stack, priorities and what we do not build |
| [Release v1.1.82](docs/en/releases/v1.1.82.md) | Ring format, ghosting, calendar auto-start, mobile panel |
| [Friend settings](docs/friend-settings.md) | Player questionnaire: modes, rules, pool (Russian) |

## Screenshots

| Status | Races |
|---|---|
| ![Status](docs/screenshots/status.png) | ![Races](docs/screenshots/events.png) |

| History and analytics | Modules |
|---|---|
| ![History](docs/screenshots/history.png) | ![Modules](docs/screenshots/modules.png) |

| System and access | Time of day |
|---|---|
| ![System](docs/screenshots/system.png) | ![Time](docs/screenshots/time.png) |

| Mods | Status on a phone |
|---|---|
| ![Mods](docs/screenshots/mods.png) | ![Mobile status](docs/screenshots/status-mobile.png) |

| Races on a phone | History on a phone |
|---|---|
| ![Races on a phone](docs/screenshots/events-mobile.png) | ![History on a phone](docs/screenshots/history-mobile.png) |

## Structure

```text
├── dashboard/
│   ├── app.py                       # Flask backend
│   ├── p0_backend.py                # SQLite, history, backups, RBAC
│   ├── requirements.txt
│   ├── static/                      # tokens, p0.js, placeholders, previews
│   └── templates/                   # dashboard and PAM login
├── deploy/                          # installers and a systemd unit example
├── docs/                            # documentation and screenshots
├── plugins/
│   ├── server/KunetskaEvents/       # server mod
│   └── client/KunetskaEvents/       # client mod, HUD, sounds
├── scripts/                         # UI audit, LuaJIT limit check
├── AGENTS.md                        # working memory for agents
└── README.md
```

## Important

- Do not publish `8080` to the internet without TLS and a proxy.
- Power buttons work through sudoers; the installer creates the rule.
- After a client mod update, restart `beammp` and ask players to reconnect.
- Client Lua runs into LuaJIT limits: 200 top-level `local` declarations and 60 upvalues per function. Details in [docs/en/client-mod.md](docs/en/client-mod.md).
- Mod and map previews are cached in `dashboard/cache/previews/` and are not committed.

## Documentation languages

- English: [`docs/en/`](docs/en/installation.md), this README.
- Russian: [`docs/`](docs/installation.md) and [README.ru.md](README.ru.md).
- Index: [docs/README.md](docs/README.md).

## License

MIT. You can take the code, change it and use it in your own projects as long as the copyright and the license text are kept. The full text is in [LICENSE](LICENSE).
