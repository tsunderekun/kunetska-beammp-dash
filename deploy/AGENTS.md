# deploy/ — установка, Docker, systemd

Локальные правила для деплоя и установки. Общие правила — в корневом `AGENTS.md`.

- **Деплой на живой сервер — только по явной просьбе владельца.** Изменения в коде, зелёные тесты и «просьба проверить» не являются разрешением трогать живой сервер. Тестовый сервер — тоже не трогать без просьбы.
- В репозитории нет технической блокировки деплоя: защита — дисциплина, явная просьба и отдельный ключ/пользователь. Не встраивать в скрипты/CI автодеплой на живые хосты.
- `install.sh` — установка/обновление на Linux: кладёт панель, серверный мод, зимние паки (если собраны), собирает клиентский `KunetskaEvents.zip` из `scripts`, `lua`, `art`, `ui`, `settings` и перезапускает `beammp-dashboard`. Клиентский zip собирать так же (атомарно, через временный файл).
- `install_beammp_server.sh` — ставит BeamMP Server; выбор Linux-бинаря `BeamMP-Server.<os>.<version>.<arch>` по `/etc/os-release` и архитектуре (Ubuntu 22.04/24.04, Debian 12/13, x86_64/arm64). Windows-бинарь не тащить.
- Docker: `deploy/docker/` — один контейнер (BeamMP + панель + клиентский мод), Supervisor, тома `beammp-data`/`dashboard-data`. Pterodactyl/Pelican — вне рамок.
- При обновлении сохранять `data/`, `backups/` и `.dashboard_secret`; перед изменениями на сервере — бэкап. В отчётах/доках не публиковать IP, логины, пути и таймстемпы бэкапов, AuthKey и содержимое конфигов с секретами.
- После деплоя (когда владелец попросил): проверить `systemctl is-active` для `beammp` и `beammp-dashboard`, `NRestarts`, `GET /login` (200), `/branding/logo`, строку `Server plugin initialized!` в логе сервера; если менялся только клиентский zip — перезапускать `beammp` (клиенты переподключаются), панель не трогать без необходимости; если менялся `main.lua`/`modules.json` — перезапускать `beammp`; если менялся только фронт панели — `beammp-dashboard`. Секреты и IP в отчёт не включать.
- Проверки файлов: `bash -n deploy/install.sh`, `sh -n deploy/docker/entrypoint.sh`, `docker compose -f deploy/docker/docker-compose.yml config -q`.
