[English](../README.md) | [Русский](../README.ru.md) | [Deutsch](../README.de.md) | [Español](../README.es.md) | [Português (BR)](../README.pt-BR.md) | [Français](../README.fr.md) | [Polski](../README.pl.md)

# Documentation

English is the canonical user documentation; Russian files at `docs/*.md` are the original source. Architecture and contract notes are Russian only. The five non-English READMEs are community translations. Engine smoke guides exist in both languages.

For the project history see [CHANGELOG.md](../CHANGELOG.md). Contribution and security rules live in [CONTRIBUTING.md](../CONTRIBUTING.md) and [SECURITY.md](../SECURITY.md).

## User guide

| English | Русский | What it covers |
|---|---|---|
| [Installation](en/installation.md) | [Установка](installation.md) | Requirements, install, PAM, environment variables, update |
| [Docker](en/docker.md) | [Docker](docker.md) | BeamMP and the dashboard in one container |
| [Web dashboard](en/dashboard.md) | [Веб-панель](dashboard.md) | Status, power, logs, chat, maps, time, Work tab, modules, mods, themes, logo, telemetry |
| [Races, derby and spheres](en/events.md) | [Заезды, дерби и сферы](events.md) | Formats, configs, calendar, pool, checkpoints, finish, repair, spheres, solo missions |
| [Client mod and HUD](en/client-mod.md) | [Клиентский мод и HUD](client-mod.md) | Leaderboard, music, boost, voting, car picker, LuaJIT |
| [In-game commands](en/commands.md) | [Команды в игре](commands.md) | Chat commands for races and duels |
| [Notifications](en/notifications.md) | [Уведомления](notifications.md) | Generic webhook, Discord, Telegram, race fields, proxy and limits |
| [Roadmap](en/roadmap.md) | [Планы](roadmap.md) | P0–P3: own stack, priorities and what we do not build |
| [Taxi algorithms and reference](en/taxi-algorithms.md) | [Алгоритмы такси и референс](taxi-algorithms.md) | Real taxi app mechanics vs our missions; TaxiDriver Reloaded UX notes |

## Development and QA

| English | Русский | What it covers |
|---|---|---|
| [UI audit](en/ui-audit.md) | [UI-аудит](ui-audit.md) | Playwright layout and accessibility check |
| [Game smoke test](en/game-smoke.md) | [Игровой smoke-прогон](game-smoke.md) | In-game sprint, car vote and race format smoke via BeamNG `-luastdin` + SSH test server |

## Architecture and contracts

Design notes and protocol contracts are in Russian:

- [Architecture: modules](architecture/modules.md)
- [Architecture: module manager](architecture/module-manager.md)
- [Architecture: fairness](architecture/fairness.md)
- [Contracts: P0](contracts/p0.md)
- [Contracts: time v2](contracts/time-v2.md)
- [Contracts: race formats](contracts/race-formats.md)
- [Contracts: track cache](contracts/track-cache.md)
- [Contracts: modules runtime](contracts/modules-runtime.md)
- [Contracts: fairness reset](contracts/fairness-reset.md)
- [Contracts: ready check](contracts/ready-check.md)
- [Contracts: checkpoint evidence](contracts/checkpoint-evidence.md)
- [Contracts: solo missions](contracts/missions.md)

Diagrams for these notes live in [`diagrams/`](diagrams/): runtime files and owners, race lifecycle, and the car vote sequence; each has a Russian and an English PNG (`*.ru.png`, `*.en.png`). The repository social preview image is [`social-preview.png`](social-preview.png).

## Releases

- [v1.8.6, English](en/releases/v1.8.6.md) · [v1.8.6, Russian](releases/v1.8.6.md)
- [v1.8.5, English](en/releases/v1.8.5.md) · [v1.8.5, Russian](releases/v1.8.5.md)
- [v1.8.4, English](en/releases/v1.8.4.md) · [v1.8.4, Russian](releases/v1.8.4.md)
- [v1.8.3, English](en/releases/v1.8.3.md) · [v1.8.3, Russian](releases/v1.8.3.md)
- [v1.8.2, English](en/releases/v1.8.2.md) · [v1.8.2, Russian](releases/v1.8.2.md)
- [v1.8.1, English](en/releases/v1.8.1.md) · [v1.8.1, Russian](releases/v1.8.1.md)
- [v1.8.0, English](en/releases/v1.8.0.md) · [v1.8.0, Russian](releases/v1.8.0.md)
- [v1.7.0, English](en/releases/v1.7.0.md) · [v1.7.0, Russian](releases/v1.7.0.md)
- [v1.6.2, English](en/releases/v1.6.2.md) · [v1.6.2, Russian](releases/v1.6.2.md)
- [v1.6.1, English](en/releases/v1.6.1.md) · [v1.6.1, Russian](releases/v1.6.1.md)
- [v1.6.0, English](en/releases/v1.6.0.md) · [v1.6.0, Russian](releases/v1.6.0.md)
- [v1.5.8, English](en/releases/v1.5.8.md) · [v1.5.8, Russian](releases/v1.5.8.md)
- [v1.5.7, English](en/releases/v1.5.7.md) · [v1.5.7, Russian](releases/v1.5.7.md)
- [v1.5.6, English](en/releases/v1.5.6.md) · [v1.5.6, Russian](releases/v1.5.6.md)
- [v1.5.5, English](en/releases/v1.5.5.md) · [v1.5.5, Russian](releases/v1.5.5.md)
- [v1.5.4, English](en/releases/v1.5.4.md) · [v1.5.4, Russian](releases/v1.5.4.md)
- [v1.5.3, English](en/releases/v1.5.3.md) · [v1.5.3, Russian](releases/v1.5.3.md)
- [v1.5.2, English](en/releases/v1.5.2.md) · [v1.5.2, Russian](releases/v1.5.2.md)
- [v1.5.1, English](en/releases/v1.5.1.md) · [v1.5.1, Russian](releases/v1.5.1.md)
- [v1.5.0, English](en/releases/v1.5.0.md) · [v1.5.0, Russian](releases/v1.5.0.md)
- [v1.4.0, English](en/releases/v1.4.0.md) · [v1.4.0, Russian](releases/v1.4.0.md)

Earlier releases (v1.0–v1.3) are summarized in [CHANGELOG.md](../CHANGELOG.md).
