# scripts/ — проверки, тесты, smoke и утилиты

Локальные правила для скриптов и тестов. Общие правила — в корневом `AGENTS.md`.

- Тесты — `scripts/tests/test_*.py` (unittest, запуск из корня: `python -m unittest discover -s scripts/tests -p "test_*.py"`). Lua-харнессы — `scripts/tests/lua/*.lua`, загружают настоящие `main.lua`/`kunetskaEvents.lua` через `lupa` (Lua 5.3/5.4); без `lupa` такие тесты скипаются.
- Для Lua-тестов и чекера нужны `lupa` и `luaparser`: `python -m pip install lupa luaparser`. Для `verify_ui.py` — `scripts/requirements-ui-audit.txt` + `python -m playwright install chromium`.
- `check_lua_limits.py` — обязательный гейт: верхнеуровневые `local` ≤200, upvalue <60 (предупреждение с 50), компиляция LuaJIT, где доступна. Новые `local` в трёх целевых файлах не добавлять.
- `verify_ui.py` — визуальный/интерактивный аудит панели в Playwright: `--url`, `--user`, `--password` (или `DASH_PASS`), `--out`; `--strict`, `--strict-a11y`, `--headed`. Запускать только против локального стенда/демо-стенда, не против живого сервера.
- `game_smoke.py` / `game_smoke_vote.py` — игровой smoke на Windows с BeamNG + BeamMP и **одноразовым тестовым** сервером по SSH (`--ssh`, `--setup-server`, `KUNETSKA_SMOKE_AUTH_KEY` из env). Живой сервер не использовать; ключ не печатать и не коммитить; после прогона восстанавливать layout-файлы BeamNG, если их правили.
- `dashboard_assets.py` / `hud_assets.py` — хелперы для тестов (читают реальные внешние CSS/JS и задают бюджеты HUD); не дублировать бюджеты в тестах.
- `build_winter_packs.py` — сборка зимних паков; результат `KunetskaWinter*.zip` в git не хранить. `merge_modules_manifest.py` — слияние флагов модулей при установке.
- `generate_vanilla_*.py` — генерация справочников из установленного BeamNG (нужен `--game-dir`), результаты (`dashboard/vanilla_*.json`) коммитятся осознанно.
- `graphify_route_edges.py` — связи JS→Flask; `graphify-out/` в git не коммитится.
- Тесты документации и i18n: `test_docs_links.py`, `test_docs_sync.py`, `test_i18n_locales.py`, `test_i18n_gaps.py`, `test_removed_features.py`. Маркеры и запрещённые строки в них не ослаблять без причины.
- CI-набор — `.github/workflows/checks.yml`; локально перед коммитом повторять его плюс `git diff --check` и `node --check` для изменённых JS.
- Новые тесты класть рядом с профильными, имена — `test_<тема>.py`; тестовые фикстуры и временные файлы — во временные каталоги, не в репозиторий.
