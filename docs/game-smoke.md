**Русский** | [English](en/game-smoke.md)

# Игровой smoke-прогон

`scripts/game_smoke.py` запускает заезды в настоящем BeamNG.drive и проверяет всю цепочку: подключение к тестовому BeamMP-серверу, `race_start`, отсчёт/GO, чекпоинты `ke_cp`, финиш (`ke_arrived` или `ke_lap` у кольца) и события `race_finish` / `race_end`. Формат выбирается флагом `--format` (`--scenario`), число заездов подряд — флагом `--repeat`.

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

Повторный `sprint` без перезаписи кода сервера и клиентского мода:

```powershell
python scripts/game_smoke.py --ssh <user>@<host>
```

Другие форматы и повторы:

```powershell
python scripts/game_smoke.py --ssh <user>@<host> --format ring --ring-laps 3 --repeat 2
python scripts/game_smoke.py --ssh <user>@<host> --format rally --repeat 3
python scripts/game_smoke.py --ssh <user>@<host> --format drag --repeat 2
python scripts/game_smoke.py --ssh <user>@<host> --format derby
python scripts/game_smoke.py --ssh <user>@<host> --format heat_final
```

Ночной набор по всем форматам (останавливается на первом упавшем запуске, код возврата `1`):

```powershell
foreach ($fmt in "sprint", "ring", "rally", "drag", "derby", "heat_final") {
    python scripts/game_smoke.py --ssh <user>@<host> --format $fmt --repeat 2
    if ($LASTEXITCODE -ne 0) { throw "game smoke failed: $fmt" }
}
```

Полезные флаги:

- `--format` (`--scenario`) — `sprint` (по умолчанию), `rally`, `ring`, `drag`, `derby`, `heat_final`.
- `--repeat N` — число отдельных заездов за один запуск игры (по умолчанию `1`); каждый повтор шлёт новый `START_RACE` и получает новый `race_id`. При ошибке любого повтора скрипт печатает диагностику и завершается с кодом `1`, остальные повторы не запускаются.
- `--ring-laps N` — число кругов для `ring`, `2..5` (по умолчанию `3`); пишется в фикстуру `ring_laps` и проверяется по `ring_laps_done` на сервере.
- `--remote-dir` (по умолчанию `~/ke_smoke_server`), `--port` (`30815`), `--map` (`/levels/west_coast_usa/info.json`), `--game-host` (по умолчанию хост из `--ssh`), `--user-path`, `--game-exe`, `--launcher-exe`, `--timeout`, `--connect-timeout`, `--cp-delay`, `--no-desktop-cleanup`.

Каждый успешный заезд печатает `GAME SMOKE PASS`, при `--repeat` — строку `run: i/N`, затем `race_id`, формат, трассу, число пройденных CP, место, время, штраф, очки, причину окончания; для `ring` добавляется `laps: done/total`, для `heat_final` — `stage`. При ошибке — `SMOKE FAILED (format=..., repeat=i/N)`, состояние сервера и хвост `Server.log`, код возврата `1`.

## Vote-smoke (выбор машины голосованием)

`scripts/game_smoke_vote.py` — отдельный одноклиентский прогон для `car_pick_mode=vote`. Он импортирует транспорт и хелперы `scripts/game_smoke.py`, но пишет свою фикстуру: `settings.txt` с `car_pick_mode=vote` (правила `sprint` те же) и `active_pool.txt` из трёх ванильных моделей (`covet|race`, `etk800|844_250_A`, `pickup|d15_4wd_A`) с 12 полями из `dashboard/vanilla_stats.json`.

Запуск (после первичной настройки каталога через `game_smoke.py --setup-server` или с `--setup-server`):

```powershell
python scripts/game_smoke_vote.py --ssh <user>@<host> --remote-dir ~/ke_smoke_server --port 30815
```

Флаги те же, что у основного smoke (кроме `--format`/`--repeat`/`--ring-laps`): `--ssh`, `--remote-dir`, `--port`, `--map`, `--game-host`, `--setup-server`, `--auth-key-env`, `--user-path`, `--game-exe`, `--launcher-exe`, `--timeout`, `--connect-timeout`, `--cp-delay`, `--no-desktop-cleanup`.

Что проверяется:

- сервер стартует `sprint` с `car_pick_mode=vote` и присылает `ke_car_vote`; клиентский Lua открывает оверлей (`M._carVote.show == true`, не меньше 3 карточек);
- фаза сервера `ready`, `state.json` подтверждает `car_pick_mode=vote` и состав участников;
- голос отдаётся через глобальный мост `ke_vote_car(model)` за модель, отличную от `covet` (при наличии — `etk800`); при одном участнике сервер сразу закрывает раунд;
- победитель совпадает с выбранной карточкой: `state.car_model` и `state.car_config` равны модели и зафиксированному конфигу карточки, `race_start.car` — имени выбранной машины; оверлей закрыт после `ke_prepare`;
- дальше обычная цепочка `sprint`: `racing`, `cp_total > 0`, телепорты по CP, финиш, `race_start`/`race_finish`/`race_end` с `reason=all_finished` и без DQ.

Успех печатает `GAME VOTE SMOKE PASS` и сводку (race_id, число карточек, выбранная модель и конфиг, CP, место, время, end); ошибка — `VOTE SMOKE FAILED`, состояние сервера, состояние голосования клиента и хвост `Server.log`, код 1.

Ограничения: один клиент — проверяются оверлей, один голос, досрочный финиш и победитель; ничья, перегон 15 секунд, смена голоса и дисконнект несколькими игроками проверяются серверным harness (`scripts/tests/test_car_vote_server.py`, `scripts/tests/lua/car_vote_server_harness.lua`). Визуальный HUD-рендер оверлея этим прогоном не проверяется.

## Соло-миссии

Отдельного автоматического скрипта для миссий нет; сценарий выполняется вручную на одноразовом тестовом сервере. Сначала проверьте выключенный модуль: при `modules.runtime missions=0` (или выключенном модуле `missions` во вкладке «Модули и плагины») после рестарта сервера и переподключения клиента экран «Работа» показывает «Соло-миссии отключены», кнопки «Такси» и «Доставка» не запускают миссии и не отправляют `ke_mission_*`, а сервер игнорирует события миссий. Затем включите модуль `missions` (`modules.runtime missions=1`), перезапустите сервер и переподключите клиент — миссии снова работают.

1. На экране «Работа» запустите «Такси» на легковой машине и «Доставку» на пикапе/фургоне: приходят три оффера с разными именами, у активной карточки видны расстояние, заработок, звёзды и «Отменить заказ». Проверьте отмену до принятия: `abandoned` без записи в `mission_results` и без провала в профиле.
2. Примите оффер, доедьте до точки подбора и остановитесь в радиусе 10 м. Двери/багажник открываются автоматически примерно на 1.8 с; в такси появляется манекен-пассажир (BeamNG 0.40+), при недоступном API — фоллбек без анимации/манекена. Проверьте GPS и маркер-кольцо (fallback — debug-луч).
3. После закрытия дверей выберите точку доставки: в цели показывается POI-название (до 150 м) или «Точка на карте». Доедьте и остановитесь; после выгрузки проверьте `end|score|stars|…|completed`, обёртку `{"ts","type":"mission_complete","data":{…}}` в `runtime/events.ndjson`, строку в `mission_results` (`kunetska.db`) и учёт очков в `/api/p0/leaderboard` (общий зачёт и активный сезон).
4. Проверьте провал и таймаут: урон такси >50% или доставки >80% даёт `score=0` и причину `passenger_left`/`cargo_destroyed`; отмена активной миссии — `abandoned`, ожидание 1200 с — `timeout`. Убедитесь, что `runtime/mission_stats.json` сохраняет статистику водителя после рестарта, а тариф активной миссии приоритетнее сохранённого.

## Сценарии и проверки

Фикстура `settings.txt` собирается под выбранный формат: `race_format`, `checkpoints_enabled` (`1` для `sprint`/`rally`/`ring`/`heat_final`, `0` для `drag`/`derby`) и `ring_laps`; `active_pool.txt` и `modules.runtime` общие (одна машина `Ibishu Covet`, конфиг `race`). Флаг `repair_mode=allow`, `cut_mode=off`, `cut_limit=0` остаётся для всех форматов, потому что прогон телепортирует машину между точками.

