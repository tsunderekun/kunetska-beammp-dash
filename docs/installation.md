**Русский** | [English](en/installation.md)

# Установка

Нужен Linux-сервер с BeamMP Server. Установщики рассчитаны на Debian и Ubuntu: они используют `apt-get`, `systemd` и `screen`.

## Если BeamMP Server уже установлен

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Первый аргумент — папка BeamMP, второй — папка панели. Если не передать, установщик возьмёт `~/beammp` и `~/beammp-dashboard`.

## Установка с нуля

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
BEAMMP_AUTH_KEY="твой_ключ_с_keymaster" WITH_DASHBOARD=1 \
  bash deploy/install_beammp_server.sh ~/beammp
  # Скрипт сам выбирает Linux-бинарник под ОС/архитектуру: Ubuntu 22.04/24.04
  # или Debian 12/13, x86_64/arm64 (BeamMP-Server.<os>.<version>.<arch>).
  # Windows-бинарник (.exe) не поддерживается и лежит в планах.
```

Скрипт скачивает последний релиз BeamMP Server, создаёт `ServerConfig.toml`, systemd-юнит и открывает порт в ufw, если тот активен. С `WITH_DASHBOARD=1` он затем вызывает `deploy/install.sh`, ставит панель с модами (открывая порт панели в ufw, если он активен) и перезапускает сервер, чтобы загрузился `KunetskaEvents`.

Без `WITH_DASHBOARD=1` ставится только сервер. Панель и моды можно добавить позже обычным `install.sh`.

## Что делает install.sh

1. Ставит пакеты `python3`, `python3-venv`, `python3-pip`, `python3-pam`, `zip`, `screen`.
2. Копирует панель в `DASHBOARD_DIR`: `app.py`, `p0_backend.py`, доменные `p0_*.py` (`p0_core.py`, `p0_history.py`, `p0_analytics.py`, `p0_manifest.py`, `p0_backups.py`, `p0_modules.py`, `p0_calendar.py`, `p0_presets.py`, `p0_crash.py`, `p0_mods.py`, `p0_admin.py`, `p0_scheduler.py`, `p0_runtime.py`), `panel_api.py`, `server_control.py`, `mods_api.py`, `events_api.py`, `events_journal.py`, `events_state.py`, `track_api.py`, `map_vote.py`, `race_configs.py`, `race_proposal.py`, `audio_module.py`, `audio_store.py`, `background.py`, `db.py`, `fsutil.py`, `game_admins.py`, `moderation.py`, `notify.py`, `proxy.py`, `metrics.py`, `mod_versions.py`, `prometheus.py`, `track_library.py`, шаблоны, статику (`tokens.css`, `p0.css`, `app.css`, `app-*.js`, `p0.js`, `audio.js`, `i18n.js`, `i18n/*.json` и превью), `vendor/tomli` для Python 3.10, `requirements.txt`, `vanilla_power_ps.json`, `vanilla_transmission.json`, `vanilla_stats.json` и `scripts/verify_ui.py`.
3. Создаёт виртуальное окружение с `--system-site-packages`, чтобы был виден системный `python3-pam`, и ставит зависимости.
4. Копирует серверный мод в `Resources/Server/KunetskaEvents/`: `main.lua` и `modules.json`. `modules.runtime` установщик не создаёт: его пишет панель.
5. Собирает клиентский zip из `scripts`, `lua`, `art`, `ui` и `settings` в `Resources/Client/KunetskaEvents.zip`. Аудио туда не входит. Отдельный `KunetskaMusic.zip` собирает панель, когда в неё загружают треки. Если в `plugins/client/winter/` лежат собранные `KunetskaWinter*.zip`, установщик копирует их в `Resources/Client/` и убирает устаревший `KunetskaWinterMods.zip` и лишние `KunetskaWinterMod_*.zip`; в git эти паки не хранятся, их собирают скриптом `scripts/build_winter_packs.py` (см. `plugins/client/winter/README.md`).
6. Добавляет sudoers-правило на `systemctl start`, `stop` и `restart` для сервиса BeamMP.
7. Создаёт и запускает `beammp-dashboard.service`, открывает `DASHBOARD_PORT/tcp` в ufw, если ufw активен.

`app.py` запускает панель через Waitress, если пакет установлен: он входит в `requirements.txt`, поэтому `install.sh` и Docker ставят его вместе с Flask. Без Waitress используется встроенный сервер Flask. Число потоков Waitress задаёт `DASHBOARD_THREADS`, по умолчанию 8.

`audio_module.py`, `audio_store.py` и `static/js/audio.js` — опциональный музыкальный модуль. Если не копировать `audio_module.py` (или выставить `KUNETSKA_AUDIO=0` в `beammp-dashboard.service`), панель и остальные API работают, `/api/audio/*` отвечает 404, карточка «Музыка заездов» скрыта.

Если `dashboard/vanilla_transmission.json` не скопировался, установщик предупредит: фильтр коробок передач в этом случае пропускает все конфиги.

## Перенос старой музыки

До `v1.1.22` треки заездов, ночи, «Династии» и сферы «???» лежали внутри `KunetskaEvents.zip`. В текущем релизе их там нет. Чтобы сохранить музыку:

1. Возьми старый `KunetskaEvents.zip` из бэкапа или старого тега.
2. Достань `art/sound/race/*.ogg`, `art/sound/ke_night.ogg`, `art/sound/ke_dynasty.ogg` и `art/sound/ke_mystery.ogg`.
3. Открой «Моды» → «Музыка заездов». Загрузи треки заездов по порядку, затем по одному треку для ночи, «Династии» и сферы «???».
4. Панель соберёт `Resources/Client/KunetskaMusic.zip`. Перезапусти `beammp` и попроси игроков переподключиться.
5. Не коммить аудио в git. Держи его в `dashboard/data/audio/` или в локальном бэкапе.

Карточка принимает новые треки в любое время. Вторая загрузка в слот ночи, «Династии» или «???» заменяет прошлый трек; треки заездов добавляются в плейлист.

## Данные и состояние

Установщик копирует код поверх старой папки и не удаляет накопленные данные. Что лежит рядом:

| Путь | Что там |
|---|---|
| `DASHBOARD_DIR/data/kunetska.db` | SQLite: история заездов, результаты соло-миссий (`mission_results`), профили, сезоны, пресеты заездов и работы (`mission_presets`), календарь, роли и аудит |
| `DASHBOARD_DIR/backups/` | архивы `ServerConfig.toml` и `Resources/Server`; автоматические копии перед рестартом помечены `auto` в имени, хранятся пять последних |
| `DASHBOARD_DIR/data/bundle_snapshots/` | ручные снимки `main.lua`, `modules.json`, `settings.txt` и клиентского zip |
| `DASHBOARD_DIR/data/audio/` | загруженные треки и `manifest.json` |
| `DASHBOARD_DIR/data/notify.json` | URL уведомлений, токен, прокси и переключатели событий |
| `DASHBOARD_DIR/data/metrics.db` | сэмплы CPU, RAM и игроков за последние 24 часа |
| `DASHBOARD_DIR/.dashboard_secret` | секрет сессии |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/modules.runtime` | runtime-флаги модулей, их пишет панель |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/time_state.json` | база времени, заморозка и длина суток |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/mission_stats.json` | статистика водителей «Работы» (такси, доставка, автобус) по durable UID (`b:`/`n:`, legacy по имени читается fallback и переносится при подтверждённом `b:`), переживает рестарт; перечитывается без рестарта командой `MISSION_STATS_RELOAD` (`KE.mission.loadStats()`), запись игрока удаляется командой `RESET_PLAYER_STATS|<req>|<uid>|<name_hex>` из кнопки «Сбросить статистику» в UID-карточке (только `state.mission_stats[uid]`; legacy по имени — только если нет другой durable-записи с тем же нормализованным именем; в БД после ack удаляются только строки с точным `driver_uid`/`driver_key`) |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/player_reset_ack.txt` | квитанции сервера по сбросу статистики: строки `<req>|<status>|<removed>` (`status` ∈ `ok|partial|error`, `req` — `[A-Za-z0-9_-]{1,32}`), последние ~20 строк, атомарная запись (до 3 попыток; при сбое очередь в `state.player_reset_pending_acks`, публикуется `flushPlayerResetAcks` в `KE.mission.tick`); `ok` только если `persistStats()` и при необходимости `saveLeaderboard()` успешны, `partial` при неудавшемся откате; панель подтверждает сброс по ack своего `req` |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/leaderboard.txt` | legacy-лидерборд заездов по точному имени игрока (`name|wins|podiums|finishes|best_time`), переписывается сервером атомарно (temp + проверка записи/закрытия + rename, при ошибке оригинал не меняется); `RESET_PLAYER_STATS` ищет запись по нормализованному ключу (`|`, `\r`, `\n` → пробел) и удаляет её только при единственном совпадении и отсутствии другой durable-записи с тем же именем; файл не трогается, если записи нет |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/mission_uid.salt` | соль хеша стабильного UID водителя (32 hex из `/dev/urandom`, fallback только при недоступности): создаётся при первом запуске атомарно (temp+rename, проверка `write`/`close`), не коммитится в git, не логируется и не отдаётся в API/событиях; повреждённая/нечитаемая существующая соль не перезаписывается и не ротируется — ошибка пишется в лог, durable `b:`/`n:` UID не выдаются (используется `p:`); бэкапить вместе с БД и статистикой — потеря меняет будущие `b:` UID |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/mission_config.txt` | настройки «Работы»: классы, таймауты, переопределения модовых машин (пишет панель); опциональные `bus_*` для автобуса сервер читает отсюда же; панель их пока не показывает в UI/API/пресетах, переданные в POST/пресете `bus_*` игнорируются, но существующие валидные ручные строки `bus_*` (int-ключи зажимаются к диапазону ключа, например `bus_route_max_km` 1..100: `120` → `100`, `0` → `1`; нечисловые/`NaN`/`Inf` игнорируются и не затирают валидное) сохраняются при сохранении настроек и применении пресетов |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/vehicle_classes.txt` | классы моделей для проверки такси/доставки/автобуса (`model|class`) |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/mission_routes.txt` | общая библиотека маршрутов соло-миссий (привязка к карте, `uses`, длина зажимается `clampRouteDistance`: 50..15000 м и не больше `min(15000, max(straight×12, straight+1500))`, а ETA при загрузке канонически пересчитывается из дистанции `routeEtaFor(dist) = clamp(round(dist / 12), 10, 1800)` с `MISSION_TRIP_SPEED=12`; `clampRouteEta(eta, dist)` игнорирует сохранённую/клиентскую eta — старые строки с `eta=900`/`dist=5000` получают 417), переживает рестарт |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/bus_routes.txt` | библиотека автобусных маршрутов (`m` — счётчики линий по картам, `s` — high-water id, `r` — маршруты с номером линии, сигнатурой, `uses` и направлениями), атомарно пишет только сервер; `loadRoutes` транзакционный и сохраняет максимум текущих и файловых `bus_line_next` (включая карты без строк в файле) и `bus_route_seq = max(текущий, s|, max id)`, при изменении счётчиков или отсутствии `s|` атомарно сохраняет поднятые `m|`/`s|` через `persistRoutes()` до возврата успеха (при ошибке откатывает state и возвращает `false` без `prune`), `persistRoutes` сохраняет `m`/`s`/`r`, поэтому id и номера линий не переиспользуются после удаления/очистки/рестарта; до 300 маршрутов на карту; панель показывает список на вкладке «Работа» (`GET /api/p0/missions/bus-routes`) и удаляет выбранный/все маршруты серверными командами `BUS_ROUTE_DELETE|<id>|<req>`/`BUS_ROUTES_CLEAR|<req>|<snapshot_max_id>` через `DELETE`-API (не редактируя файл напрямую; очистка принимает query `snapshot_max_id` и удаляет только `id <= snapshot_max_id`, новые маршруты остаются; итоговый аудит до перечитывания файла, при сбое перечитывания — 200 с `refresh_failed:true`); сервер также понимает `BUS_ROUTES_RELOAD`; `loadRoutes` проверяет только абсолютные границы формата без текущих `bus_route_max_km`/`bus_stops_max`: `parseDirection` (`maxDist=100000`, до 6 остановок, ETA 10..14400, флаги `s`/`m`/`f`, порядок/число остановок, замкнутость кольца, `leg_m`/геометрия/`dup_stops`/`approx_mismatch`, сумма плеч в десятых с допуском ≤10, `distance` 100..100000) и пару направлений через `directionsMatch` (линейный — обратный порядок ±2 м; кольцо — общий старт/замыкание и обратный порядок уникальных остановок); битые/несовпадающие строки игнорируются; холодная загрузка (`prev == nil`) принимает legacy-линии с ETA 10..29, неизменённые существующие сохраняют версию и legacy-минимум ETA 10, изменённые требуют `max(30, ceil(dist/40))`; текущие лимиты действуют в `directionAllowed` при выдаче/принятии оффера/продолжении; версии глобально возрастают через `state.bus_route_version_seq`/`nextRouteVersion()`, удаление seq не уменьшает); после delete/clear/reload `pruneMissions` убирает офферы/продолжение удалённых линий, а при пустом наборе офферов в browsing (включая обновление линии через `refreshRouteMissions`) шлёт пустой `bus_offers|`, удаляет сессию и `bus_idle|<shift_trips>|<shift_total>` |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/runtime/bus_routes_ack.txt` | квитанции сервера по удалению/очистке автобусных маршрутов: строки `<req>|<status>|<removed>` (`status` ∈ `ok|missing|error`, `req` — `[A-Za-z0-9_-]{1,32}`), последние ~20 строк, атомарная запись `KE.bus.writeAck` (до 3 попыток; при ошибке запись в `state.bus_pending_acks`, пачка публикуется `KE.bus.flushAcks` в начале `KE.bus.tick`; пустая очередь файл не пишет); панель подтверждает `DELETE`-операции по ack своего `req` |
| `BEAMMP_DIR/Resources/Server/KunetskaEvents/moderation.json` | баны и whitelist, управляет панель |
| `BEAMMP_DIR/Resources/Client/KunetskaMusic.zip` | собранный музыкальный клиентский мод, пересобирается из манифеста |
| `BEAMMP_DIR/Resources/Client/KunetskaWinter*.zip` | зимние конфиг-паки, собираются локально и не коммитятся в git |

`modules.runtime` — простая проекция `modules.json` для Lua. Если файла нет, сервер считает все модули включёнными. Править его вручную не нужно: toggle в панели перезаписывает файл вместе с манифестом.

`kunetska.db` создаётся при первом запуске панели. Путь можно переопределить переменной `KUNETSKA_DB_PATH`, папку бэкапов — `KUNETSKA_BACKUPS_DIR`. Обе переменные добавляются в `beammp-dashboard.service`, если нужен другой путь.

## Авторизация

Панель проверяет системные учётные записи Linux через PAM. Модуль ставится пакетом `python3-pam`:

```bash
sudo apt install python3-pam
```

Установщик `deploy/install.sh` по умолчанию разрешает пользователя, от которого запущена установка (`SUDO_USER` или текущий пользователь), и записывает его в `beammp-dashboard.service` как `DASHBOARD_ALLOWED_USERS`. Если переменная не задана, панель разрешает только пользователя, от которого запущен её процесс. Список можно переопределить в `beammp-dashboard.service` или при запуске установщика:

```ini
Environment=DASHBOARD_ALLOWED_USERS=youruser,otheruser
```

Дополнительные параметры:

```ini
Environment=DASHBOARD_PAM_SERVICE=login
Environment=DASHBOARD_SECRET=<длинный_случайный_ключ>
Environment=DASHBOARD_SECRET_FILE=/home/youruser/beammp-dashboard/.dashboard_secret
```

Секрет сессии создаётся автоматически в `.dashboard_secret` в папке панели и не попадает в git.

### Локальные пользователи панели

Администратор может создавать учётные записи только для панели: «Система» → «Доступ» → «Пользователи». Это не системные аккаунты Linux: пароль хранится хешем в `kunetska.db`. Роли: `admin`, `operator` и `viewer`. Локальному пользователю не нужен `DASHBOARD_ALLOWED_USERS`, потому что его явно создал администратор. Если локальный пользователь совпадает по имени с PAM-аккаунтом, проверяется локальный пароль, а PAM не используется. Отключённая или удалённая запись теряет сессию на следующем запросе. Последнего включённого администратора нельзя удалить или понизить, и никто не может удалить собственную запись.

Локальные пользователи — вторая дверь, а не замена PAM. Системный аккаунт оставляй для доступа к серверу, локальные заводи для тех, кому нужна только панель.

## Переменные окружения

| Переменная | По умолчанию | Что делает |
|---|---|---|
| `BEAMMP_DIR` | `~/beammp` | Путь к BeamMP Server |
| `BEAMMP_SERVICE` | `beammp` | Имя systemd-сервиса |
| `BEAMMP_SCREEN` | `beammp` | Имя screen-сессии |
| `DASHBOARD_HOST` | `0.0.0.0` | Хост панели |
| `DASHBOARD_PORT` | `8080` | Порт панели |
| `DASHBOARD_THREADS` | `8` | Число потоков Waitress |
| `DASHBOARD_ALLOWED_USERS` | пользователь установки/процесса панели | Список PAM-пользователей |
| `DASHBOARD_PAM_SERVICE` | `login` | PAM-сервис |
| `DASHBOARD_SECRET` | нет | Секрет сессии, лучше хранить в файле |
| `DASHBOARD_SECRET_FILE` | `.dashboard_secret` в папке панели | Путь к файлу секрета |
| `DASHBOARD_TRUSTED_PROXIES` | пусто | Прокси, которым можно верить в `X-Forwarded-For` |
| `DASHBOARD_TLS` | нет | `1` ставит флаг `Secure` у cookie сессии для работы за HTTPS-прокси |
| `KUNETSKA_DB_PATH` | `DASHBOARD_DIR/data/kunetska.db` | Файл SQLite с историей и настройками панели |
| `KUNETSKA_BACKUPS_DIR` | `DASHBOARD_DIR/backups` | Папка серверных бэкапов |
| `KUNETSKA_AUDIO` | `1` | Опциональный музыкальный модуль; `0` отключает `/api/audio/*` и карточку музыки |

Установщик с нуля читает ещё несколько переменных:

| Переменная | По умолчанию | Что делает |
|---|---|---|
| `BEAMMP_AUTH_KEY` | пусто | Ключ с keymaster.beammp.com |
| `BEAMMP_NAME` | `BeamMP Server` | Название сервера |
| `BEAMMP_PORT` | `30814` | Игровой порт |
| `BEAMMP_MAX_PLAYERS` | `10` | Максимум игроков |
| `BEAMMP_MAP` | `/levels/west_coast_usa/info.json` | Стартовая карта |
| `BEAMMP_PRIVATE` | `true` | Приватность сервера в списке |
| `BEAMMP_SERVICE` | `beammp` | Имя systemd-сервиса |
| `WITH_DASHBOARD` | `0` | Поставить панель и моды вместе с сервером |

## Обновление

```bash
cd beammp-suite
git fetch --tags
git checkout v1.8.6
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Перед обновлением сделай backup и bundle snapshot на вкладке «Система и доступ». Backup покрывает `ServerConfig.toml` и `Resources/Server`, а с галочкой полного архива — ещё клиентские zip. SQLite-база панели в него не входит: если история и роли важны, скопируй `dashboard/data/kunetska.db` отдельно.

Установщик перезапускает панель сам и не трогает `data/`, `backups/` и `.dashboard_secret`. `beammp` нужно перезапустить, чтобы сервер подхватил новый мод и новый `modules.runtime`. Игрокам после обновления клиентского zip нужно переподключиться, иначе останется старый HUD.

`install.sh` сохраняет включённость модулей из прежнего `modules.json` и пересобирает `modules.runtime`. Если манифеста ещё не было, он создаётся с флагами по умолчанию. После обновления проверь вкладку «Модули и плагины»: если набор нужно изменить, переключи флаги и перезапусти `beammp`.

## Бэкап и откат

Полный backup сервера:

1. Открой «Система и доступ».
2. Сделай backup с полным архивом, если нужны и клиентские zip.
3. Сделай bundle snapshot: в нём `main.lua`, `modules.json`, `settings.txt` и клиентский zip.
4. Скопируй `dashboard/data/kunetska.db` отдельно, если нужна история.

Панель делает автоматический бэкап сама: перед любым своим рестартом — питание, расписание, сохранение конфига, загрузка и удаление модов и плагинов, откат bundle. Такие копии лежат в `backups/` с именем `kunetska-auto-<stamp>-<id>.tar.gz`, остаются пять последних, ручные бэкапы и снимки bundle они не удаляют. Клиентские zip в автоматический архив не входят, для них нужен ручной backup с полным архивом.

Откат кода:

```bash
cd beammp-suite
git checkout v1.0.0
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Восстанови backup или bundle snapshot до отката кода: в `v1.0.0` вкладки «Система и доступ» уже нет. Восстановление перезаписывает файлы из архива: `ServerConfig.toml`, `settings.txt`, `modules.json`, `modules.runtime`, `time_state.json` и остальные файлы мода. Файлы, которых в архиве не было, остаются на диске.

Если откатываешь только мод, хватит snapshot и рестарта `beammp`. Учти, что `install.sh` из `v1.0.0` копирует старый `main.lua`, но `modules.json` не трогает: в том теге его нет, поэтому файл от `v1.1.22` останется. Старый сервер его просто не читает.

В `v1.0.0` панели `p0_backend.py` и SQLite ещё нет. После отката кода база `kunetska.db` остаётся на диске и не мешает старой панели; она снова понадобится при возврате на `v1.1.22`. Если база не открывается в новой версии, верни копию, снятую до обновления.

## Процессор

`ps %cpu` в Linux считает по ядрам: 100% — одно ядро целиком, на трёх ядрах потолок 300%. Панель и `/metrics` показывают сырое значение, рядом — доля от всех ядер.

BeamMP много пишет в stdout. Если оставить этот поток в pty `screen`, обёртка тратит заметную долю ядра на пересылку. Поэтому stdout и stderr сервера уходят в `/dev/null`; свой `Server.log` BeamMP пишет сам. В юните должно быть так:

```ini
ExecStart=/usr/bin/screen -DmS beammp /bin/sh -c 'exec /path/to/BeamMP-Server >/dev/null 2>&1'
```

Имя бинарника подставь своё. После правки: `sudo systemctl daemon-reload && sudo systemctl restart beammp`. Свежий `install_beammp_server.sh` создаёт юнит уже с редиректом.

## Проверка

```bash
systemctl status beammp
systemctl status beammp-dashboard
journalctl -u beammp-dashboard -n 50 --no-pager
grep -a KunetskaEvents ~/beammp/Server.log | tail -3
ls -l ~/beammp/Resources/Server/KunetskaEvents/modules.runtime
ls -l ~/beammp-dashboard/data/kunetska.db
```

В логе сервера должна появиться строка `[KunetskaEvents] Server plugin initialized!`. Панель открывается на `http://<ip-сервера>:8080`.

Если `modules.runtime` нет, сервер считает все модули включёнными, а health в панели покажет предупреждение. Файл появится после первого toggle. Если `kunetska.db` нет, панель создаст его сама при старте.

Если панель не стартует, смотри `journalctl -u beammp-dashboard`. Если не работают кнопки питания, проверь файл `/etc/sudoers.d/beammp-dashboard`.

## Смотри также

- [Веб-панель](dashboard.md)
- [Клиентский мод и HUD](client-mod.md)
- [Заезды, дерби и сферы](events.md)
