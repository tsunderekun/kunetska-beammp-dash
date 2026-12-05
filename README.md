# Kunetska BeamMP Dashboard & Bomzh-Zaezd

Веб-панель управления сервером **BeamMP** на Flask + Lua-моды для ивентов, радаров, мини-игр и автоматической очистки кэша модов у игроков.

Панель рассчитана на локальную сеть, но закрыта авторизацией через **Linux PAM**. Наружу порт `8080` публиковать не нужно.

![Статус сервера](docs/screenshots/status.png)

## Скриншоты

| Вход | Статус |
|---|---|
| ![Вход](docs/screenshots/login.png) | ![Статус](docs/screenshots/status.png) |

| Бомж-заезд / дерби | Моды |
|---|---|
| ![События](docs/screenshots/events.png) | ![Моды](docs/screenshots/mods.png) |

| Время суток | Мобильная версия |
|---|---|
| ![Время](docs/screenshots/time.png) | ![Мобильный статус](docs/screenshots/status-mobile.png) |

![События на телефоне](docs/screenshots/events-mobile.png)

---

## Возможности

### Веб-дашборд

- **PAM-авторизация**: вход по системному логину/паролю Linux, сессия 12 часов, защита от перебора, CSRF-проверка по `Origin`, security-заголовки.
- **Статус сервера**: состояние процесса, игроки, карта, текущая фаза заезда/дерби, uptime, CPU/RAM/диск.
- **Управление питанием**: старт/стоп/рестарт `beammp`, state-aware кнопки, подтверждения с числом игроков.
- **Мобильная версия**: off-canvas сайдбар, верхняя панель, адаптивные таблицы и формы.
- **Логи и консоль**: append-only рендер, поиск, пауза, `LIVE/ПАУЗА/НЕТ СВЯЗИ`, отправка команд в консоль BeamMP.
- **Игровой чат**: лента `[CHAT]` из `Server.log` + отправка сообщений/анонсов с панели.
- **Ивенты**: режимы `Заезд`, `Дерби`, `Рандом-заезд`, `Рандом-дерби`; один главный старт, отдельный guarded stop, preflight по онлайну/пулу/финишу.
- **Дерби**: очки за таран, очки за время финиша, штраф за ремонт; итог = урон + время − ремонт.
- **Превью карт и модов**: картинки из zip-модов, стоковых карт и стоковых машин + SVG-плейсхолдеры.
- **Моды и плагины**: включение/отключение, загрузка `.zip`, бэкапы, diff-синхронизация папки, очистка кэша игроков через `.bat`.
- **Карты и время**: выбор карты с превью, ChronosMP (установка/заморозка/синхронизация времени), подтверждение больших скачков.
- **Радары и статистика**: камеры скорости, рекорды, kill-feed аварий, пробег/макс. скорость/аварии.
- **Токены и компоненты**: `static/css/tokens.css` — единая палитра, кнопки, бейджи, метры, формы.

### Клиентский и серверный мод `KunetskaEvents`

- **Одна случайная машина на всех** + случайный цвет кузова каждому.
- **Курируемый пул**: модовые машины из `Resources/Client/*.zip`, 30 стоковых авто, фильтр «только базовые/убитые».
- **Рандом-финиш и общий старт**: финиш на дороге/POI, старт в 1–4 км, решётка 2×N, стопор 3–30 секунд, GPS и 3D-луч.
- **Чекпоинты** по реальному маршруту (3–8 точек) — против срезания пути.
- **Режимы трассы**:
  - **Аркада** — баффы: щит, бонус времени, стопор лидера, снятие штрафов, полевой ремонт, долив топлива и приколы (сигаретка, дискотека, конфетти, би-бип).
  - **Хардкор** — временные дебаффы: течь бака, масложор, перегрев, жор бензина, троит; ловушки на трассе и дебаффы по метражу.
  - **Смешанный** — в каждом ряду есть бафф и дебафф, чтобы был выбор.
- **Саботажи на других игроков**: перегрев, течь бака, троит, стопор, прыжок, трамплин 25°, отвал панелей.
- **Ночная сфера**: через ChronosMP включает ночь на 20–30 секунд и возвращает прежнее время.
- **Столкновения**: OBB-детект, штраф/дисквалификация/стопор 2.5 сек, опция «штрафовать обоих».
- **DNF**: авто-выбытие при поломке двигателя/кардана/полуосей + ручное `/dnf`.
- **Правила ремонта**: дисквалификация / штраф +15с / стопор 5с / разрешён.
- **Мини-игры**: Горячая картошка, дуэли 1×1.
- **Звуки, уведомления и HUD**: `ke_*.wav` с fallback на встроенные звуки, экранные сообщения, визуальные маркеры.