- **`sprint`** — старт `START_RACE|1|15|1`, ожидание фазы `racing` и `cp_total > 0`, телепорт через каждый CP (за 8 м до плоскости и на 3 м после, затем ожидание роста серверного `cp_progress`), финиш телепортом за плоскость финиша. Проверяются `race_start` формата `sprint`, `race_finish` (`disq=false`, `dnf=false`, `place>=1`, `cp_progress==cp_total`), `race_end` с `reason=all_finished` и отсутствие `dq`-инцидента.
- **`rally`** — та же цепочка CP/финиш; сервер сам выбирает покрытие и этап (возможно, с ретраями пикера/библиотеки), `race_start` пишется на `GO`. Проверяется формат `rally` в `race_start`.
- **`ring`** — `ring_laps` кругов; на каждом круге проходятся все CP (`1..cp_total`), затем ожидается кулдаун кольца на клиенте (`_ringCooldown`), телепорт на плоскость старта/финиша и для промежуточных кругов — рост серверного `ring_laps_done` и сброс `cp_progress`. На последнем круге перед финишем выдерживается минимальное время заезда. Проверяются `race_start` формата `ring`, события `race_finish`/`race_end`, `cp_progress==cp_total`, последовательность CP по кругам и совпадение `ring_laps_done` с `--ring-laps`.
- **`drag`** — без CP (`cp_total` должен быть `0`); клиент выбирает прямую 1/4 или 1/8 мили, прогон ждёт готовность маршрута, выдерживает минимальное время заезда (сервер отклоняет слишком ранний финиш) и телепортирует за плоскость финиша. Проверяются `race_start` формата `drag`, `race_finish` с `cp_progress==cp_total==0`, `race_end` `all_finished`, отсутствие DQ.
- **`derby`** — формат заезда `derby` (`mode=derby`), без CP; финиш по плоскости после минимального времени заезда, проверяются `race_start` формата `derby`, `race_finish`/`race_end` и отсутствие DQ. Очки/время считает сервер; контакты, урон и щиты не проверяются.
- **`heat_final`** — при одном клиенте сервер переводит событие в стадию `single` (меньше трёх участников — один заезд без финала): проверяются `race_start` формата `heat_final` со `stage=single`, CP/финиш и пара `race_finish`/`race_end`. Полный сценарий «отбор → пауза 10 с → финал» требует минимум трёх участников и этим одноклиентским smoke не покрывается.

## Как это устроено

- **Desktop.** Скрипт проверяет `agent-desktop status`, закрывает оставшиеся окна BeamNG через `agent-desktop list-windows`/`close-app`, запускает `BeamMP-Launcher.exe --no-launch --no-update --user-path <path>` через `agent-desktop launch` и ждёт порт лаунчера `4444`. Если лаунчер уже запущен, он переиспользуется.
- **Игра.** `BeamNG.drive.x64.exe` запускается напрямую с `-userpath <path> -gfx d3d12 -gfxfallback -luastdin -flushLogErrors -nosfx -batch -noninteractive`. Команды Lua идут в stdin процесса, ответ — в `ke_smoke_ack.txt` в `current` пользователя BeamNG. Фокус окна, клики, буфер обмена и консоль `~` не нужны. Одна сессия игры переиспользуется для всех повторов `--repeat`.
- **Подключение.** Скрипт ждёт в `beamng.log` строки `MPCoreNetwork.loginReceived`/`Login successful`, вызывает из Lua `extensions.MPCoreNetwork.connectToServer(host, port, "Kunetska Smoke Test", true)`, затем ждёт в логе тестового сервера `is now synced!` и загрузку карты в клиенте (`getMissionFilename()`).
- **Сервер.** По SSH: скрипт пишет фикстуру в тестовый каталог (`settings.txt`, `active_pool.txt`, `modules.runtime`), запускает `BeamMP-Server`, кладёт команды в `runtime/cmd.txt`, читает `runtime/state.json`, `runtime/players.json` и `runtime/events.ndjson`. В `--setup-server` также загружает `main.lua`, `modules.json`, собирает `Resources/Client/KunetskaEvents.zip` из `plugins/client/KunetskaEvents` и перезапускает сервер.
- **Определение забега.** После `START_RACE|1|15|1` скрипт ждёт фазу `racing` (у `drag`/`derby` без требования `cp_total > 0`) и берёт `race_id` из активного `state.json`, поэтому отменённый из-за ретрая маршрута отсчёт с отдельной парой `race_start`/`race_end` не ломает проверку. Перед финишем выдерживается не меньше `5.2` с от `racing`, чтобы сервер не отклонил финиш как слишком ранний (`MIN_FINISH_SECONDS=5`, для 1/8 мили — `3`).
- **Телепорты.** CP — `spawn.safeTeleport` на 8 м до плоскости чекпоинта и на 3 м после с `_resetAfterTeleport(3)`. Финиш — `spawn.safeTeleport` на 2 м за плоскость финиша (по `finishNormal`) с тем же сбросом; если маршрута/нормали нет, используется `_preparedFinish`. У `ring` промежуточные круги идут через тот же телепорт финиша после всех CP круга.
- **Завершение.** Игра закрывается процессом скрипта; если лаунчер был запущен скриптом, он тоже закрывается. Уже работавший до запуска лаунчер остаётся.

