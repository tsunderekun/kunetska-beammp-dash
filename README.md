# Kunetska BeamMP Dashboard & Kunetska Race

Панель управления BeamMP-сервером на Flask и моды `KunetskaEvents` для заездов, дерби и сфер. Панель держит статус, питание, логи, чат, карты, время и моды. Мод добавляет трассы, чекпоинты, мини-игры и HUD-лидерборд.

Панель рассчитана на локальную сеть и закрыта авторизацией через Linux PAM. Порт `8080` наружу публиковать не нужно.

![Статус сервера](docs/screenshots/status.png)

## Что внутри

- Веб-панель: статус сервера, старт и стоп, логи и консоль, чат, карты, ChronosMP, моды, радары и статистика.
- Серверный мод: заезды и дерби, пул машин, рандом-финиш, чекпоинты, сферы, ремонт, столкновения, мини-игры.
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
| [Анкета настроек](docs/friend-settings.md) | Опросник для игроков: режимы, правила, пул |

## Скриншоты

| Вход | Статус |
|---|---|
| ![Вход](docs/screenshots/login.png) | ![Статус](docs/screenshots/status.png) |

| Кунецка-Заезд / дерби | Моды |
|---|---|
| ![События](docs/screenshots/events.png) | ![Моды](docs/screenshots/mods.png) |

| Время суток | Мобильная версия |
|---|---|
| ![Время](docs/screenshots/time.png) | ![Мобильный статус](docs/screenshots/status-mobile.png) |

![События на телефоне](docs/screenshots/events-mobile.png)

## Структура

```text
├── dashboard/
│   ├── app.py                       # Flask backend
│   ├── requirements.txt
│   ├── static/                      # токены, плейсхолдеры, превью
│   └── templates/                   # панель и PAM-логин
├── deploy/                          # установщики и пример systemd-юнита
├── docs/                            # документация и скриншоты
├── plugins/
│   ├── server/KunetskaEvents/       # серверный мод
│   └── client/KunetskaEvents/       # клиентский мод, HUD, звуки
├── scripts/                         # UI-аудит и вспомогательные скрипты
└── README.md
```

## Важное

- Не публикуй `8080` в интернет без TLS и прокси.
- Кнопки питания работают через sudoers, правило создаёт установщик.
- После обновления клиентского мода перезапусти `beammp` и попроси игроков переподключиться.
- Клиентский Lua упирается в лимиты LuaJIT: 200 верхнеуровневых `local` и 60 upvalue на функцию. Подробности — в [docs/client-mod.md](docs/client-mod.md).
- Превью модов и карт кэшируются в `dashboard/cache/previews/` и не коммитятся.
