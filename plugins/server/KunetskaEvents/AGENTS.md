# plugins/server/KunetskaEvents/ — серверный мод

Локальные правила для серверного Lua. Общие правила — в корневом `AGENTS.md`.

- Вся логика сервера — в `main.lua`. **LuaJIT-лимиты:** ≤200 верхнеуровневых `local`, <60 upvalue на функцию; новое состояние — полями `KE`, `state` и других таблиц, не новыми `local` в корне файла. Проверка: `python scripts/check_lua_limits.py`.
- Реестр модулей — `modules.json` (источник истины для панели, `bundle_version`), runtime-проекция — `modules.runtime` (рядом с `main.lua`, не коммитится, генерируется панелью/установщиком). Модель B: один ресурс + флаги; `core`, `race`, `admin` всегда включены, `powerups`/`time`/`hud` применяются после рестарта/переподключения, `history` — сразу. Контракт — `docs/contracts/modules-runtime.md`.
- **Не коммитить runtime-файлы:** `modules.runtime`, `runtime/`, `time_state.json`, `moderation.json`, `settings.txt`, `pool_config.json`, `active_pool.txt`, `finish_point.txt`, `leaderboard.txt`, `admins.txt` (рабочие данные сервера; исключения см. в `.gitignore`). В публичных доках/отчётах — без реальных путей и содержимого.
- Форматы и протоколы: `sprint`/`rally`/`ring`/`drag`/`derby`/`heat_final`, `ke_prepare` (26 полей), `ke_car_pick`/`ke_car_vote`, `ke_ready_check`, `ke_track_vote`, `ke_standings`, `ke_pos_update` и др. При изменении wire-формата, команды или runtime-файла — обновить соответствующий контракт в `docs/contracts/` (архитектура и контракты по-русски) и тесты в `scripts/tests/lua/*_harness.lua`.
- Сервер — источник истины по правилам заезда, времени, модулям и результатам; клиентские события — для правил, нарушений и разбора, **без античита** (не добавлять детект читов/кик за «подозрительное» поведение).
- Никаких чужих BeamMP-модов в ядре; Telegram/Discord/Prometheus/Docker/музыка — опциональные интеграции, ядро работает без них.
- Новые команды и форматы — с обратной совместимостью в рамках текущей версии, без возврата удалённой legacy-совместимости.
- Проверки: `python scripts/check_lua_limits.py`, Lua-harness-тесты через `python -m unittest scripts.tests.test_server_guard_lua scripts.tests.test_car_pick_client scripts.tests.test_car_vote_client -v` и полный `python -m unittest discover -s scripts/tests -p "test_*.py"`. Живой сервер не трогать; игровые проверки — только на одноразовом тестовом сервере (`docs/game-smoke.md`).
