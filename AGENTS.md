# Kunetska BeamMP Dashboard & KunetskaEvents

> ## ПРИОРИТЕТ #1 — ВСЕГДА ИСПОЛЬЗОВАТЬ ВОРКЕРОВ
>
> **Оркестратор обязан делегировать работу воркерам, а не делать всё сам в одном контексте.** Перед началом любой задачи (кроме совсем мелкого вопроса или одной правки в одном файле) сначала разбей её на независимые подзадачи с непересекающимися файлами и запусти воркеров через `subagent` параллельно. Сам оркестратор только планирует, интегрирует результаты, проверяет, коммитит и пушит. Если работа не делегирована — это ошибка процесса. Для аудита, исследований, тестов, документации, кода и HUD — отдельные воркеры. При крупной задаче: минимум 2–3 воркера, а не один.

## Роли и доступ

- **Оркестратор — DeepSeek V4.1 Flash**: та же модель, что и у воркеров; сначала OpenCode Go (`opencode-go/deepseek-v4.1-flash`), при недоступности — DeepSeek API (`deepseek/deepseek-flash`). Распределяет исследования и изменения через воркеров, интегрирует результат, ведёт документацию и проверки. Только он коммитит и пушит (по умолчанию в `main`, сообщения короткие на английском). **Обязательно:** советоваться с моделями OpenAI — Luna, Terra, Sol (medium), Astra (light) — для независимой проверки решений и аудита; они не коммитят и не деплоят. **Обязательно:** разбивать любую задачу на независимые подзадачи и отдавать их агентам-воркерам, а не делать всё самому в одном контексте (см. ПРИОРИТЕТ #1 выше).
- **Воркеры — DeepSeek V4.1 Flash**: сначала OpenCode Go (`opencode-go/deepseek-v4.1-flash`), при недоступности — DeepSeek API (`deepseek/deepseek-flash`). Другие модели и провайдеры — только с разрешения владельца (кроме консультаций оркестратора с перечисленными моделями OpenAI).
- **Роли агентов и скиллы (прямая рекомендация — назначать роль и скиллы под задачу):**
  - **Оркестратор/ревью** — DeepSeek V4.1 Flash: `graphify`, `domain-modeling`, `mars`, `ponytail`; при спорных решениях — консультация OpenAI Luna/Terra/Sol (medium)/Astra (light).
  - **Воркер кода (Lua/Python/JS)** — DeepSeek V4.1 Flash: `beamng-mods`, `ponytail`, `mars`, `graphify`, `context7` (перед работой с API BeamNG/Flask/Vue).
  - **Воркер дизайна и HUD** — DeepSeek V4.1 Flash: `design-taste-frontend`, `impeccable`, `fixing-accessibility`, `emil-design-eng`, `design-motion-principles`.
  - **Воркер аудита/исследований** — DeepSeek V4.1 Flash: `deep-research`, `mars`, `graphify`, `domain-modeling`; для независимой проверки можно привлекать OpenAI-модели.
  - **Воркер документации и тестов** — DeepSeek V4.1 Flash: `ponytail`, `domain-modeling`, `avoid-ai-writing`.
- Каждому воркеру выделяй непересекающийся набор файлов и критерий готовности. Воркер возвращает список правок, команды и результаты локальных проверок. Доступ к серверам и деплой ему не поручай.
- Для крупного UI-аудита или редизайна: три воркера с разными дизайн-скиллами, сначала независимый аудит, затем обсуждение. Покажи владельцу общий план до правок.
- Отвечай по-русски. Неясные решения по поведению, интерфейсу и границам задачи уточняй через `question`.
- SSH, работа с тестовым или живым сервером и деплой требуют прямой просьбы владельца. Игровой smoke — только на одноразовом сервере (`docs/game-smoke.md`).
- В публичный репозиторий и отчёты не должны попадать секреты, реальные адреса, логины и пути бэкапов. Не коммить `.dashboard_secret`, `dashboard/data/`, runtime-файлы, логи, бэкапы и собранные ZIP модов или музыки.

## Экономия контекста

- **Поиск вместо чтения.** Сначала ищи нужное через `grep`/`glob`, затем читай только нужный диапазон строк (`offset`/`limit`).
- **Большие файлы и логи.** Не читай их целиком — выбирай только релевантные фрагменты.
- **Вывод команд.** Обрезай через `head`/`tail`/фильтр по нужным строкам (или эквивалент в PowerShell), не выводи полный вывод.
- **Без повторов.** Не перечитывай уже прочитанное в этой сессии и не дублируй большие фрагменты в ответах.

## Где менять

Перед правками прочитай ближайший `AGENTS.md` в `dashboard/`, `scripts/`, `plugins/{server,client}/KunetskaEvents/`, `deploy/` или `docs/`. Для локальных промоматериалов см. `marketing/AGENTS.md` (каталог исключён из Git).

- **Панель.** `dashboard/app.py` регистрирует модули через `register(app, deps)`; реализация `p0_backend.py` разделена между `p0_*.py`.
- **Установка.** Новый Python-модуль панели добавь в список копирования `deploy/install.sh`. Сборка Docker копирует каталог `dashboard/`, поэтому пропуск в установщике можно не заметить.
- **Локальный запуск.** До импорта `dashboard.app` или запуска `python dashboard/app.py` задай тестовый `BEAMMP_DIR` и `DASHBOARD_HOST=127.0.0.1`, либо `KUNETSKA_TEST_ROOT=<temp>` для полного изолированного запуска (без фоновых потоков и записи в рабочие каталоги). По умолчанию используются `~/beammp` и `0.0.0.0:8080`.
- **Тесты панели.** В тестах импортируй `dashboard.app` только через `from scripts.tests.dashboard_fixture import app as dashboard` — прямой импорт пишет в реальные каталоги пользователя и ломает соседние тесты.
- **Сборка клиентского ZIP.** Один сборщик `scripts/build_client_zip.py` используется установщиком, Docker и smoke; не дублируй упаковку в скриптах.
- **Панель ↔ сервер.** В `Resources/Server/KunetskaEvents/runtime/` панель пишет `cmd.txt`, а `plugins/server/KunetskaEvents/main.lua` — `state.json` и `events.ndjson`.
- **Модули.** Меняй реестр `modules.json`. Lua читает сгенерированный `modules.runtime` рядом с `main.lua`, вне `runtime/`.
- **Сервер ↔ клиент.** События BeamMP связывают `main.lua` с `lua/ge/extensions/kunetskaEvents.lua` в клиентском моде. Для нового вызова из HUD через `engineLua` добавь также заглушку в `scripts/KunetskaEvents/modScript.lua` клиента.
- **LuaJIT.** В этих трёх Lua-файлах допускается до 200 имён `local` верхнего уровня и строго меньше 60 upvalue на функцию (предупреждение с 50). Новое состояние храни в полях существующих таблиц.
- **Интерфейс.** Панель работает без сборщика: сохраняй порядок скриптов в `dashboard/templates/index.html`, цвета тем задавай в `tokens.css`, строки добавляй во все 7 словарей `dashboard/static/i18n/`. У Vue HUD своя локализация RU/EN и единый `styles/app.scss`.
- **Поведение.** Вместе с тестами обновляй пару `docs/en/` (канон) и `docs/` (RU). При изменении команды, формата события или файла обмена сверяй обе стороны и обновляй русский контракт в `docs/contracts/`.
- **Границы проекта.** Сохраняй MIT и работу ядра без сторонних BeamMP-модов, музыки, уведомлений и мониторинга. Клиентские события пригодны для правил и разбора инцидентов; античит не добавляй. Отложенные функции сверяй с `docs/roadmap.md`, удалённые — с `scripts/tests/test_removed_features.py`.
- **Граф знаний.** В каталоге может лежать готовый `graphify-out/graph.json` (вне Git): вопросы по архитектуре и связям файлов проверяй через skill `graphify` / `graphify query` прежде чем искать вручную.

## Проверки из корня

CI использует Python 3.12 и Node 20. Без `lupa` часть Lua-тестов пропускается. Локальная проверка перед коммитом:

```bash
python -m pip install -r dashboard/requirements.txt lupa luaparser
python scripts/check_lua_limits.py
python -m unittest discover -s scripts/tests -v
git diff --check
```

- Один тест (синтаксис JS всего HUD): `python -m unittest scripts.tests.test_hud_modularity.HudModularityTests.test_all_js_sources_pass_node_check -v`. `scripts/hud_assets.py` и `scripts/dashboard_assets.py` — вспомогательные модули без CLI.
- Панель: `python -m unittest scripts.tests.test_dashboard_assets scripts.tests.test_i18n_locales scripts.tests.test_i18n_gaps -v`. Для каждого изменённого JS запускай `node --check` отдельно.
- Документация и этот файл: `python -m unittest scripts.tests.test_docs_links scripts.tests.test_docs_sync scripts.tests.test_removed_features -v`. Последний тест проверяет и текст корневого `AGENTS.md`.
- Полные проверки JSON, встроенного JS шаблона, установщика и Docker — в `.github/workflows/checks.yml`. Для UI-аудита нужен запущенный стенд, Playwright и `DASH_PASS` (`docs/ui-audit.md`).
- Зимние паки: при заданном `BEAMNG_GAME_DIR` запускай `python scripts/build_winter_packs.py --out-dir plugins/client/winter`. Путь к игре можно передать через `--game-dir`.
