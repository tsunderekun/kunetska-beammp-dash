[English](README.md) | **Русский** | [Deutsch](README.de.md) | [Español](README.es.md) | [Português (BR)](README.pt-BR.md) | [Français](README.fr.md) | [Polski](README.pl.md)

# Kunetska BeamMP Dashboard & Kunetska Race

[![Версия](https://img.shields.io/badge/version-v1.8.5-3B82F6)](docs/releases/v1.8.5.md)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Flask](https://img.shields.io/badge/Flask-3.x-0B7285)
![BeamMP](https://img.shields.io/badge/BeamMP-Server-F97316)
![LuaJIT](https://img.shields.io/badge/Lua-LuaJIT-2C2D72)
![SQLite](https://img.shields.io/badge/Database-SQLite%20WAL-003B57)
[![Лицензия](https://img.shields.io/badge/License-MIT-2EA44F)](LICENSE)

Панель управления BeamMP-сервером на Flask и моды `KunetskaEvents` для заездов, дерби и сфер. Панель держит статус, питание, логи, чат, карты, время, моды, темы и свой логотип. Мод добавляет трассы, чекпоинты, единые конфиги заезда, предложение заезда по конфигам и HUD-лидерборд.

Панель рассчитана на локальную сеть и закрыта входом: системные аккаунты через Linux PAM плюс необязательные локальные пользователи панели с ролями. Порт `8080` наружу публиковать не нужно.

Текущая версия — `v1.8.5`: режим выбора машины голосованием (`vote`) и волна стабилизации (класс мощности и два ряда характеристик в HUD, читаемые карточки пикера, guard'ы серверных событий и заморозка `car_pick_mode`, надёжная очередь команд и ротация журнала, CSP и усиление безопасности панели, обновлённый UI и скриншоты). Что изменилось и как обновляться — в [docs/releases/v1.8.5.md](docs/releases/v1.8.5.md).

Английская документация — каноническая. Русские файлы в `docs/` — исходники; остальные языки — переводы сообщества.

![Статус сервера](docs/screenshots/status.png)

## Что внутри

- Веб-панель: статус сервера, старт и стоп, логи и консоль, чат, карты, время суток, история и сезоны, аналитика, модули, моды, модерация, уведомления, бэкапы, роли, телеметрия, статистика и метрики Prometheus `/metrics`. Отдельная вкладка «Настройки заездов» хранит глобальные настройки, которые не входят в конфиги заезда (отсчёт, ready-check, язык мода, зимние шины, библиотека трасс). Десять тем (Графит, Океан, Изумруд, Мотоспорт, Фиолетовая, Liquid Glass, Material You 3, BeamNG Classic, BeamNG Modern и BeamNG Legacy), свой логотип панели и мобильная раскладка с нижней навигацией для статуса, заездов и логов.
- Серверный мод: заезды `sprint`, `rally`, `ring` (2–5 кругов по петле дорожного графа), `drag`, `derby` и `heat_final`, единые конфиги заезда (правила и характеристики пула), снимки в календаре, предложение заезда по конфигам, проверка маршрута до отсчёта с переходом на библиотечную трассу, swept-проверка чекпоинтов, глобальные отсчёт перед стартом и ready-check, временный гостинг на 12 секунд на старте и после восстановления, бесплатный ремонт при механической поломке, авто-старт календаря при 2+ игроках онлайн, пул машин, рандом-финиш, чекпоинты, сферы и классовые способности, столкновения, свой time sync.
- Клиентский мод: HUD-лидерборд с двухстрочной шапкой и компактным режимом, изолированные таймеры кольца/заезда, прогресс ready-check и голосований, выбор машины игроком и голосование за общую машину, таймеры способностей/буста, фильтруемые пикеры итогов и трасс, группы настроек `/ke`, прозрачность/масштаб HUD и положение панели способностей, гоночная музыка, заряды буста, голосование за заезд, дуэли, звуки и маркеры.

Библиотека музыки заездов — опциональный модуль панели (`dashboard/audio_module.py` и `dashboard/static/js/audio.js`). По умолчанию он включён; с `KUNETSKA_AUDIO=0` или без `audio_module.py` остальная панель работает, а `/api/audio/*` отвечает 404.

## Темы

Тема выбирается в «Система и доступ» → «Интерфейс»: Графит (по умолчанию), Океан, Изумруд, Мотоспорт, Фиолетовая, Liquid Glass, Material You 3, BeamNG Classic, BeamNG Modern или BeamNG Legacy. Выбор хранится в браузере и применяется на странице входа до первой отрисовки. Графит и цветные схемы остаются квадратными; Liquid Glass добавляет полупрозрачные поверхности с blur и светлыми кромками, Material You 3 — тональные поверхности, state layers и приподнятые карточки, обе темы скругляют углы. BeamNG Classic повторяет плотный интерфейс BeamNG.drive до 0.39 с углами 2–6 px и оранжевыми акцентами; BeamNG Modern повторяет стиль 0.39+ — угольные поверхности, мягкие скругления 4–12 px, лёгкие тени и яркий оранжевый BeamNG на кнопках; BeamNG Legacy — светлый старый интерфейс с сине-серой шапкой, белыми панелями, оранжевыми кнопками и углами 0–2 px. Администратор может загрузить в ту же карточку PNG, JPEG или WebP до 2 МБ — картинка заменяет стандартную иконку в сайдбаре и на входе и лежит в `dashboard/data/`.

## Быстрый старт

Если BeamMP Server уже установлен:

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Установка с нуля, PAM, переменные окружения и обновление описаны в [docs/installation.md](docs/installation.md).

После установки панель открывается на `http://<ip-сервера>:8080`. Системные аккаунты Linux входят через PAM. Администратор также может создавать локальных пользователей панели с ролями: «Система» → «Доступ» → «Пользователи».

## Документация

| Раздел | О чём |
|---|---|
| [Установка](docs/installation.md) | Требования, установка, PAM, переменные окружения, обновление |
| [Docker](docs/docker.md) | BeamMP и панель в одном контейнере |
| [Веб-панель](docs/dashboard.md) | Статус, питание, логи, чат, карты, время, моды, темы, логотип, телеметрия |
| [Заезды, дерби и сферы](docs/events.md) | Конфиги, календарь, пул, чекпоинты, финиш, ремонт, сферы, предложение заезда |
| [Клиентский мод и HUD](docs/client-mod.md) | Лидерборд, музыка, буст, голосование, LuaJIT |
| [Команды в игре](docs/commands.md) | Чат-команды заездов и дуэлей |
| [UI-аудит](docs/ui-audit.md) | Playwright-проверка вёрстки и доступности |
| [Архитектура](docs/architecture/modules.md) | Модули, границы и toggle-модель |
| [Планы](docs/roadmap.md) | P0–P3: свой стек, приоритеты и что не делаем |
| [Релиз v1.8.5](docs/releases/v1.8.5.md) | Стабилизация vote, надёжность, безопасность и обновлённый UI |
| [Релиз v1.8.4](docs/releases/v1.8.4.md) | Третий режим выбора машины — голосование |
| [Релиз v1.8.3](docs/releases/v1.8.3.md) | Фикс регистрации чекпоинтов на самопересекающихся трассах |
| [Релиз v1.8.2](docs/releases/v1.8.2.md) | Громкость звуков сфер и новый плейлист заездов |
| [Релиз v1.8.1](docs/releases/v1.8.1.md) | Сетка пикера 3×3 со сжатием и скроллом |
| [Релиз v1.8.0](docs/releases/v1.8.0.md) | Выбор машины с фиксированным конфигом, характеристиками, превью и очерёдностью |
| [Релиз v1.7.0](docs/releases/v1.7.0.md) | Оценка трасс, выбор машины игроком и чистота уведомлений |
| [Релиз v1.6.2](docs/releases/v1.6.2.md) | Надёжность пикеров, финиши и запас LuaJIT |
| [Релиз v1.6.1](docs/releases/v1.6.1.md) | Настройки заездов, надёжность форматов и ночной smoke |
| [Релиз v1.6.0](docs/releases/v1.6.0.md) | Единые конфиги заезда и предложение по конфигам |
| [Релиз v1.5.8](docs/releases/v1.5.8.md) | FPS «Династии» и громкость ночных треков |
| [Релиз v1.5.7](docs/releases/v1.5.7.md) | Общий маршрут кольца и надёжные чекпоинты |
| [Релиз v1.5.6](docs/releases/v1.5.6.md) | Чекпоинты кольца со старта с решётки |
| [Релиз v1.5.5](docs/releases/v1.5.5.md) | Направление финиша драга, выкат ралли и поиск кольца |
| [Релиз v1.5.4](docs/releases/v1.5.4.md) | Направление финиша дуэли и фикс зависшей дуэли |
| [Релиз v1.5.3](docs/releases/v1.5.3.md) | Нормализация одностороннего графа карт для кольца/ралли |
| [Релиз v1.5.2](docs/releases/v1.5.2.md) | Кольцо/ралли на мотопарках, наполнение библиотеки трасс |
| [Релиз v1.5.1](docs/releases/v1.5.1.md) | Распил P0-бэкенда, фиксы установщика/Docker, чистка графа |
| [Релиз v1.5.0](docs/releases/v1.5.0.md) | Плавающий чат, именованные трассы, палитра HUD, чистка, свежие скриншоты |
| [Анкета настроек](docs/friend-settings.md) | Опросник для игроков: режимы, правила, пул |

## Архитектура

![Два контракта: сеть BeamMP и один каталог runtime — клиент BeamNG, сервер BeamMP, файлы runtime, панель Flask и SQLite](docs/diagrams/01_runtime-files.ru.png)

*Источники: `plugins/server/KunetskaEvents/main.lua`, `plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua`, `dashboard/events_api.py`, `dashboard/p0_core.py`, `docs/contracts/p0.md`.*

## Скриншоты

![Настройки заездов](docs/screenshots/race-settings.png)

| Статус | Заезды |
|---|---|
| ![Статус](docs/screenshots/status.png) | ![Заезды](docs/screenshots/events.png) |

| История и аналитика | Модули |
|---|---|
| ![История](docs/screenshots/history.png) | ![Модули](docs/screenshots/modules.png) |

| Система и доступ | Время суток |
|---|---|
| ![Система](docs/screenshots/system.png) | ![Время](docs/screenshots/time.png) |

| Моды | Чат |
|---|---|
| ![Моды](docs/screenshots/mods.png) | ![Чат](docs/screenshots/chat.png) |

| Статус на телефоне | Заезды на телефоне | История на телефоне |
|---|---|---|
| ![Мобильный статус](docs/screenshots/status-mobile.png) | ![Заезды на телефоне](docs/screenshots/events-mobile.png) | ![История на телефоне](docs/screenshots/history-mobile.png) |

| Океан | Liquid Glass | Material You 3 |
|---|---|---|
| ![Океан](docs/screenshots/theme-ocean.png) | ![Liquid Glass](docs/screenshots/theme-liquid-glass.png) | ![Material You 3](docs/screenshots/theme-material.png) |

| BeamNG Classic | BeamNG Modern | BeamNG Legacy |
|---|---|---|
| ![BeamNG Classic](docs/screenshots/theme-beamng-classic.png) | ![BeamNG Modern](docs/screenshots/theme-beamng-modern.png) | ![BeamNG Legacy](docs/screenshots/theme-beamng-legacy.png) |

![Форма уведомлений](docs/screenshots/notifications.png)

### HUD: выбор машины и голосование

| 3 модели → 3 колонки | 12 моделей → 3×3 со скроллом |
| --- | --- |
| ![3 модели](docs/screenshots/car-picker-3.png) | ![12 моделей](docs/screenshots/car-picker-12-scroll.png) |

![2 модели → 2 колонки](docs/screenshots/car-picker-2.png)

![Голосование за машину → живой счёт](docs/screenshots/car-vote.png)

## Структура

```text
├── dashboard/
│   ├── app.py                       # точка входа Flask, общие маршруты и фоновые потоки
│   ├── panel_api.py, server_control.py, mods_api.py, events_api.py,
│   │   track_api.py, map_vote.py    # доменные API-модули
│   ├── race_configs.py, race_proposal.py  # единые конфиги заезда и watcher предложений
│   ├── p0_backend.py                # фасад совместимости над p0_*.py
│   ├── p0_*.py                      # SQLite/RBAC/аудит, история, аналитика, бэкапы, модули,
│   │                                # календарь, пресеты, crash, моды, админ, планировщик, runtime
│   ├── audio_module.py, audio_store.py, notify.py, proxy.py, moderation.py,
│   │   game_admins.py, metrics.py, prometheus.py, mod_versions.py, track_library.py
│   ├── vanilla_power_ps.json, vanilla_transmission.json, vendor/
│   ├── requirements.txt
│   ├── static/                      # токены, темы, JS-модули, i18n, превью/плейсхолдеры
│   └── templates/                   # панель и PAM-логин
├── deploy/                          # установщики, пример systemd-юнита, Docker
├── docs/                            # документация, контракты, релизы, схемы, скриншоты
├── plugins/
│   ├── server/KunetskaEvents/       # main.lua, modules.json
│   └── client/KunetskaEvents/       # Lua-клиент, HUD, звуки, input maps
├── scripts/                         # проверка LuaJIT, сборка ассетов, UI-аудит, игровой smoke, тесты, паки
├── .github/workflows/checks.yml     # CI-проверки
├── AGENTS.md                        # рабочая память для агентов
└── README.md
```

## Важное

- Не публикуй `8080` в интернет без TLS и прокси.
- Кнопки питания работают через sudoers, правило создаёт установщик.
- После обновления клиентского мода перезапусти `beammp` и попроси игроков переподключиться.
- Клиентский Lua упирается в лимиты LuaJIT: 200 верхнеуровневых `local` и 60 upvalue на функцию. Подробности — в [docs/client-mod.md](docs/client-mod.md).
- Превью модов и карт кэшируются в `dashboard/cache/previews/` и не коммитятся.
- Логотип панели лежит в `dashboard/data/`, выбор темы — в `localStorage` браузера.

## Языки документации

- Английский: [`docs/en/`](docs/en/installation.md), [README.md](README.md).
- Русский: [`docs/`](docs/installation.md), этот файл.
- Индекс: [docs/README.md](docs/README.md).

## Лицензия

MIT. Код можно брать, менять и использовать в своих проектах, если сохраняется копирайт и текст лицензии. Полный текст — в [LICENSE](LICENSE).
