# Project memory — Kunetska BeamMP Dashboard & KunetskaEvents

Это рабочая память для агентов. Читать перед изменениями в репозитории. Секретов, живых IP и ключей здесь быть не должно: репозиторий публичный.

## Что это за проект

Приватный BeamMP-сервер для друзей: веб-панель на Flask и два мода `KunetskaEvents` — серверный и клиентский.

- Панель: статус и питание, логи/чат, карты/время, моды/плагины/модули, телеметрия/история/аналитика, заезды/пул/календарь, RBAC/PAM, уведомления, опциональная музыка.
- Серверный мод: заезды и дерби, форматы `sprint`/`rally`/`ring`/`drag`/`derby`/`heat_final`, чекпоинты/финиш, ремонт/DNF, сферы и способности, дуэли, предложение заезда, кэш трасс, время, модерация, игровые админы.
- Клиентский мод: HUD-лидерборд, музыка, буст, recovery, способности, ready-check, дуэли, голосования, маркеры, звуки; RU/EN.
- Аудитория: русскоязычные игроки. Панель рассчитана на локальную сеть: не публиковать порт `8080` наружу без TLS-прокси.

## Жёсткие правила

1. **Никаких чужих BeamMP-модов в ядре.** Не строим на BeamJoy, BeamComp, CobaltEssentials, Nickel, ChronosMP, spencerpedia/BeamMP-Server-Manager, Pelican/Pterodactyl. Они могут быть только внешними опциональными адаптерами, без которых ядро работает.
2. **Свой стек.** BeamMP Server + наш Lua + Flask + Python stdlib. Всё остальное — по желанию и в самом конце.
3. **Лицензия MIT.** Чужой GPL-код не тащим, иначе меняется лицензия проекта.
4. **LuaJIT-лимиты.** В `kunetskaEvents.lua`, `main.lua` и `modScript.lua` не больше 200 верхнеуровневых `local` и меньше 60 upvalue на функцию (чекер предупреждает с 50). Новое состояние — полями таблиц (`M`, `racePath`, `raceMusic`), не новыми `local`. Проверка: `python scripts/check_lua_limits.py`.
5. **Публичный репозиторий.** Не коммитить пароли, SSH-ключи, AuthKey, реальные IP, токены, `.dashboard_secret`, содержимое `dashboard/data/`, runtime-файлы и сгенерированные архивы.
6. **Опциональные интеграции — в самом конце.** Telegram/Discord-уведомления, Prometheus, Docker и музыка не должны быть фундаментом: ядро работает без них. Сначала ядро.
7. **Деплой только по явной просьбе.** Изменения в коде не означают, что можно трогать живой сервер.
8. **Без античита.** Исходим из честности игроков: серверные бинари BeamMP не наши, движение и события приходят от клиентов. Правила, детект по событиям и лог нарушений — для разбора, не для поимки читеров. Античит-задачи не брать.

## Роли

**Оркестратор (текущая сессия):**

- интеграция, сборка, разрешение конфликтов, проверка, git, документация;
- деплой — только по явной просьбе;
- не пишет большие фичи и не ведёт исследования сам: это уходит агентам. Допустимы мелкие интеграционные правки, если агент на них был бы дольше.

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
- **Дизайн-дебаты для крупных UI-задач.** Для аудита или редизайна интерфейса (панель и HUD отдельно) запускать 3 агентов на один и тот же набор файлов, каждый со своим скиллом: `design-taste-frontend`, `emil-design-eng`, `impeccable`. Первый раунд — read-only аудит и P0/P1/P2-предложения. Второй раунд — дебаты: каждый читает отчёты двух других, критикует спорные места, исправляет фактические ошибки, предлагает компромиссы и голосует за решения. Оркестратор сводит консенсусный план и отдаёт его пользователю на согласование до правок. Практика закреплена после аудита панели и HUD v1.6.0.

## Разрешённые модели

Список ниже действует для этого проекта. Другие модели и провайдеры — только с отдельного разрешения владельца.

