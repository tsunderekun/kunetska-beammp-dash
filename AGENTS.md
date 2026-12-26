# Project memory — Kunetska BeamMP Dashboard & KunetskaEvents

Это рабочая память для агентов. Читать перед изменениями в репозитории. Секретов, живых IP и ключей здесь быть не должно: репозиторий публичный.

## Что это за проект

Веб-панель на Flask и два мода `KunetskaEvents` — серверный и клиентский — для BeamMP-серверов в BeamNG.drive (не только приватных).

- Панель: статус и питание, логи/чат, карты/время, моды/плагины/модули, телеметрия/история/аналитика, заезды/пул/календарь, RBAC/PAM, уведомления, опциональная музыка, темы и логотип.
- Серверный мод: заезды и дерби, форматы `sprint`/`rally`/`ring`/`drag`/`derby`/`heat_final`, чекпоинты/финиш, ремонт/DNF, сферы и способности, дуэли, предложение заезда, кэш и оценка трасс, время, модерация, игровые админы.
- Клиентский мод: HUD-лидерборд, музыка, буст, recovery, способности, ready-check, дуэли, голосования, выбор машины, маркеры, звуки; RU/EN.
- Аудитория: русскоязычные игроки. Панель рассчитана на локальную сеть: не публиковать порт `8080` наружу без TLS-прокси.

## Жёсткие правила

1. **Никаких чужих BeamMP-модов в ядре.** Не строим на BeamJoy, BeamComp, CobaltEssentials, Nickel, ChronosMP, spencerpedia/BeamMP-Server-Manager, Pelican/Pterodactyl. Они могут быть только внешними опциональными адаптерами, без которых ядро работает.
2. **Свой стек.** BeamMP Server + наш Lua + Flask + Python stdlib. Всё остальное — по желанию и в самом конце.
3. **Лицензия MIT.** Чужой GPL-код не тащим, иначе меняется лицензия проекта.
4. **LuaJIT-лимиты.** В `kunetskaEvents.lua`, `main.lua` и `modScript.lua` не больше 200 верхнеуровневых `local` и меньше 60 upvalue на функцию (чекер предупреждает с 50). Новое состояние — полями таблиц (`M`, `racePath`, `raceMusic`), не новыми `local`. Проверка: `python scripts/check_lua_limits.py`.
5. **Публичный репозиторий.** Не коммитить пароли, SSH-ключи, AuthKey, реальные IP, токены, `.dashboard_secret`, содержимое `dashboard/data/`, runtime-файлы и сгенерированные архивы. В доках и релизных заметках не публиковать приватные IP, логины, внутренние хосты и пути/таймстемпы бэкапов.
6. **Опциональные интеграции — в самом конце.** Telegram/Discord-уведомления, Prometheus, Docker и музыка не должны быть фундаментом: ядро работает без них. Сначала ядро.
7. **Деплой только по явной просьбе.** Изменения в коде не означают, что можно трогать живой сервер.
8. **Без античита.** Исходим из честности игроков: серверные бинари BeamMP не наши, движение и события приходят от клиентов. Правила, детект по событиям и лог нарушений — для разбора, не для поимки читеров. Античит-задачи не брать.

## Роли

**Оркестратор:**

- интеграция, сборка, разрешение конфликтов, проверка, git, документация;
- деплой — только по явной просьбе;
- не пишет большие фичи и не ведёт исследования сам: это уходит агентам. Допустимы мелкие интеграционные правки.

**Агенты (subagent):**

- весь код фич и все исследования;
- один агент = один набор файлов; чужие файлы не трогать без согласования;
- не коммитить, не деплоить, не трогать живой сервер;
- проверять локально и сдавать отчёт с путями, командами проверки и результатом;
- если нужен живой тест — описать, что проверить, и вернуть оркестратору.

## Как ставить задачи агентам

- Указывать контекст, что прочитать, точные файлы, что сделать, как проверить и что не трогать.
- Давать приоритет P0/P1 и критерий готовности.
- Для исследований требовать факты, ссылки и «что не делать».
- Не давать агенту больше одного независимого набора файлов.
- **Дизайн-дебаты для крупных UI-задач.** Для аудита или редизайна интерфейса (панель и HUD отдельно) запускать 3 агентов на один и тот же набор файлов со скиллами `design-taste-frontend`, `emil-design-eng`, `impeccable`: первый раунд — read-only аудит и P0/P1/P2-предложения, второй — дебаты и голосование. Оркестратор сводит консенсусный план и отдаёт его пользователю до правок.

