[English](README.md) | [Русский](README.ru.md) | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

<p align="center"><img src="docs/logo.svg" alt="Kunetska logo" width="128" height="128"></p>

# Kunetska BeamMP Dashboard & KunetskaEvents

[![Версия](https://img.shields.io/badge/version-v1.8.6-3B82F6)](docs/releases/v1.8.6.md)
[![CI](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml/badge.svg)](https://github.com/tsunderekun/kunetska-beammp-dash/actions/workflows/checks.yml)
[![Лицензия](https://img.shields.io/badge/license-MIT-2EA44F)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)

Веб-панель и моды `KunetskaEvents` для заездов, дерби, сфер и дуэлей для BeamMP-серверов в BeamNG.drive: статус и питание сервера, логи и чат, карты и время суток, конфиги заездов и календарь, библиотека трасс, RBAC, уведомления, а также серверный и клиентский моды.

Панель рассчитана на локальную сеть и закрыта входом: системные учётные записи Linux через PAM и опциональные локальные пользователи панели с ролями. Не публикуй порт `8080` в интернет без TLS-прокси.

## Возможности

- **Веб-панель:** статус и питание сервера, логи и консоль, плавающий чат, карты и время суток, история, сезоны, аналитика и телеметрия, модули и моды, модерация, бэкапы, уведомления, Prometheus `/metrics`, роли и доступ. Десять тем (по умолчанию BeamNG Classic), свой логотип панели и мобильная версия с нижней навигацией.
- **Серверный мод (`KunetskaEvents`):** форматы `sprint`, `rally`, `ring`, `drag`, `derby` и `heat_final`, единые конфиги заезда и снимки календаря, предложение заезда по конфигу, проверка маршрута до отсчёта с fallback на библиотеку, swept-чекпоинты, ready-check, отсчёт, временный гостинг на 12 секунд, ремонт и DNF, сферы и классовые способности, дуэли, оценка трасс, кэш трасс, синхронизация времени.
- **Выбор машины и HUD:** режим `car_pick_mode` с тремя вариантами (`random`, `player`, `vote`), HUD-пикер с фиксированным конфигом, превью, классом мощности, двумя рядами характеристик и ходами по 30 секунд, живое голосование за машину с перегоном при ничье, лидерборд, пикеры итогов и трасс, музыка, буст, восстановление, способности, звуки и маркеры.
- **Соло-миссии:** экран «Работа» в HUD запускает заказы «Такси» и «Доставка» на общем рынке (до трёх офферов, приходящих постепенно; принятие по id заказа), с привязанной к карте библиотекой маршрутов, настройками «Работы» в панели (классы машин, таймауты, переопределения классов модов), тарифами по мощности машины, рейтингом 5 звёзд, манекеном пассажира, локальным радио водителя и GPS-маршрутом с маркером цели. Вкладка «Работа» в панели показывает сводку, последние миссии и топ водителей; единственный переключатель — модуль `missions` во вкладке «Модули и плагины».
- **Опциональная музыка:** библиотека музыки заездов — отдельный модуль панели (`dashboard/audio_module.py`, `dashboard/static/js/audio.js`). Он включён по умолчанию; с `KUNETSKA_AUDIO=0` или без `audio_module.py` остальная панель работает, а `/api/audio/*` отвечает 404.

## Быстрый старт

Если BeamMP Server уже установлен на Linux (установщики рассчитаны на Debian/Ubuntu и используют `apt-get`, `systemd` и `screen`):

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Установка с нуля, PAM, переменные окружения и обновление описаны в [docs/installation.md](docs/installation.md). Docker-развёртывание — в [docs/docker.md](docs/docker.md).

После установки панель открывается на `http://<ip-сервера>:8080`. Системные учётные записи Linux входят через PAM. Администратор может создать локальных пользователей панели с ролями в «Система» → «Доступ» → «Пользователи».

## Документация

- [Индекс документации](docs/README.md) — пользовательские руководства, заметки для разработчиков, архитектура и контракты.
- [Установка](docs/installation.md) · [Docker](docs/docker.md) · [Веб-панель](docs/dashboard.md)
- [Заезды, дерби и сферы](docs/events.md) · [Клиентский мод и HUD](docs/client-mod.md) · [Команды в игре](docs/commands.md)
- [Уведомления](docs/notifications.md) · [Планы](docs/roadmap.md) · [UI-аудит](docs/ui-audit.md) · [Игровой smoke-прогон](docs/game-smoke.md)
- [Архитектура](docs/architecture/modules.md) · [Контракты](docs/README.md#architecture-and-contracts)
- [Заметки релиза v1.8.6](docs/releases/v1.8.6.md) · [История изменений](CHANGELOG.md)

Английская документация — канон, русские файлы в `docs/` — исходный текст. Архитектура и контракты существуют только на русском. Остальные README — переводы сообщества.

## Скриншоты

![Статус сервера](docs/screenshots/status.png)

| Заезды | Настройки заездов | История |
|---|---|---|
| ![Заезды](docs/screenshots/events.png) | ![Настройки заездов](docs/screenshots/race-settings.png) | ![История](docs/screenshots/history.png) |

| Океан | Liquid Glass | Material You 3 |
|---|---|---|
| ![Океан](docs/screenshots/theme-ocean.png) | ![Liquid Glass](docs/screenshots/theme-liquid-glass.png) | ![Material You 3](docs/screenshots/theme-material.png) |

| Пикер машины | Голосование за машину |
|---|---|
| ![Пикер машины](docs/screenshots/car-picker-3.png) | ![Голосование за машину](docs/screenshots/car-vote.png) |

Остальные скриншоты — модули, система, время, моды, чат, уведомления, темы и мобильные экраны — перечислены в [docs/README.md](docs/README.md).

## Архитектура

![Два контракта: сеть BeamMP и один каталог runtime — клиент BeamNG, сервер BeamMP, файлы runtime, панель Flask и SQLite](docs/diagrams/01_runtime-files.ru.png)

*Источники: `plugins/server/KunetskaEvents/main.lua`, `plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua`, `dashboard/events_api.py`, `dashboard/p0_core.py`, `docs/contracts/p0.md`.*

Серверный мод и панель обмениваются состоянием, командами и журналом событий через `Resources/Server/KunetskaEvents/runtime` (права `0700`) с приватным fallback, если каталог runtime недоступен. Детали протоколов — в [docs/contracts/](docs/README.md#architecture-and-contracts), проектные заметки — в [docs/architecture/](docs/README.md#architecture-and-contracts).

## Структура репозитория

```text
├── dashboard/                       # Flask-панель
│   ├── app.py                       # точка входа, безопасность, общие пути, фоновые потоки
│   ├── panel_api.py, server_control.py, mods_api.py, events_api.py,
│   │   events_journal.py, events_state.py, track_api.py, map_vote.py
│   ├── race_configs.py, race_proposal.py
│   ├── p0_backend.py                # фасад совместимости над p0_*.py
│   ├── p0_*.py                      # core, history, analytics, manifest, backups, modules, calendar,
│   │                                # presets, crash, mods, admin, scheduler, runtime
│   ├── audio_module.py, audio_store.py, background.py, db.py, fsutil.py,
│   │   game_admins.py, metrics.py, mod_versions.py, moderation.py, notify.py,
│   │   prometheus.py, proxy.py, track_library.py
│   ├── vanilla_stats.json, vanilla_power_ps.json, vanilla_transmission.json, vendor/
│   ├── static/                      # CSS-токены/темы, JS-модули, i18n, превью/плейсхолдеры
│   ├── templates/                   # панель и вход PAM
│   └── requirements.txt
├── deploy/                          # установщики Linux, пример systemd, Docker
├── docs/                            # пользовательские доки, контракты, архитектура, релизы, схемы, скриншоты
├── plugins/
│   ├── server/KunetskaEvents/       # main.lua, modules.json
│   └── client/KunetskaEvents/       # Lua-клиент, HUD, звуки, input maps
├── scripts/                         # проверка LuaJIT, сборка ассетов, UI-аудит, game smoke, тесты
├── .github/                         # CI, шаблоны issue и PR
├── AGENTS.md                        # инструкции для AI-агентов в репозитории
├── CHANGELOG.md, CONTRIBUTING.md, SECURITY.md
└── README.md
```

## Эксплуатационные заметки

- Не публикуй порт `8080` в интернет без TLS-прокси; см. [SECURITY.md](SECURITY.md).
- Кнопки питания работают через sudoers; правило создаёт `deploy/install.sh`.
- После обновления клиентского мода перезапусти `beammp` и попроси игроков переподключиться.
- Клиентский Lua живёт в лимитах LuaJIT: 200 верхнеуровневых `local` и 60 upvalue на функцию. Подробности — в [docs/client-mod.md](docs/client-mod.md).
- Превью модов и карт кэшируются в `dashboard/cache/previews/` и не коммитятся. Логотип панели лежит в `dashboard/data/`; выбранная тема — в `localStorage` браузера.
- Опциональные внешние интеграции (вебхуки Telegram/Discord, Prometheus, Docker, музыка) не нужны ядру.

## Участие и безопасность

Мы рады вкладу: прочитай [CONTRIBUTING.md](CONTRIBUTING.md) о настройке разработки, проверках и правилах документации. Об уязвимостях сообщай приватно по [SECURITY.md](SECURITY.md); не открывай публичный issue для секретов и эксплойтов. История релизов — в [CHANGELOG.md](CHANGELOG.md).

## Языки документации

- Английский: [`docs/en/`](docs/en/installation.md), этот README — [README.md](README.md).
- Русский: [`docs/`](docs/installation.md) и этот файл.
- Индекс: [docs/README.md](docs/README.md).
- Переводы сообщества: [Deutsch](README.de.md), [Español](README.es.md), [Português (BR)](README.pt-BR.md), [Français](README.fr.md), [Polski](README.pl.md).

## Лицензия

MIT. Код можно брать, менять и использовать в своих проектах при сохранении копирайта и текста лицензии. Полный текст — в [LICENSE](LICENSE).