- `opencode-go/deepseek-v4.1-flash` — основной выбор по умолчанию, пока есть подписка и лимиты OpenCode Go: код, рутина, документация, исследования, архитектура, ревью (при необходимости вариант `#high`). Предпочитать эту модель для оркестратора и агентов.
- `deepseek/deepseek-flash` — фолбэк через DeepSeek API, только когда подписка или лимиты OpenCode Go закончились либо провайдер `opencode-go` недоступен.
- **Gemini через `agy`** — владелец разрешил дергать любые доступные модели Gemini через CLI `agy` в PowerShell или командной строке: список моделей — `agy models` (например, `gemini-helium-high/xhigh/medium/low`, `gemini-4-hydrogen-high/xhigh/medium/low`), запуск — `agy --print --model <model> "<prompt>"`. Использовать как дополнительного консультанта/исполнителя, не заменяя основную модель без необходимости.

Другие модели и провайдеры (включая Claude, Grok, Slop, OpenCode-free, `posaprosu/gpt-*` и прочие) без явного разрешения владельца запрещены. Если разрешённая модель недоступна, сначала использовать фолбэк `deepseek/deepseek-flash`, а не искать обходные маршруты.

## Структура

- `dashboard/app.py` — точка входа Flask: конфиг/секреты/сессия, guard/CSRF/заголовки/error handler, общие пути, регистрация доменных модулей через `register(app, deps)`, re-export для `dashboard.<name>`, фоновые потоки.
- Доменные модули `dashboard/`: `panel_api.py` (вход/статус/язык/логотип), `server_control.py` (процесс, рестарт, время, карты, чат, логи, конфиг), `mods_api.py`, `events_api.py` (заезды/пул/календарь), `track_api.py`, `map_vote.py`, `race_configs.py` (встроенные конфиги заезда, валидация, сводки, `runtime/race_configs.json`), `race_proposal.py` (watcher `runtime/race_request.json`), `audio_module.py` + `audio_store.py` (опциональная музыка, `KUNETSKA_AUDIO=0`), `prometheus.py` (`GET /metrics`), `metrics.py`, `notify.py` + `proxy.py`, `moderation.py`, `game_admins.py`, `mod_versions.py`, `track_library.py`.
- `dashboard/p0_backend.py` — фасад совместимости; реализация разнесена по доменным `dashboard/p0_*.py`: `p0_core.py` (SQLite, RBAC, аудит), `p0_history.py`, `p0_analytics.py`, `p0_manifest.py`, `p0_backups.py`, `p0_modules.py`, `p0_calendar.py`, `p0_presets.py`, `p0_crash.py`, `p0_mods.py`, `p0_admin.py`, `p0_scheduler.py`, `p0_runtime.py`.
- `dashboard/templates/index.html` (разметка и inline-bootstrap роли), `login.html`; `dashboard/static/css/{tokens,p0,app}.css`; `dashboard/static/js/{app-core,app-status,app-mods,app-logs,app-events,app-mobile,app-system,p0,i18n,audio}.js`; `dashboard/static/i18n/*.json`; `scripts/dashboard_assets.py` собирает внешние ассеты для тестов.
- `plugins/server/KunetskaEvents/main.lua` — серверный мод; `modules.json` — реестр модулей (`bundle_version`). `modules.runtime`, `runtime/`, `time_state.json`, `moderation.json`, `settings.txt` — рабочие файлы сервера, не коммитятся.
- `plugins/client/KunetskaEvents/`: `scripts/KunetskaEvents/modScript.lua`, `lua/ge/extensions/kunetskaEvents.lua`, HUD `ui/modules/apps/KunetskaLeaderboard/` (`app.vue`, относительные `hud/*.js`, один `styles/app.scss`; SCSS-партиалы через `@import`/`@use` рантайм BeamNG не подхватывает), `art/sound/`, `settings/inputmaps/keyboard_kunetska.diff`, `lua/ge/extensions/core/input/actions/kunetska.json`. `scripts/hud_assets.py` собирает и проверяет HUD-ассеты.
- `plugins/client/winter/README.md` — зимние паки; собранные zip не коммитятся (`scripts/build_winter_packs.py`).
- `scripts/`: `check_lua_limits.py`, `dashboard_assets.py`, `hud_assets.py`, `verify_ui.py` (Playwright UI/a11y), `game_smoke.py` (игровой sprint-smoke: `agent-desktop` + прямой запуск BeamNG с `-luastdin` + SSH к одноразовому тестовому BeamMP-серверу, фикстура без live), `build_winter_packs.py`, `generate_vanilla_*.py`, `merge_modules_manifest.py`, `graphify_route_edges.py` (пост-проход к `graphify-out/`, сам каталог в `.gitignore`); тесты — `scripts/tests/` (`test_docs_links.py` проверяет относительные ссылки в `README*.md` и `docs/`).
- `deploy/`: `install.sh`, `install_beammp_server.sh`, `docker/` (один контейнер: BeamMP + панель + клиентский мод, Supervisor, тома `beammp-data`/`dashboard-data`).
- `docs/`: `docs/README.md` — индекс; `docs/en/` — канонические пользовательские доки на английском, `docs/*.md` — русский исходник; архитектура и контракты только по-русски (`docs/architecture/`, `docs/contracts/`: `p0.md`, `race-formats.md`, `track-cache.md`, `time-v2.md`, `modules-runtime.md`, `ready-check.md`, `checkpoint-evidence.md`, `fairness-reset.md`); `docs/roadmap.md` — приоритеты, `docs/releases/` — релизные заметки, `docs/screenshots/` — скриншоты.
- `.github/workflows/checks.yml` — эталонный набор CI-проверок.