---

## Установка

### Если BeamMP Server уже установлен

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

### Если сервер с нуля

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
BEAMMP_AUTH_KEY="твой_ключ_с_keymaster" WITH_DASHBOARD=1 \
  bash deploy/install_beammp_server.sh ~/beammp
```

Установщик ставит `python3-pam`, `screen`, `zip` и создаёт sudoers-правило для кнопок питания.

---

## Авторизация

Панель использует системные учётные записи Linux через PAM (`python3-pam`).

По умолчанию разрешён только пользователь `ladmin`:

```bash
sudo apt install python3-pam
```

Дополнительные пользователи задаются переменной окружения в `beammp-dashboard.service`:

```ini
Environment=DASHBOARD_ALLOWED_USERS=ladmin,otheruser
```

Опционально:

```ini
Environment=DASHBOARD_PAM_SERVICE=login
Environment=DASHBOARD_SECRET=<длинный_случайный_ключ>
Environment=DASHBOARD_SECRET_FILE=/home/ladmin/beammp-dashboard/.dashboard_secret
```

Секрет сессии автоматически создаётся в `.dashboard_secret` и не попадает в git.

---

## Переменные окружения

| Переменная | По умолчанию | Описание |
|---|---|---|
| `BEAMMP_DIR` | `~/beammp` | Путь к BeamMP Server |
| `BEAMMP_SERVICE` | `beammp` | Имя systemd-сервиса |
| `BEAMMP_SCREEN` | `beammp` | Имя screen-сессии |
| `DASHBOARD_HOST` | `0.0.0.0` | Хост Flask |
| `DASHBOARD_PORT` | `8080` | Порт панели |
| `DASHBOARD_ALLOWED_USERS` | `ladmin` | Список PAM-пользователей |
| `DASHBOARD_PAM_SERVICE` | `login` | PAM-сервис |
| `DASHBOARD_SECRET` | — | Секрет сессии (лучше файл) |
| `DASHBOARD_SECRET_FILE` | `.dashboard_secret` | Путь к файлу секрета |

---

## UI-аудит

В репозитории есть Playwright-верификатор:

```bash
python -m pip install -r scripts/requirements-ui-audit.txt
python -m playwright install chromium

DASH_PASS=твой_пароль python scripts/verify_ui.py \
  --url http://127.0.0.1:8080 \
  --user ladmin \
  --out artifacts/ui-audit
```

Проверяет все 10 вкладок на `1920×1080`, `1280×800` и `390×844`:

- JS/console/page errors;
- HTTP 4xx/5xx;
- горизонтальный скролл;
- контраст;
- UPPERCASE и переизбыток primary-кнопок;
- доступность: дубли ID, поля без label, clickable div, alt, tab-семантика, dialog;
- скриншоты и `report.json`.

Флаг `--strict-a11y` делает a11y-предупреждения ошибками.

---

## Структура

```text
├── dashboard/
│   ├── app.py                       # Flask backend
│   ├── requirements.txt
│   ├── static/
│   │   ├── css/tokens.css           # дизайн-токены
│   │   ├── img/                     # плейсхолдеры
│   │   ├── map-previews/            # 12 стоковых карт
│   │   └── stock-previews/          # 30 стоковых машин
│   └── templates/
│       ├── index.html               # панель
│       └── login.html               # PAM-логин
├── docs/screenshots/                # скриншоты для README
├── plugins/
│   ├── server/KunetskaEvents/main.lua
│   └── client/KunetskaEvents/       # клиентский мод + art/sound/*.wav
├── scripts/
│   ├── verify_ui.py                 # Playwright UI/a11y аудит
│   └── requirements-ui-audit.txt
└── deploy/
    ├── install.sh
    ├── install_beammp_server.sh
    └── beammp-dashboard.service.example
```

---

## Команды в игре

```text
Заезды:      /setfinish  /randomfinish (/rf)  /roulette (/race)  /derby  /randomderby
             /roll  /dnf  /stoprace  /top  /top all  /rhelp
Радары:      /addradar Название  /delradar ID  /radars  /stats
Мини-игры:   /potato  /stoppotato  /duel Ник  /accept  /decline
```

---

## Примечания

- Панель предназначена для локальной сети; не публикуйте `8080` в интернет без TLS/прокси.
- Кнопки питания требуют настроенного sudoers (создаётся установщиком).
- Превью модов/карт кэшируются в `dashboard/cache/previews/` и не коммитятся.
- Стоковые карты и машины импортируются из локальной установки BeamNG; на сервере без игры они уже включены в репозиторий.
- Для загрузки обновлённого клиентского мода игрокам нужен рестарт `beammp` и переподключение.