## Разрешённые модели

- `opencode-go/deepseek-v4.1-flash` — основной выбор по умолчанию, пока есть подписка и лимиты OpenCode Go (код, рутина, документация, исследования, архитектура, ревью; при необходимости `#high`).
- `deepseek/deepseek-flash` — фолбэк через DeepSeek API, только когда подписка или лимиты OpenCode Go закончились либо провайдер `opencode-go` недоступен.
- **Gemini через `agy`** — владелец разрешил дергать доступные модели Gemini через CLI `agy` (`agy models`, запуск `agy --print --model <model> "<prompt>"`) как дополнительного консультанта/исполнителя.

Другие модели и провайдеры (Claude, Grok, Slop, OpenCode-free, `posaprosu/gpt-*` и прочие) без явного разрешения владельца запрещены. Если разрешённая модель недоступна, сначала использовать фолбэк `deepseek/deepseek-flash`, а не искать обходные маршруты.

## Структура

- `dashboard/app.py` — точка входа Flask: конфиг/секреты/сессия, guard/CSRF/заголовки/error handler, общие пути, регистрация доменных модулей через `register(app, deps)`, re-export для `dashboard.<name>`, фоновые потоки.
- Доменные модули `dashboard/`: `panel_api.py` (вход/статус/язык/логотип), `server_control.py` (процесс, рестарт, время, карты, чат, логи, конфиг), `mods_api.py`, `events_api.py` (заезды/пул/календарь/оценка модов), `events_journal.py` (общий reader журнала событий), `events_state.py` (свежесть `state.json` и процесс сервера), `track_api.py`, `map_vote.py`, `race_configs.py` (встроенные конфиги заезда, валидация, сводки, `runtime/race_configs.json`), `race_proposal.py` (watcher `runtime/race_request.json`), `audio_module.py` + `audio_store.py` (опциональная музыка, `KUNETSKA_AUDIO=0`), `background.py` (реестр фоновых потоков), `db.py` (общий SQLite-lock и connection), `fsutil.py` (атомарная запись), `prometheus.py` (`GET /metrics`), `metrics.py`, `notify.py` + `proxy.py`, `moderation.py`, `game_admins.py`, `mod_versions.py`, `track_library.py` (SQLite-библиотека трасс, рейтинг).
- `dashboard/p0_backend.py` — фасад совместимости; реализация разнесена по `dashboard/p0_*.py`: `p0_core.py` (SQLite, RBAC, аудит), `p0_history.py`, `p0_analytics.py`, `p0_manifest.py`, `p0_backups.py`, `p0_modules.py`, `p0_calendar.py`, `p0_presets.py`, `p0_crash.py`, `p0_mods.py`, `p0_admin.py`, `p0_scheduler.py`, `p0_runtime.py`.
- `dashboard/templates/index.html` (разметка и inline-bootstrap роли), `login.html`; `dashboard/static/css/{tokens,p0,app}.css`; `dashboard/static/js/{app-core,app-status,app-mods,app-logs,app-events,app-mobile,app-system,p0,i18n,audio}.js`; `dashboard/static/i18n/*.json`; `scripts/dashboard_assets.py` собирает внешние ассеты для тестов.
- `plugins/server/KunetskaEvents/main.lua` — серверный мод; `modules.json` — реестр модулей (`bundle_version`). `modules.runtime`, `runtime/`, `time_state.json`, `moderation.json`, `settings.txt` — рабочие файлы сервера, не коммитятся.
- `plugins/client/KunetskaEvents/`: `scripts/KunetskaEvents/modScript.lua`, `lua/ge/extensions/kunetskaEvents.lua`, HUD `ui/modules/apps/KunetskaLeaderboard/` (`app.vue`, относительные `hud/*.js`, один `styles/app.scss`; SCSS-партиалы через `@import`/`@use` рантайм BeamNG не подхватывает), `art/sound/`, `settings/inputmaps/keyboard_kunetska.diff`, `lua/ge/extensions/core/input/actions/kunetska.json`. `scripts/hud_assets.py` собирает и проверяет HUD-ассеты.
- `plugins/client/winter/README.md` — зимние паки; собранные zip не коммитятся (`scripts/build_winter_packs.py`).
- `scripts/`: `check_lua_limits.py`, `dashboard_assets.py`, `hud_assets.py`, `verify_ui.py` (Playwright UI/a11y), `game_smoke.py` (игровой smoke: `agent-desktop` + BeamNG с `-luastdin` + SSH к одноразовому тестовому BeamMP-серверу), `game_smoke_vote.py`, `build_winter_packs.py`, `generate_vanilla_*.py`, `merge_modules_manifest.py`, `graphify_route_edges.py`; тесты — `scripts/tests/` (`test_docs_links.py`, `test_docs_sync.py`, `test_i18n_locales.py`, `test_i18n_gaps.py` и др.).
- `deploy/`: `install.sh`, `install_beammp_server.sh`, `docker/` (один контейнер: BeamMP + панель + клиентский мод, Supervisor, тома `beammp-data`/`dashboard-data`).
- `docs/`: `docs/README.md` — индекс; `docs/en/` — пользовательские доки на английском (`docs/en/installation.md`, `docs/en/dashboard.md`, `docs/en/events.md`, `docs/en/client-mod.md`, `docs/en/commands.md`, `docs/en/notifications.md`, `docs/en/docker.md`, `docs/en/roadmap.md`, `docs/en/ui-audit.md`, `docs/en/game-smoke.md`, `docs/en/releases/v1.8.6.md`), `docs/*.md` — русский исходник (`docs/installation.md`, `docs/dashboard.md`, `docs/events.md`, `docs/client-mod.md`, `docs/commands.md`, `docs/notifications.md`, `docs/docker.md`, `docs/roadmap.md`, `docs/ui-audit.md`, `docs/game-smoke.md`); архитектура и контракты только по-русски: `docs/architecture/` (`docs/architecture/modules.md`, `module-manager.md`, `fairness.md`), `docs/contracts/` (`p0.md`, `race-formats.md`, `track-cache.md`, `time-v2.md`, `docs/contracts/modules-runtime.md`, `ready-check.md`, `checkpoint-evidence.md`, `fairness-reset.md`); `docs/roadmap.md` — приоритеты; `docs/releases/` и `docs/en/releases/` — релизные заметки v1.4.0+ (старые v1.0–v1.3 кратко в `CHANGELOG.md`); `docs/diagrams/` — схемы RU/EN (01 runtime, 02 lifecycle, 03 car vote); `docs/screenshots/` — скриншоты; `docs/social-preview.png` — превью репозитория.
- Корень: `README.md`/`README.ru.md` (канон EN + русский исходник), 5 кратких переводов README (`de/es/fr/pl/pt-BR`), `CHANGELOG.md` (Keep a Changelog), `CONTRIBUTING.md`, `SECURITY.md`, `LICENSE` (MIT).
- `.github/workflows/checks.yml` — CI; `.github/ISSUE_TEMPLATE/*` и `.github/PULL_REQUEST_TEMPLATE.md` — шаблоны.