## Проверки перед коммитом

- Lua: `python scripts/check_lua_limits.py` — top-level locals, оценка upvalue, компиляция через LuaJIT для трёх целей. Тесты чекера: `python -m unittest scripts.tests.test_check_lua_limits -v`.
- Серверные гейты без игры: `python -m unittest scripts.tests.test_server_guard_lua -v` — allowlist, роли, троттлинг, ранний финиш. Нужен `lupa` с Lua 5.3/5.4, иначе тест скипается.
- Python: `python -m py_compile dashboard/*.py scripts/build_winter_packs.py` (в CI bash) или `python -m compileall -q dashboard scripts/build_winter_packs.py`.
- JS: `node --check` для каждого `dashboard/static/js/*.js`, bootstrap из `index.html` и модулей HUD (в тестах `scripts/hud_assets.py::check_node_syntax`); для внешних ассетов панели тесты используют `scripts/dashboard_assets.py`.
- JSON: `dashboard/static/i18n/*.json`, `plugins/server/KunetskaEvents/modules.json`, `plugins/client/KunetskaEvents/ui/modules/apps/KunetskaLeaderboard/app.json`, `plugins/client/KunetskaEvents/lua/ge/extensions/core/input/actions/kunetska.json`, `plugins/client/KunetskaEvents/settings/inputmaps/keyboard_kunetska.diff`.
- Ссылки в `README*.md` и `docs/`: `python -m unittest scripts.tests.test_docs_links -v`; локальные пути в `AGENTS.md` проверять вручную/поиском.
- Полный набор тестов: `python -m unittest discover -s scripts/tests -p "test_*.py"` (или `-s scripts/tests -v` как в CI). Не коммитить `KunetskaWinter*.zip`.
- Игровой smoke (по необходимости, нужна Windows с BeamNG + SSH к одноразовому тестовому серверу): `python scripts/game_smoke.py --ssh <user>@<host>`; первичная настройка — с `--setup-server` и `KUNETSKA_SMOKE_AUTH_KEY` в окружении. Скрипт сам через `agent-desktop` (`npm install -g agent-desktop`) запускает BeamMP Launcher и напрямую BeamNG с `-luastdin`, подключается через `MPCoreNetwork.connectToServer`, проходит CP/финиш и закрывает игру. Живой сервер не использовать; подробности — `docs/game-smoke.md`. Встроенный MCP BeamNG 0.41 на `/mcp` зависает; `Ctrl+L` в игре не нажимать (рвёт BeamMP).
- Перед коммитом: `git diff --check`.

## Текущее состояние

