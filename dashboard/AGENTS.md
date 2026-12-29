# dashboard/ — Flask-панель

Локальные правила для панели. Общие правила проекта — в корневом `AGENTS.md`.

- Точка входа — `app.py`: конфиг/секреты/сессия, guard/CSRF/заголовки/error handler, регистрация доменных модулей через `register(app, deps)`, re-export имён, фоновые потоки. Не тащить новую логику в `app.py` без нужды.
- Доменные модули: `panel_api.py`, `server_control.py`, `mods_api.py`, `events_api.py` (заезды/пул/календарь/оценка модов), `events_journal.py`, `events_state.py`, `track_api.py`, `map_vote.py`, `race_configs.py`, `race_proposal.py`, `audio_module.py`/`audio_store.py` (опциональная музыка, `KUNETSKA_AUDIO=0`), `background.py`, `db.py` (общий SQLite-lock), `fsutil.py` (атомарная запись), `prometheus.py`/`metrics.py`, `notify.py`+`proxy.py`, `moderation.py`, `game_admins.py`, `mod_versions.py`, `track_library.py`.
- `p0_backend.py` — фасад совместимости; реализация в `p0_core.py` (SQLite, RBAC, аудит), `p0_history.py`, `p0_analytics.py`, `p0_manifest.py`, `p0_backups.py`, `p0_modules.py`, `p0_calendar.py`, `p0_presets.py`, `p0_crash.py`, `p0_mods.py`, `p0_admin.py`, `p0_scheduler.py`, `p0_runtime.py`.
- Шаблоны: `templates/index.html` (разметка + inline-bootstrap роли), `templates/login.html`. Не переносить bootstrap/стили обратно в один инлайн-блок.
- Статика: `static/css/{tokens,p0,app}.css`, `static/js/{app-core,app-status,app-mods,app-logs,app-events,app-mobile,app-system,p0,i18n,audio}.js`, `static/i18n/*.json` (7 словарей: ru, en, de, es, fr, pl, pt-br).
- **Токены и темы.** Цвета — только в `tokens.css` (семантические токены и `html[data-theme="…"]`), в `app.css`/`p0.css` hex не добавлять. Тема по умолчанию — `beamng-classic`. Темы не ломать: `test_themes.py`, `test_theme_layout_fixes.py`.
- **i18n.** Новые строки — во все 7 словарей; вторичные локали без кириллицы и без непереведённого английского; динамические строки — через хелперы `ki18n`. Тесты: `test_i18n_locales.py`, `test_i18n_gaps.py`, `test_dashboard_polish.py`.
- **Доступ.** Роли `admin`/`operator`/`viewer`, PAM + локальные пользователи; `DASHBOARD_ALLOWED_USERS` без дефолтного логина. Секреты и `data/` не коммитить.
- **Удалённые функции не возвращать** (см. `scripts/tests/test_removed_features.py`); опциональные интеграции не делать фундаментом.
- Проверки панели: `python -m py_compile dashboard/*.py`, `python -m unittest discover -s scripts/tests -p "test_*.py"`, `node --check dashboard/static/js/*.js`, `python scripts/verify_ui.py` (нужен стенд/демо-стенд и `DASH_PASS`).