## Проверки перед коммитом

- Lua: `python scripts/check_lua_limits.py` — top-level locals, оценка upvalue, компиляция через LuaJIT. Тесты чекера: `python -m unittest scripts.tests.test_check_lua_limits -v`.
- Серверные гейты без игры: `python -m unittest scripts.tests.test_server_guard_lua -v` (нужен `lupa`, иначе скипается).
- Python: `python -m py_compile dashboard/*.py scripts/build_winter_packs.py` или `python -m compileall -q dashboard scripts/build_winter_packs.py`.
- JS: `node --check` для каждого `dashboard/static/js/*.js`, bootstrap из `index.html` и модулей HUD (в тестах `scripts/hud_assets.py::check_node_syntax`); для внешних ассетов панели — `scripts/dashboard_assets.py`.
- JSON: `dashboard/static/i18n/*.json`, `plugins/server/KunetskaEvents/modules.json`, `plugins/client/KunetskaEvents/ui/modules/apps/KunetskaLeaderboard/app.json`, `plugins/client/KunetskaEvents/lua/ge/extensions/core/input/actions/kunetska.json`, `plugins/client/KunetskaEvents/settings/inputmaps/keyboard_kunetska.diff`.
- Ссылки и синхронность доков: `python -m unittest scripts.tests.test_docs_links scripts.tests.test_docs_sync -v`; i18n: `python -m unittest scripts.tests.test_i18n_locales scripts.tests.test_i18n_gaps -v`; локальные пути в `AGENTS.md` проверять вручную/поиском.
- Полный набор тестов: `python -m unittest discover -s scripts/tests -p "test_*.py"` (или `-s scripts/tests -v` как в CI). Не коммитить `KunetskaWinter*.zip`.
- Игровой smoke (по необходимости, Windows с BeamNG + SSH к одноразовому тестовому серверу): `python scripts/game_smoke.py --ssh <user>@<host>`; первичная настройка — с `--setup-server` и `KUNETSKA_SMOKE_AUTH_KEY`. Живой сервер не использовать; подробности — `docs/game-smoke.md`/`docs/en/game-smoke.md`. Встроенный MCP BeamNG 0.41 на `/mcp` зависает; `Ctrl+L` в игре не нажимать (рвёт BeamMP).
- Перед коммитом: `git diff --check`.

