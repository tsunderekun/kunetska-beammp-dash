# Project memory — Kunetska BeamMP Dashboard & KunetskaEvents

Это рабочая память для агентов. Читать перед изменениями в репозитории. Секретов, живых IP и ключей здесь быть не должно: репозиторий публичный.

## Что это за проект

Приватный BeamMP-сервер для друзей: веб-панель на Flask и два мода `KunetskaEvents` — серверный и клиентский.

- Панель: статус, питание, логи, чат, карты, время суток, моды, радары, ивенты, пул машин, участники.
- Серверный мод: заезды, дерби, рандом-финиш, чекпоинты, ремонт, столкновения, DNF, сферы, мини-игры, предложение заезда.
- Клиентский мод: HUD-лидерборд, музыка, заряды буста, голосование, маркеры, звуки.
- Аудитория: русскоязычные игроки, локальная сеть, без выхода панели в интернет.

## Жёсткие правила

1. **Никаких чужих BeamMP-модов в ядре.** Не строим на BeamJoy, BeamComp, CobaltEssentials, Nickel, ChronosMP, spencerpedia/BeamMP-Server-Manager, Pelican/Pterodactyl. Они могут быть только внешними опциональными адаптерами, без которых ядро работает.
2. **Свой стек.** BeamMP Server + наш Lua + Flask + Python stdlib. Всё остальное — по желанию и в самом конце.
3. **Лицензия MIT.** Чужой GPL-код не тащим, иначе меняется лицензия проекта.
4. **LuaJIT-лимиты.** В клиентском `kunetskaEvents.lua` не больше 200 верхнеуровневых `local` и не больше 60 upvalue на функцию. Новое состояние — полями таблиц (`M`, `racePath`, `freeRoam`, `raceMusic`), не новыми `local`.
5. **Публичный репозиторий.** Не коммитить пароли, SSH-ключи, AuthKey, реальные IP, токены, `.dashboard_secret`.
6. **Опциональные интеграции — в самом конце.** Telegram/Discord-уведомления, Prometheus, Docker/Pterodactyl не должны быть фундаментом. Сначала ядро.
7. **Деплой только по явной просьбе.** Изменения в коде не означают, что можно трогать живой сервер.

## Структура

- `dashboard/app.py` — Flask backend, API, PAM, файловый мост.
- `dashboard/templates/index.html` — панель.
- `dashboard/templates/login.html` — вход.
- `dashboard/static/css/tokens.css` — палитра и компоненты.
- `plugins/server/KunetskaEvents/main.lua` — серверный мод.
- `plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua` — клиентская логика.
- `plugins/client/KunetskaEvents/ui/modules/apps/KunetskaLeaderboard/app.vue` — HUD.
- `plugins/client/KunetskaEvents/settings/inputmaps/keyboard_kunetska.diff` — биндинг буста.
- `plugins/client/KunetskaEvents/lua/ge/extensions/core/input/actions/kunetska.json` — действие `kunetska_boost`.
- `deploy/install.sh` — установка панели и модов.
- `deploy/install_beammp_server.sh` — установка BeamMP с нуля.
- `scripts/verify_ui.py` — Playwright UI/a11y аудит.
- `docs/` — документация. `docs/roadmap.md` — приоритеты.

## Проверки перед коммитом

- Lua: разбор через `luaparser` и компиляция через LuaJIT (`lupa.luajit21`), если доступны.
- Python: `python -m py_compile dashboard/app.py`.
- JS из `index.html` и `app.vue`: извлечь скрипт и прогнать `node --check`.
- JSON: `app.json`, `kunetska.json`, `keyboard_kunetska.diff`.
- Ссылки в README и `docs/`: проверить, что локальные пути существуют.
- `git diff --check` перед коммитом.

## Текущее состояние

- Релиз `v1.0.0`, документация разложена по `docs/`.
- Работает: заезды/дерби, рандом-финиш, чекпоинты, сферы, ремонт, столкновения, DNF, буст-заряды, таймаут после первого финиша, предложение заезда, HUD, музыка, панель, PAM, моды, радары.
- Внешняя зависимость, которую надо убрать: ChronosMP для времени суток.
- Слабые места: нет БД сезонов/профилей, нет публичных результатов, нет лога инцидентов, нет манифеста модов, нет своих бэкапов/restore/cron/RBAC.

## Приоритеты

Полный план — в `docs/roadmap.md`. Коротко:

- P0: свой time sync вместо ChronosMP, SQLite + профили/сезоны, рейс-директор и форматы, лог инцидентов, манифест модов, бэкапы/cron/RBAC, формализованный JSON-мост.
- P1: ghosting/синие флаги/лимит ресетов/ready-check, crash-loop detection, свой mod update/rollback.
- P2: календарь и «Race now», EN-локализация, повторы, AI-грид как R&D.
- P3, в самом конце: Telegram/Discord, Prometheus/Grafana, Docker/Pterodactyl.

## Как работать с пользователем

- Общение и документация — по-русски.
- Для больших задач пользователь просит раскидывать работу на агентов.
- В документации использовать анти-штамповое ядро авторского стиля: короткие абзацы, конкретика, без «в современном мире», без капса, без эмодзи. Персону и сленг в документацию не тащить.
- После изменений — коммит и пуш в `main`, если пользователь не сказал иначе. Деплой на живой сервер — только по отдельной просьбе.
