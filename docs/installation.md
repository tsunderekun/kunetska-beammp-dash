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
```

Скрипт скачивает последний релиз BeamMP Server, создаёт `ServerConfig.toml`, systemd-юнит и открывает порт в ufw, если тот активен. С `WITH_DASHBOARD=1` он затем вызывает `deploy/install.sh` и ставит панель с модами.

Без `WITH_DASHBOARD=1` ставится только сервер. Панель и моды можно добавить позже обычным `install.sh`.

## Что делает install.sh

1. Ставит пакеты `python3`, `python3-venv`, `python3-pip`, `python3-pam`, `zip`, `screen`.
2. Копирует панель в `DASHBOARD_DIR`: `app.py`, шаблоны, статику, `requirements.txt`, данные мощности и коробок передач, скрипт UI-аудита.
3. Создаёт виртуальное окружение с `--system-site-packages`, чтобы был виден системный `python3-pam`, и ставит зависимости.
4. Копирует серверный мод в `Resources/Server/KunetskaEvents/`: `main.lua` и `modules.json`.
5. Собирает клиентский zip из `scripts`, `lua`, `art`, `ui` и `settings` в `Resources/Client/KunetskaEvents.zip`.
6. Добавляет sudoers-правило на `systemctl start`, `stop` и `restart` для сервиса BeamMP.
7. Создаёт и запускает `beammp-dashboard.service`.

Если `dashboard/vanilla_transmission.json` не скопировался, установщик предупредит: фильтр коробок передач в этом случае пропускает все конфиги.

## Авторизация

Панель проверяет системные учётные записи Linux через PAM. Модуль ставится пакетом `python3-pam`:

```bash
sudo apt install python3-pam
```

По умолчанию разрешён только `ladmin`. Список пользователей задаётся в `beammp-dashboard.service`:

```ini
Environment=DASHBOARD_ALLOWED_USERS=ladmin,otheruser
```

Дополнительные параметры:

```ini
Environment=DASHBOARD_PAM_SERVICE=login
Environment=DASHBOARD_SECRET=<длинный_случайный_ключ>
Environment=DASHBOARD_SECRET_FILE=/home/ladmin/beammp-dashboard/.dashboard_secret
```

Секрет сессии создаётся автоматически в `.dashboard_secret` в папке панели и не попадает в git.

## Переменные окружения

| Переменная | По умолчанию | Что делает |
|---|---|---|
| `BEAMMP_DIR` | `~/beammp` | Путь к BeamMP Server |
| `BEAMMP_SERVICE` | `beammp` | Имя systemd-сервиса |
| `BEAMMP_SCREEN` | `beammp` | Имя screen-сессии |
| `DASHBOARD_HOST` | `0.0.0.0` | Хост Flask |
| `DASHBOARD_PORT` | `8080` | Порт панели |
| `DASHBOARD_ALLOWED_USERS` | `ladmin` | Список PAM-пользователей |
| `DASHBOARD_PAM_SERVICE` | `login` | PAM-сервис |
| `DASHBOARD_SECRET` | нет | Секрет сессии, лучше хранить в файле |
| `DASHBOARD_SECRET_FILE` | `.dashboard_secret` в папке панели | Путь к файлу секрета |
| `DASHBOARD_TRUSTED_PROXIES` | пусто | Прокси, которым можно верить в `X-Forwarded-For` |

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
git pull
bash deploy/install.sh ~/beammp ~/beammp-dashboard
sudo systemctl restart beammp
```

Установщик перезапускает панель сам. `beammp` нужно перезапустить, чтобы сервер подхватил новый мод. Игрокам после обновления клиентского zip нужно переподключиться.

## Проверка

```bash
systemctl status beammp
systemctl status beammp-dashboard
journalctl -u beammp-dashboard -n 50 --no-pager
grep -a KunetskaEvents ~/beammp/Server.log | tail -3
```

В логе сервера должна появиться строка `[KunetskaEvents] Server plugin initialized!`. Панель открывается на `http://<ip-сервера>:8080`.

Если панель не стартует, смотри `journalctl -u beammp-dashboard`. Если не работают кнопки питания, проверь файл `/etc/sudoers.d/beammp-dashboard`.

## Смотри также

- [Веб-панель](dashboard.md)
- [Клиентский мод и HUD](client-mod.md)
- [Заезды, дерби и сферы](events.md)