## Текущее состояние

- Релиз `v1.8.6`, `bundle_version` в `modules.json` — `1.8.6`; заметки — `docs/releases/v1.8.6.md` и `docs/en/releases/v1.8.6.md`, история — `CHANGELOG.md`. По `docs/roadmap.md`/`docs/en/roadmap.md` P0–P3 закрыты; живые обновления — только по отдельной просьбе владельца (живой CT105, тестовый CT113; без IP и путей бэкапов в докладных). v1.8.6 выкачен на CT105 26.12.2026: панель, `modules.json` 1.8.6 и клиентский `KunetskaEvents.zip` (sha256 `5efbb091…c2f88`) обновлены, `beammp`/`beammp-dashboard` перезапущены и active, `[KunetskaEvents] Server plugin initialized!`, `GET /login` 200 с `data-theme="beamng-classic"`, `ke_time_available 1`; игрокам нужно переподключиться. Позже 26.12.2026 на CT105 выкачены UI-хотфиксы v1.8.6 (`3669e3a`, `e3a86b8`, `df37961`): обновлены `dashboard/static/css/{app,p0,tokens}.css`, затем `p0.css` (чипы рядом с названием); `beammp-dashboard` перезапущен и active (`NRestarts=0`), `beammp` не трогали. После выкатки тег `v1.8.6` смещён на коммит с open-source позиционированием для всех BeamMP-серверов, новым лого в README, чисткой дублей страницы статуса, обновлёнными скриншотами и social preview (включая `5e34904`). 27.12.2026 на CT105 выкачены поздние изменения v1.8.6: обновлены `templates/index.html`, `static/css/{app,tokens}.css`, `static/js/{app-core,app-system}.js`, все `static/i18n/*.json`, убраны дубли и зелёные точки статуса, порт заменён на uptime, `data/brand_logo.png` заменён новым лого (`docs/logo.png`, sha256 `9080318b…8846`); `beammp-dashboard` перезапущен и active (`NRestarts=0`), `GET /login` 200, `/branding/logo` 200, `beammp` не трогали. Затем 27.12.2026 на CT105 выкачен объединённый блок статуса и «Нагрузки» (`templates/index.html`, `static/css/{app,tokens}.css`): верхняя полоса сохраняет свой цвет, «Нагрузка» остаётся фоном обычной карточки в том же блоке; заодно на лайве снова заменён старый `data/brand_logo.png` на новый `docs/logo.png` (sha256 `9080318b…8846`). `beammp-dashboard` перезапущен и active (`NRestarts=0`), `GET /login` 200, `/branding/logo` 200, `beammp` не трогали. Граф graphify обновлён после изменений.
- После релиза в `main` вошли и отражены в доках: фикс времени `idle`/`finished` (`state.json` обновляется по минутам), фикс чекпоинтов на самопересекающихся трассах (`ke_cp_realign`, `self_overlap`, якорь после телепорта), свежий library-fallback ралли выбирает машину/режим заново, обновление сфер на каждом круге кольца (seed + (круг−1)·7919, id с префиксом круга), оценка мощности модов без `Power` по `.pc`/jbeam (`power_source=jbeam_config`), запрет узких кольцевых петель (`ring_overlap`), `ke_car_stats` для мощности/класса в HUD-интро, тема по умолчанию `beamng-classic`.
- Выбор машины: `car_pick_mode` — `random` (по умолчанию), `player` и `vote`. `player`: пикер `ke_car_pick` v2, фиксированный конфиг/seed на карточке, 12 полей `active_pool.txt`, характеристики и превью, ходы 30 с, окно ±15% после первого выбора, персональные `ke_prepare`. `vote`: `KE.carVote`, события `ke_car_vote`/`ke_vote_car`, общий список `K = max(3, min(9, N+1))`, раунд 20 с, живой счёт без имён, смена голоса, перегон 15 с при ничье и ≥3 голосах, победитель идёт общим `random`-путём; `blind` и реролл конфигов — Later, антиголос — DROP. Контракт — `docs/contracts/race-formats.md`.
- Модули: `modules.json` + `modules.runtime`; `powerups`, `time`, `hud` — после рестарта сервера/переподключения клиента, `history` — сразу; `core`, `race`, `admin` всегда включены; отсутствующий файл = всё включено; модель B (один ресурс + флаги).
- Форматы: `sprint`, `rally` (случайное покрытие `gravel`/`asphalt`), `ring` (простой замкнутый цикл 600–2000 м, 2–5 кругов, `ring_laps`), `drag` (1/4 или 1/8 мили, без сфер/бустов/CP), `derby` (CP выключены), `heat_final` (отбор + финал). Маршрут проверяется до отсчёта; при отказе в `countdown` — `route_retry`/`rally_retry` с fallback на библиотеку/повтор пикера. Детали — `docs/contracts/race-formats.md`, `docs/contracts/checkpoint-evidence.md`, `docs/events.md`/`docs/en/events.md`.
- Трассы: SQLite `track_library.py` (`tracks`/`track_seen`), проекция `runtime/` (`current_map.txt`, `tracks_index.txt`, `tracks/<id>.trk`), режимы `library`/`generate`, лимит `tracks_max` на бакет (25, 10..100), дедуп всегда включён; голоса после заезда `runtime/track_votes.ndjson` → `track_votes` → `runtime/tracks_rating.txt` (рейтинг + обкатка, окно `K=max(3, ceil(N/4))`); `tracks_index.txt` (`INDEX|1`) не меняется. Контракт — `docs/contracts/track-cache.md`.
- Ручного выбора финиша/старта нет. Конфиги заезда: 7 встроенных read-only + пользовательские; конфиг хранит правила и фильтры пула, но не список моделей; глобальные `countdown_sec`, `ready_check_enabled`, `car_pick_mode`, `language`, зимние шины и библиотека трасс — на вкладке «Настройки заездов» и конфигами не меняются. Календарь хранит снимок конфига; предложение заезда идёт через `runtime/race_request.json` и watcher `race_proposal.py`. `ke_prepare` — 26 полей, `ke_race_proposal` — 11, `ke_send_drag` — 10 (+ необязательный `seq=N`). Детали — `docs/events.md`, `docs/en/events.md`, `docs/dashboard.md`, `docs/en/dashboard.md`.
- Правила и честность: лимит ресетов, ready-check (opt-in), серверные CP-доказательства/штрафы/лимит DQ/`ke_offroute`/сектор/рывок, защита от Ctrl-драга, авто-DNF, бесплатный ремонт после механической поломки, временный ghosting 12 с, коллизии, сезонные очки 10/8/6/4/2/1 +1 финишёру; `powerup_mode`: `abilities`/`arcade`/`hardcore`/`mixed`/`mystery`/`off`; у `???` личный мешок. См. `docs/events.md`, `docs/contracts/checkpoint-evidence.md`, `docs/contracts/fairness-reset.md`, `docs/contracts/ready-check.md`.
- Зимние шины: `KunetskaWinterStock.zip` + `KunetskaWinterMod_<model>.zip` (`scripts/build_winter_packs.py`, в git не хранить), настройки `winter_tires_mode`/`winter_maps` в `pool_config.json`, `winter_tires=1/0` в `settings.txt`, config-паки по `ke_config_pack.json`. Детали — `docs/events.md`.
- Клиент и HUD: `/ke` — настройки HUD (показывать/вид/язык, звуки сфер), изолированные часы `hud/clock.js`, `hud/carPick.js`, `hud/carVote.js`, `hud/sounds.js`, оценка трасс в итогах, дуэли 1×1, локальный RU/EN и серверный `SET_LANGUAGE`; `ke_uiHudReady` переотправляет активные оверлеи; без новых top-level `local`. «Горячая картошка» и вкладка «Приколы» удалены; race-сферы/способности и календарный `free_roam` остались.
- Панель: плавающий чат, мобильная версия ≤900px, роли `admin`/`operator`/`viewer` (PAM + локальные пользователи), `moderation.json` схема v3, игровые админы `admins.txt`, jump-ссылки, вкладка «Настройки заездов», рейтинг трасс в библиотеке, модалки кика/мута/бана, 44px тач-цели, токены без hex вне `tokens.css`, i18n-паритет 7 словарей, 10 тем (по умолчанию BeamNG Classic, включая Liquid Glass/Material You 3/BeamNG Modern/Legacy), логотип в `dashboard/data/`, уведомления targets в `dashboard/data/notify.json`, опциональная музыка (`KUNETSKA_AUDIO=0`), `GET /metrics` только агрегаты. Подробности — `docs/dashboard.md`/`docs/en/dashboard.md`.
- Время и состояние: ChronosMP не используется; runtime-файлы в `Resources/Server/KunetskaEvents/runtime` (0700), fallback — приватный `$XDG_RUNTIME_DIR/kunetska_events_runtime` (без `/tmp/kunetska_*`), там же `modules.runtime`, `state.json`, `events.ndjson`, `cmd.txt`, `players.json`; `time_state.json` и `moderation.json` рядом с `main.lua`. `events.ndjson` ротируется поколениями `events.ndjson.<epoch>-<seq>`, осиротевший `race_start` закрывается `race_end` `reason=server_restart`. `docs/contracts/time-v2.md`, `docs/contracts/p0.md`.
- Docker: `deploy/docker/`, один контейнер, PAM-пользователь `admin`, проверено на Ubuntu 24.04; Pterodactyl вне рамок. Установка и данные — `docs/installation.md`/`docs/en/installation.md`.
- Документация и сообщество: `docs/README.md` — хаб; RU/EN пары синхронизируются `test_docs_sync.py`; старые релизы v1.1–v1.3 удалены из `docs/releases/`, v1.4.0+ оставлены; `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, шаблоны `.github/` добавлены. AI-агенту при правках сохранять маркеры `test_docs_sync.py` и запрещённые маркеры `test_removed_features.py`.
- Волна 1 UI/доступности панели после дизайн-дебатов (`fixing-accessibility`, `design-motion-principles`, `impeccable`): логин без прыжка `.pw-toggle`/900px, skip-link и единый `page-title`/H1, DOM System/Time/Calendar без CSS `order`, компактный сайдбар с fade, roving tabindex видимых вкладок, тихие live-регионы + inline-ошибки, модалки/чат на `.is-open`/`allow-discrete` с немедленным возвратом фокуса, sr-only подписи/`scope` таблиц, `aria-describedby` и i18n динамики, inert соседей мобильного drawer, hover только precise pointer, Liquid Glass без blur у карточек/двойного blur overlay и без fixed-фона на ≤900px. Тесты `test_panel_wave1_ui.py`, `test_panel_wave1_js.py`; полный прогон — 1251 OK.

## Приоритеты

Полный план — в `docs/roadmap.md` / `docs/en/roadmap.md`. Коротко: P0–P3 закрыты. Следующий этап CSP — вынос inline-обработчиков и nonce. Speed Trap / Speed Zone — Later, только Phase 1. Продолжения `vote`: 1.1 (реролл конфигов) — Later/выкл., 3 (`blind`) — Later-флаг, 4 — DROP; политика ничьей — константа сервера. Не строим AI-грид, видео-клипы и Pterodactyl; ghosting/синие флаги/auto-DQ по контактам — только после двухклиентского прототипа. Удалённую legacy-совместимость не возвращать; античит вне рамок.

## Как работать с пользователем

- Общение с владельцем — по-русски, коротко и по делу. Пользовательские доки — `docs/en/` (канон) и `docs/*.md` (русский исходник), индекс — `docs/README.md`; архитектура и контракты — по-русски. При правке пользовательской функциональности обновляй `docs/` и `docs/en/` синхронно; README-переводы сообщества краткие и поддерживаются по возможности.
- **Обязательно уточнять детали через `question`.** До начала любой задачи или изменения, если не хватает вводных или есть развилка, неоднозначность, вкусовое/продуктовое решение (UI, тексты, приоритеты, границы изменений, формат данных, поведение), оркестратор и любой агент обязаны задать уточняющие вопросы инструментом `question` с конкретными вариантами ответов. Не угадывать и не начинать работу с догадок. Если пользователь уже дал явный ответ — следовать ему и не переспрашивать.
- Для больших задач пользователь просит раскидывать работу на агентов. Мелкие интеграционные правки оркестратор делает сам.
- Модель выбирать по разделу выше: основной выбор — `opencode-go/deepseek-v4.1-flash`, фолбэк — `deepseek/deepseek-flash`. Другие модели — только с явного разрешения владельца.
- В документации — короткие абзацы, конкретика, без «в современном мире», капса и эмодзи. Персону и сленг в документацию не тащить.
- Коммитит только оркестратор, после проверки. Сообщения по-английски, коротко. После изменений оркестратор коммитит и пушит в `main`, если пользователь не сказал иначе.
- Агенты не коммитят и не деплоят. Деплой на живой сервер — только по отдельной просьбе владельца.