- Релиз `v1.6.1`, `bundle_version` в `modules.json` — `1.6.1`; заметки: `docs/releases/v1.6.1.md` и `docs/en/releases/v1.6.1.md` (предыдущий v1.6.0 — рядом). По `docs/roadmap.md` P0–P3 закрыты; подробности и списки «что не делаем» — там, не дублировать сюда. В v1.6.1 вошли: вкладка «Настройки заездов» (глобальные отсчёт/ready-check/язык/зимние шины/библиотека трасс), независимый пул машин при применении конфигов, проверка маршрутов до отсчёта с fallback, чекпоинты 120 м + swept, `race_amend` для `heat_final`, P1/P2 панели и HUD, разгрузка LuaJIT (`main.lua` 138 locals / 40 upvalues, клиент 120 / 47) и ночной `scripts/game_smoke.py` (форматы + повторы); живой сервер обновляется только по отдельной просьбе.
- Пост-релизный техдолг в `main` (поверх v1.6.1): picker-токен `seq=N` (опциональный хвост, legacy без токена принимается), фикс кэша `.trk` при `heat_final`+`startByPid`, серверная очистка standings в дуэли, onRoad-fallback решётки drag/duel, дедлайн/кэш `buildAdj` дуэли, регрессионные тесты `heat_final`/дерби, финальный рефакторинг LuaJIT (`main.lua` 79 locals / 21 upvalue, клиент 82 / 21; CI-храповик в `test_check_lua_limits.py`), ring R-11 (2-core, LRU-кэш `_buildRingRoute`, дедлайн), R-07 (TTL слота сборки 4 с), транзакционный rollback `KE_TRACK.applySelection` и фикс ралли (strict pure surface, валидация финиша, несхлопывающийся стартовый пул, откат `finish_point` при отмене), pre-start 35 м для drag/duel, событие `ke_finish_rejected` (сброс `localFinished`/заморозки при отказе финиша), временный гостинг 12 с во всех окнах (старт после `GO`, recovery, возврат на CP/старт; `ke_ghost` `pid|12`, `KE.const.GHOST_SECONDS`) и объединённый поиск drag/duel-пикеров (`M._pickDragDuelRoute`); ring R-12/duel strict tier/anti-cheat — DROP.
- Модули: `modules.json` + проекция `modules.runtime`. `powerups`, `time`, `hud` переключаются с рестартом сервера/переподключением клиента, `history` — сразу, без рестарта; `core`, `race`, `admin` всегда включены. Отсутствующий файл флагов = все включены; физического разделения на отдельные BeamMP-ресурсы нет и в обозримом будущем не планируется: остаёмся на модели B (один ресурс + флаги), возврат к модели A — только после smoke загрузчика на целевом BeamMP (`docs/architecture/modules.md`, `docs/contracts/modules-runtime.md`).
- Форматы заездов: `sprint`, `rally` (случайное покрытие `gravel`/`asphalt` и подбор конфигурации под него), `ring` (замкнутый цикл 600–2000 м, 2–5 кругов, общий маршрут), `drag` (авто-поиск прямой 1/4 или 1/8 мили, без сфер/бустов/чекпоинтов), `derby` (чекпоинты принудительно выключены), `heat_final` (отбор + финал, лучшие `min(8, max(2, ceil(N/2)))`); неизвестный формат падает в `sprint`. Маршрут `rally`/`sprint`/`heat_final`/`ring`/`drag` проверяется до отсчёта; при отказе в `countdown` сервер через `state.route_retry`/`state.rally_retry` принудительно берёт enabled-трассу библиотеки (даже ниже `tracks_max`) или повторяет пикер и только потом отменяет без мусорной истории. Чекпоинты: окно прогресса ±120 м для всех форматов, swept-проверка плоскости между кадрами, диагностика отказов на клиенте и `cp_ignored` на сервере. Детали — `docs/contracts/race-formats.md`, `docs/contracts/checkpoint-evidence.md` и `docs/events.md`/`docs/en/events.md`.
- Трассы: SQLite-библиотека `track_library.py` (`tracks`/`track_seen`), runtime-проекция `current_map.txt`/`tracks_index.txt`/`tracks/<id>.trk`, режимы `library`/`generate` (`tracks_mode`, неизвестное значение → `library`), лимит `tracks_max` на бакет (по умолчанию 25, 10..100), дедупликация всегда включена, имена генерируются как `Adjective Noun`; сервер выбирает трассу и шлёт `ke_track` перед `ke_prepare`, клиент отправляет `ke_track_submit`. Источник правды — `docs/contracts/track-cache.md`.
- Финиш/старт — только по дорожному графу с ранжированием по прямой, ручного выбора финиша/старта в панели нет; дерби — формат заезда. Конфиги заезда объединены в один блок: 7 встроенных read-only (`builtin:sprint`, `rally`, `ring`, `drag`, `derby`, `heat_final`, `abilities`) и пользовательские; конфиг хранит правила и характеристики пула (классы, мощность, коробки, `bomzh_filter`), но не списки моделей: выбор конкретных машин (`enabled_vanilla`/`enabled_mods`) — глобальный, применение конфига его не сбрасывает, а применяет фильтры поверх выбранного пула. Глобальные настройки `countdown_sec`, `ready_check_enabled`, `language`, `winter_tires_mode`/`winter_maps`, `tracks_mode`/`tracks_max`/`tracks_dedupe` — не часть конфига: конфиги и снимки календаря их не меняют (`apply_race_preset_config` их блокирует), старые пресеты чистятся миграцией через `LEGACY_PRESET_FIELDS`, панель обновляет поля после внешнего применения конфига. В панели они вынесены на вкладку «Настройки заездов» (`data-tab="race-settings"`): отсчёт, Ready-check, язык мода, зимние шины, «Библиотека трасс»; в «Заездах» остались конфиги, правила, участники, дуэли и пул. Встроенные можно копировать; оператор меняет/удаляет свои, админ — любые пользовательские. Календарь создаёт заезд только по конфигу и хранит его снимок. Предложение заезда в HUD выбирает конфиг из `runtime/race_configs.json` (или случайный встроенный); после голосования сервер пишет `runtime/race_request.json`, watcher панели применяет конфиг и ставит `START_RACE`. Legacy-команды и короткие wire-форматы удалены: `ke_prepare` — 26 полей, `ke_race_proposal` — 11 (show), `ke_send_drag` — 10 обязательных полей (+ необязательный 11-й `seq=N` при picker-токене). Детали — `docs/events.md`, `docs/en/events.md`, `docs/dashboard.md`.
- Правила и честность: лимит ресетов, ready-check (opt-in), cut detection/штрафы/лимит DQ, защита от Ctrl-драга, авто-DNF, ремонт (включая бесплатный после поломки), временный ghosting 5 с после `GO`/recover/возврата на CP, коллизии, сезонные очки 10/8/6/4/2/1 +1 финишёру (DNF/DQ и промежуточный `heat_final` — 0). `powerup_mode`: `abilities` — классовые способности, `arcade`/`hardcore`/`mixed`/`mystery` — сферы, `off` — без них; у `???` персональный мешок и `ke_mystery_used`/`ke_mystery_penalty`. См. `docs/events.md`, `docs/contracts/checkpoint-evidence.md`, `docs/contracts/fairness-reset.md`, `docs/contracts/ready-check.md`.
- Зимние шины: `KunetskaWinterStock.zip` + `KunetskaWinterMod_<model>.zip` (собираются `scripts/build_winter_packs.py`, в git не хранятся); `winter_tires_mode`/`winter_maps` в `pool_config.json`, `winter_tires=1/0` в `settings.txt`; конфиг-паки определяются по `ke_config_pack.json`. Детали — `docs/events.md`.
- HUD и клиент: `/ke` — настройки HUD, сгруппированные по «Показывать»/«Вид»/«Язык» (прозрачность, масштаб 100/120%, компактность, локальный RU/EN, маркеры BeamNG и фолбэк на `debugDrawer`), таймеры кольца/заезда изолированы в `hud/clock.js`; в гонке двухстрочная шапка, в лобби действия над таблицей, прогресс ready-check/голосований/дуэлей, кулдаун способностей дугой, пикеры итогов и трасс с фильтрами. Язык KE в `settings.txt` (`en` по умолчанию, `SET_LANGUAGE`). Дуэли 1×1 из HUD или `/duel`/`/accept`/`/decline`: одна машина, общий старт, 3-2-1-GO, финиш по плоскости, 20-минутный таймаут, победа не идёт в `/top`. «Горячая картошка» и вкладка «Приколы» удалены; race-сферы/способности и календарный `free_roam` остались.
- Панель: чат — плавающее окно, отдельной вкладки в сайдбаре нет; мобильная версия ≤900 px с нижней навигацией; роли `admin`/`operator`/`viewer` (PAM + локальные пользователи), модерация `moderation.json` схема v3, игровые админы `admins.txt` (`ADM`/`ADMIN`/`OWNER`); jump-ссылки в «Истории»/«Системе», вкладка «Настройки заездов» для глобальных настроек, раздельные подписи PAM/RBAC и локальных пользователей, модалки кика/мута/бана через `p0Prompt`/`p0Confirm`, 44px тач-цели, токены без hex вне `tokens.css`, i18n-паритет 7 словарей; темы и логотип — `docs/dashboard.md`; уведомления Discord/Telegram/webhook напрямую из панели (`targets`), токены только в `dashboard/data/`; опциональная музыка отключается `KUNETSKA_AUDIO=0`; `GET /metrics` — только агрегаты для Prometheus.
- Время и состояние: ChronosMP не используется; время/чат/статус — `KunetskaEvents` и консоль BeamMP; runtime-файлы лежат в `Resources/Server/KunetskaEvents/runtime` (0700) с fallback в `/tmp`; там же `modules.runtime`, `state.json`, `events.ndjson`, `cmd.txt`, `players.json`; `time_state.json` и `moderation.json` рядом с `main.lua`. `docs/contracts/time-v2.md`, `docs/contracts/p0.md`.
- Манифест модов: SHA-256/размер/версия кэшируются по размеру и mtime в `dashboard/data/mod_manifest_cache.json` (`KUNETSKA_MANIFEST_CACHE`), кэш греется фоновым потоком; фронтенд ждёт `/api/p0/mods*` и `/api/p0/crash/scan` до 60 с (полный скан 2.5 ГБ долгий).
- Docker: `deploy/docker/`, один контейнер, PAM-пользователь `admin`, проверено на Ubuntu 24.04; Pterodactyl вне рамок. Установка и данные — `docs/installation.md`/`docs/en/installation.md`.

