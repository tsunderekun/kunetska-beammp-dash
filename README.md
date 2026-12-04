# BeamMP Web Dashboard & Bomzh-Zaezd (`KunetskaEvents`)

Веб-панель управления сервером **BeamMP** на Flask + набор Lua-модов для ивентов и автоматической очистки кэша модов у игроков.

## Основные возможности

### 1. Веб-дашборд (`dashboard/`)
- **Статус сервера и управление питанием**: Старт / Стоп / Рестарт сервиса `beammp`, мониторинг CPU, RAM, диска и живых логов.
- **Сворачиваемая боковая панель**: компактный режим с запоминанием состояния в браузере.
- **Менеджер клиентских и серверных модов**: включение/отключение, загрузка `.zip`, бэкапы, дифф-синхронизация.
- **Генератор `.bat`-скрипта очистки кэша игроков** (`/api/mods/cleanup-script?format=bat`):
  - Скачивается игроками один раз, при каждом запуске по HTTP подтягивает актуальный список модов и их SHA-256 хешей (`/api/mods/cleanup-manifest`) и удаляет старые/удалённые версии из `BeamMP-Launcher\Resources` (включая автопоиск папки и Drag-and-Drop).
- **Карты, время суток, чат, консоль и `ServerConfig.toml`**.

### 2. Ивент-рулетка «Бомж-заезд» (`plugins/server/KunetskaEvents/` + `plugins/client/KunetskaEvents/`)
- **Одна случайная тачка на всех**: сервер выбирает одинаковую модель и конфиг для всех участников, но каждому красит кузов в случайный цвет.
- **Курируемый пул с галочками**:
  - Автоматически сканирует модовые тачки в `Resources/Client/*.zip` (включая моды без `info.json`, отсекая тяжёлую технику, грузовики, автобусы и прицепы) + 30 курируемых стоковых авто.
  - Фильтр мощности/класса: галочка **«Только базовые / убитые»** отсеивает `drag`, `race`, `track`, `drift`, `rally`, `turbo` и мощные конфиги (`>220 л.с.`).
- **Динамический рандом-финиш и общий рандом-старт**:
  - Выбор случайного финиша на любой карте (`Авто` / `Только на дороге` / `Только места карты`).
  - Общий старт на дороге в **1–4 км от финиша** с автоматической стартовой решёткой (2 машины в ряд) и GPS-маршрутом + зелёным 3D-лучом.
- **Правила заезда**:
  - Запрет или разрешение ремонта (`R`/`Insert`).
  - Запрет замены деталей/тюнинга (`onVehicleEdited`) во время гонки.
  - Контроль столкновений с игроками (`Выкл` / `Штраф +10с` / `Дисквалификация`).
- **Команды в чате**: `/setfinish`, `/randomfinish` (`/rf`), `/roulette` (`/race`), `/roll`, `/top` (`/records`), `/stoprace`, `/rhelp`.

---

## Структура репозитория

```text
├── dashboard/
│   ├── app.py                  # Flask-бэкенд (настраивается через env)
│   ├── requirements.txt
│   └── templates/index.html    # Тёмный веб-интерфейс
├── plugins/
│   ├── server/KunetskaEvents/
│   │   └── main.lua            # Серверный Lua-плагин для BeamMP
│   └── client/KunetskaEvents/  # Исходники клиентского мода BeamNG
│       ├── scripts/KunetskaEvents/modScript.lua
│       └── lua/ge/extensions/kunetskaEvents.lua
└── deploy/
    ├── install.sh              # Автоустановщик для Ubuntu/Debian
    ├── install_beammp_server.sh # Автоустановка BeamMP Server с нуля
    └── beammp-dashboard.service.example
```

---

### 0. Установка самого BeamMP Server с нуля (если сервера ещё нет)

Если сервер чистый (Ubuntu/Debian), можно поднять BeamMP Server + дашборд + моды одной командой:

```bash
git clone https://github.com/tsunderekun/kunetska-beammp-dash.git beammp-suite
cd beammp-suite
BEAMMP_AUTH_KEY="твой_ключ_с_keymaster" WITH_DASHBOARD=1 bash deploy/install_beammp_server.sh ~/beammp
```

Скрипт `deploy/install_beammp_server.sh`:
1. Скачает последний релиз `BeamMP-Server` с GitHub под твою архитектуру (`x86_64` / `arm64`).
2. Создаст `ServerConfig.toml` и папки `Resources/Client`, `Resources/Server`.
3. Настроит `systemd`-сервис `beammp.service` внутри `screen` (чтобы дашборд мог слать консольные команды).
4. Откроет порт `30814` (TCP/UDP) в `ufw`, если он включён.
5. При `WITH_DASHBOARD=1` сразу запустит установку веб-дашборда и `KunetskaEvents`.

---

## Быстрая установка (для человека)

Предполагается, что у тебя уже установлен **BeamMP Server** (например, в `~/beammp`) и запущен как `systemd`-сервис `beammp` внутри `screen -DmS beammp`.

```bash
git clone <URL_ЭТОГО_РЕПОЗИТОРИЯ> beammp-suite
cd beammp-suite
bash deploy/install.sh ~/beammp ~/beammp-dashboard
```

Скрипт `deploy/install.sh` сам:
1. Поставит `python3-venv`, `zip`, `screen`.
2. Развернёт дашборд в `~/beammp-dashboard` с виртуальным окружением.
3. Скопирует серверный плагин `KunetskaEvents` в `~/beammp/Resources/Server/` и соберёт клиентский `KunetskaEvents.zip` в `~/beammp/Resources/Client/`.
4. Настроит `sudo -n systemctl` для управления сервисом `beammp` без пароля.
5. Запустит `beammp-dashboard.service` на порту `8080`.

После установки один раз перезапусти игровой сервер:
```bash
sudo systemctl restart beammp
```

### Переменные окружения (если пути нестандартные)
| Переменная | По умолчанию | Описание |
|---|---|---|
| `BEAMMP_DIR` | `~/beammp` | Путь к папке BeamMP Server |
| `BEAMMP_SERVICE` | `beammp` | Имя `systemd`-сервиса игрового сервера |
| `BEAMMP_SCREEN` | `beammp` | Имя `screen`-сессии игрового сервера |
| `DASHBOARD_HOST` | `0.0.0.0` | Хост Flask-сервера |
| `DASHBOARD_PORT` | `8080` | Порт веб-дашборда |

---

## 🤖 Инструкция для ИИ-агента (деплой под ключ)

Если ты ИИ-агент и пользователь попросил развернуть этот проект на сервере:

1. **Определи окружение на целевом Linux-хосте**:
   - Найди путь к `ServerConfig.toml` (`find / -name ServerConfig.toml 2>/dev/null`), это и будет `BEAMMP_DIR`.
   - Проверь имя `systemd`-сервиса и `screen`-сессии BeamMP (`systemctl list-units '*beammp*'`, `screen -ls`).
2. **Запусти установщик**:
   ```bash
   BEAMMP_SERVICE=<имя_сервиса> bash deploy/install.sh <BEAMMP_DIR> <DASHBOARD_DIR>
   ```
3. **Если BeamMP запускается НЕ через `systemd` или НЕ в `screen -S beammp`**:
   - Отредактируй `Environment=BEAMMP_SERVICE=...` и `Environment=BEAMMP_SCREEN=...` в `/etc/systemd/system/beammp-dashboard.service` и выполни `sudo systemctl daemon-reload && sudo systemctl restart beammp-dashboard`.
4. **Проверь работоспособность**:
   - `systemctl is-active beammp-dashboard` должен вернуть `active`.
   - `curl -s http://localhost:8080/api/events/pool` должен вернуть JSON со списком `vanilla` и `mods`.
   - **Не перезапускай игровой процесс `beammp` без явного разрешения пользователя**, если на сервере сейчас могут быть игроки; предупреди пользователя, что для загрузки `KunetskaEvents` нужен один рестарт `beammp`.