## Почему не MCP BeamNG

Встроенный MCP-сервер BeamNG (`enableMcp`, порт `29292`) в проверенной сборке 0.41.0.0 поднимает порт и отвечает на `GET /`, но запросы `GET/POST /mcp` зависают (HTTP-обработчик не забирается расширением `mcp_server`). Поэтому транспорт — `-luastdin`; когда MCP починят, его можно добавить отдельным транспортом, не меняя проверки и фикстуру. `Ctrl+L` в игре не использовать: перезагрузка Lua рвёт BeamMP-сессию и выкидывает с сервера.

## Проверки с несколькими участниками

Локально из корня репозитория запустите проверки с имитацией событий BeamMP:

```bash
python -m unittest scripts.tests.test_client_pick scripts.tests.test_car_vote_server scripts.tests.test_ghost_client scripts.tests.test_ghost_server scripts.tests.test_heat_final -v
```

Для проверки интерфейса и физики используйте одноразовый сервер. Эти сценарии выполняются отдельно от одноклиентского скрипта:

1. Два игрока, `hud=0`, проверка готовности включена. Начните с пустой раскладкой на одном клиенте и установленным HUD на другом. Проверьте, что в лобби нет таблицы и `/ke` не открывает настройки. В первом заезде подтвердите готовность на обоих клиентах. Проверьте `car_pick_mode=player`, затем после переподключения — `vote`. После отмены или старта окна закрываются. В режиме рулетки машина должна появиться без ожидания анимации. Повторите с `hud=1` и проверьте таблицу.
2. На старте и после восстановления машины проверьте с обеих сторон, что машины проезжают друг сквозь друга в течение 12 секунд. После окончания окна столкновения должны восстановиться. Остановите заезд во время гостинга и проверьте, что эффект снят.
3. С тремя игроками пройдите `heat_final`. После отбора и паузы в финале участвуют двое лучших. Проверьте отдельные результаты обоих этапов в истории.

## Ограничения

Скрипт проверяет протокол и клиентскую логику форматов/чекпоинтов/финиша, а не физику вождения. Телепорты между CP создают `route jump`, поэтому в тестовом `settings.txt` всегда `cut_mode=off`, `repair_mode=allow`, `cut_limit=0`; на живом сервере эти правила остаются боевыми.

- один клиент, одна машина (`Ibishu Covet`, конфиг `race`), один игрок, стоковая карта `west_coast_usa`;
- сферы выключены, `tracks_mode=generate`;
- `heat_final` проверяет только стадию `single`; отбор + пауза + финал (нужно ≥3 участников) и две пары `race_start`/`race_end` этим прогоном не проверяются;
- `derby` проверяет только запуск и финиш без CP; тараны, начисление очков за урон/время/ремонт и щиты не автоматизированы;
- `ring` использует телепорты по CP и плоскости финиша, а не реальные круги; проверяется число кругов и CP, но не время круга и не HUD;
- не проверяются дуэли, ready-check, штрафы за срез, DNF по поломке, голосование за заезд/карту и предложение заезда; выбор машины голосованием — отдельный `scripts/game_smoke_vote.py`;
- используется существующий профиль BeamNG (`userFolder`); для полной изоляции можно передать отдельный `--user-path` с установленным BeamMP-модом;
- при смене формата между запусками на одном тестовом сервере сохраняется последний `finish_point.txt`; сервер при необходимости сам перестраивает/перевыбирает финиш и старт (с ретраями);
- во время прогона игра занимает экран/GPU этой машины; запускать ночью или когда компьютер свободен;
- `agent-desktop` должен работать в интерактивной сессии пользователя (не из SSH-сессии/сервиса Session 0), иначе `status` вернёт отказ доступа к UI Automation.