## Приоритеты

Полный план — в `docs/roadmap.md` / `docs/en/roadmap.md`. Коротко: P0, P1, P2 и P3 закрыты; не строим AI-грид, видео-клипы и Pterodactyl; ghosting/синие флаги/auto-DQ по контактам — только после двухклиентского прототипа. Удалённую legacy-совместимость не возвращать.

## Как работать с пользователем

- Общение с владельцем — по-русски, коротко и по делу. Пользовательские доки — `docs/en/` (канон) и `docs/*.md` (русский исходник), индекс — `docs/README.md`; архитектура и контракты — по-русски. При правке пользовательской функциональности обновляй `docs/` и `docs/en/` синхронно; README-переводы сообщества не обязательны.
- **Обязательно уточнять детали через `question`.** До начала любой задачи или изменения, если не хватает вводных или есть развилка, неоднозначность, вкусовое/продуктовое решение (UI, тексты, приоритеты, границы изменений, формат данных, поведение), оркестратор и любой агент ОБЯЗАНЫ задать уточняющие вопросы инструментом `question` с конкретными вариантами ответов. Не угадывать и не начинать работу с догадками. Вопросы задавать до правок; новая развилка по ходу — остановиться и спросить. Если пользователь уже дал явный ответ — следовать ему и не переспрашивать то же самое.
- Для больших задач пользователь просит раскидывать работу на агентов. Мелкие интеграционные правки оркестратор делает сам.
- Модель выбирать по разделу выше: основной выбор — `opencode-go/deepseek-v4.1-flash`, фолбэк при закончившейся подписке/лимитах OpenCode Go или недоступности провайдера — `deepseek/deepseek-flash`. Другие модели — только с явного разрешения владельца.
- В документации — короткие абзацы, конкретика, без «в современном мире», капса и эмодзи. Персону и сленг в документацию не тащить.
- Коммитит только оркестратор, после проверки. Сообщения по-английски, коротко. После изменений оркестратор коммитит и пушит в `main`, если пользователь не сказал иначе.
- Агенты не коммитят и не деплоят. Деплой на живой сервер — только по отдельной просьбе владельца.
