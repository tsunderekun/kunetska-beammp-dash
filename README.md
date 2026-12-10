# Kunetska BeamMP Dashboard & Kunetska Race

Панель управления BeamMP-сервером на Flask и моды `KunetskaEvents` для заездов, дерби и сфер. Панель держит статус, питание, логи, чат, карты, время и моды. Мод добавляет трассы, чекпоинты, мини-игры и HUD-лидерборд.

Панель рассчитана на локальную сеть и закрыта авторизацией через Linux PAM. Порт `8080` наружу публиковать не нужно.

Текущая версия — `v1.1.1`: time sync вместо ChronosMP, модули, правила честности, аналитика, crash-snapshots и переработанный интерфейс панели. Что изменилось и как обновляться — в [docs/releases/v1.1.1.md](docs/releases/v1.1.1.md).

![Статус сервера](docs/screenshots/status.png)

## Что внутри

- Веб-панель: статус сервера, старт и стоп, логи и консоль, чат, карты, время суток, история и сезоны, аналитика, модули, моды, бэкапы, роли, радары и статистика.
- Серверный мод: заезды и дерби, пул машин, рандом-финиш, чекпоинты, сферы, ремонт, столкновения, свой time sync, мини-игры.
- Клиентский мод: HUD-лидерборд, гоночная музыка, заряды буста, голосование за заезд, звуки и маркеры.

## Быстрый старт

Если BeamMP Server уже установлен:

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Установка с нуля, PAM, переменные окружения и обновление описаны в [docs/installation.md](docs/installation.md).

После установки панель открывается на `http://<ip-сервера>:8080`. Логин и пароль — системные, через PAM.

## Документация

| Раздел | О чём |
|---|---|
| [Установка](docs/installation.md) | Требования, установка, PAM, переменные окружения, обновление |
| [Веб-панель](docs/dashboard.md) | Статус, питание, логи, чат, карты, время, моды, радары |
| [Заезды, дерби и сферы](docs/events.md) | Режимы, пул машин, чекпоинты, финиш, ремонт, сферы, мини-игры |
| [Клиентский мод и HUD](docs/client-mod.md) | Лидерборд, музыка, буст, голосование, LuaJIT |
| [Команды в игре](docs/commands.md) | Чат-команды заездов, радаров и мини-игр |
| [UI-аудит](docs/ui-audit.md) | Playwright-проверка вёрстки и доступности |
| [Архитектура](docs/architecture/modules.md) | Модули, границы и toggle-модель |
| [Планы](docs/roadmap.md) | P0–P3: свой стек, приоритеты и что не делаем |
| [Релиз v1.1.1](docs/releases/v1.1.1.md) | UI-панель, телеметрия, обновление и откат |
| [Анкета настроек](docs/friend-settings.md) | Опросник для игроков: режимы, правила, пул |

## Скриншоты

| Вход | Статус |
|---|---|
| ![Вход](docs/screenshots/login.png) | ![Статус](docs/screenshots/status.png) |

| Кунецка-Заезд | История и аналитика |
|---|---|
| ![События](docs/screenshots/events.png) | ![История](docs/screenshots/history.png) |

| Модули | Система и доступ |
|---|---|
| ![Модули](docs/screenshots/modules.png) | ![Система](docs/screenshots/system.png) |

| Моды | Время суток |
|---|---|
| ![Моды](docs/screenshots/mods.png) | ![Время](docs/screenshots/time.png) |

| Статус на телефоне | События на телефоне |
|---|---|
| ![Мобильный статус](docs/screenshots/status-mobile.png) | ![События на телефоне](docs/screenshots/events-mobile.png) |

![История на телефоне](docs/screenshots/history-mobile.png)

## Структура

```text
├── dashboard/
│   ├── app.py                       # Flask backend
│   ├── p0_backend.py                # SQLite, история, бэкапы, RBAC
│   ├── requirements.txt
│   ├── static/                      # токены, p0.js, плейсхолдеры, превью
│   └── templates/                   # панель и PAM-логин
├── deploy/                          # установщики и пример systemd-юнита
├── docs/                            # документация и скриншоты
├── plugins/
│   ├── server/KunetskaEvents/       # серверный мод
│   └── client/KunetskaEvents/       # клиентский мод, HUD, звуки
├── scripts/                         # UI-аудит, проверка лимитов LuaJIT
├── AGENTS.md                        # рабочая память для агентов
└── README.md
```

## Важное

- Не публикуй `8080` в интернет без TLS и прокси.
- Кнопки питания работают через sudoers, правило создаёт установщик.
- После обновления клиентского мода перезапусти `beammp` и попроси игроков переподключиться.
- Клиентский Lua упирается в лимиты LuaJIT: 200 верхнеуровневых `local` и 60 upvalue на функцию. Подробности — в [docs/client-mod.md](docs/client-mod.md).
- Превью модов и карт кэшируются в `dashboard/cache/previews/` и не коммитятся.

## Лицензия

MIT. Код можно брать, менять и использовать в своих проектах, если сохраняется копирайт и текст лицензии. Полный текст — в [LICENSE](LICENSE).
