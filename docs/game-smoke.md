# Игровой smoke-прогон

`scripts/game_smoke.py` запускает один короткий `sprint` в настоящем BeamNG.drive и проверяет всю цепочку: подключение к тестовому BeamMP-серверу, `race_start`, отсчёт/GO, `ke_cp` по каждому чекпоинту, финиш `ke_arrived` и события `race_finish` / `race_end` с `cp_progress == cp_total`.

Живой сервер не используется: нужен отдельный одноразовый каталог BeamMP-сервера и свободный порт (по умолчанию `30815`). Прогон полностью автоматический — игру и лаунчер скрипт запускает и закрывает сам, подходит для ночных запусков.

## Что нужно

- Windows-машина с установленными BeamNG.drive и BeamMP Launcher.
- Node.js/npm один раз: `npm install -g agent-desktop` (управление окнами и запуск лаунчера через [agent-desktop](https://github.com/vercel-labs/agent-desktop)).
- BeamNG.drive.ini с `userFolder`/`installPath` (обычно `%LOCALAPPDATA%\BeamNG\BeamNG.drive.ini`) или флаги `--user-path`, `--game-exe`, `--launcher-exe`.
- SSH-доступ к POSIX-хосту (Proxmox/CT), где лежит тестовый сервер: `bash`, `base64`, `setsid`, `nohup`, `kill`; `BeamMP-Server` в каталоге тестового сервера.
- Для первой настройки нового каталога — отдельный BeamMP AuthKey из keymaster в переменной окружения. Ключ не хранится в репозитории и не печатается.

## Запуск

Первичная настройка тестового каталога (загружает текущие `main.lua`, `modules.json` и собранный клиентский zip, пишет `ServerConfig.toml` и перезапускает тестовый сервер):

```powershell
$env:KUNETSKA_SMOKE_AUTH_KEY = "<ключ отдельного тестового сервера>"
python scripts/game_smoke.py --ssh <user>@<host> --setup-server
```

Повторный прогон без перезаписи кода сервера и клиентского мода:

```powershell
python scripts/game_smoke.py --ssh <user>@<host>
```

Полезные флаги: `--remote-dir` (по умолчанию `~/ke_smoke_server`), `--port` (`30815`), `--map` (`/levels/west_coast_usa/info.json`), `--game-host` (по умолчанию хост из `--ssh`), `--user-path`, `--game-exe`, `--launcher-exe`, `--timeout`, `--connect-timeout`, `--cp-delay`, `--no-desktop-cleanup`.

Успешный прогон печатает `GAME SMOKE PASS` и строку с `race_id`, форматом, трассой, числом пройденных CP, местом, временем, штрафом, очками и причиной окончания. При ошибке — `SMOKE FAILED`, состояние сервера и хвост `Server.log`, код возврата `1`.

## Как это устроено

- **Desktop.** Скрипт проверяет `agent-desktop status`, закрывает оставшиеся окна BeamNG через `agent-desktop list-windows`/`close-app`, запускает `BeamMP-Launcher.exe --no-launch --no-update --user-path <path>` через `agent-desktop launch` и ждёт порт лаунчера `4444`. Если лаунчер уже запущен, он переиспользуется.
- **Игра.** `BeamNG.drive.x64.exe` запускается напрямую с `-userpath <path> -gfx d3d12 -gfxfallback -luastdin -flushLogErrors -nosfx -batch -noninteractive`. Команды Lua идут в stdin процесса, ответ — в `ke_smoke_ack.txt` в `current` пользователя BeamNG. Фокус окна, клики, буфер обмена и консоль `~` не нужны.
- **Подключение.** Скрипт ждёт в `beamng.log` строки `MPCoreNetwork.loginReceived`/`Login successful`, вызывает из Lua `extensions.MPCoreNetwork.connectToServer(host, port, "Kunetska Smoke Test", true)`, затем ждёт в логе тестового сервера `is now synced!` и загрузку карты в клиенте (`getMissionFilename()`).
- **Сервер.** По SSH: скрипт пишет фикстуру в тестовый каталог (`settings.txt`, `active_pool.txt`, `modules.runtime`), запускает `BeamMP-Server`, кладёт команды в `runtime/cmd.txt`, читает `runtime/state.json`, `runtime/players.json` и `runtime/events.ndjson`. В `--setup-server` также загружает `main.lua`, `modules.json`, собирает `Resources/Client/KunetskaEvents.zip` из `plugins/client/KunetskaEvents` и перезапускает сервер.
- **Гонка.** `START_RACE|1|15|1`; ожидание `race_start` и фазы `racing`; перед каждым CP машина переносится на 8 м до его плоскости через `spawn.safeTeleport` с ориентацией `quatFromDir`, затем на 3 м после; клиентский триггер/свейп сам отправляет `ke_cp`, скрипт ждёт роста серверного `cp_progress`. Финиш — перенос на 2 м за плоскость финиша; проверяются `race_finish` (`disq=false`, `dnf=false`, `place>=1`, `cp_progress==cp_total`), `race_end` (`all_finished`) и отсутствие `dq`-инцидента.
- **Завершение.** Игра закрывается процессом скрипта; если лаунчер был запущен скриптом, он тоже закрывается. Уже работавший до запуска лаунчер остаётся.

## Почему не MCP BeamNG

Встроенный MCP-сервер BeamNG (`enableMcp`, порт `29292`) в проверенной сборке 0.41.0.0 поднимает порт и отвечает на `GET /`, но запросы `GET/POST /mcp` зависают (HTTP-обработчик не забирается расширением `mcp_server`). Поэтому транспорт — `-luastdin`; когда MCP починят, его можно добавить отдельным транспортом, не меняя проверки и фикстуру. `Ctrl+L` в игре не использовать: перезагрузка Lua рвёт BeamMP-сессию и выкидывает с сервера.

## Ограничения фикстуры

Скрипт проверяет протокол и клиентскую логику чекпоинтов/финиша, а не физику вождения. Поэтому в тестовом `settings.txt` выставлены `cut_mode=off`, `repair_mode=allow`, `cut_limit=0` — телепорты между CP создают `route jump`, которые не должны дисквалифицировать прогон. На живом сервере эти правила остаются боевыми.

- одна машина (`Ibishu Covet`, конфиг `race`), один игрок, стоковая карта `west_coast_usa`;
- сферы выключены, `tracks_mode=generate`;
- тест не проверяет `rally`/`ring`/`drag`/`derby`/`heat_final`, дуэли, ready-check и штрафы за срез — для них нужны отдельные сценарии;
- используется существующий профиль BeamNG (`userFolder`); для полной изоляции можно передать отдельный `--user-path` с установленным BeamMP-модом;
- во время прогона игра занимает экран/GPU этой машины; запускать ночью или когда компьютер свободен;
- `agent-desktop` должен работать в интерактивной сессии пользователя (не из SSH-сессии/сервиса Session 0), иначе `status` вернёт отказ доступа к UI Automation.
