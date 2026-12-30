# Модули KunetskaEvents

Статус: частично реализовано. Модель B принята и работает: один серверный ресурс `Resources/Server/KunetskaEvents` и один клиентский zip. Реестр `modules.json` и runtime-проекция `modules.runtime` уже в коде, панель умеет включать и выключать модули. Физического разделения на отдельные BeamMP-ресурсы нет.

## Статус реализации

- `powerups` реально отключается: сервер не регистрирует powerup/sabotage события, заезды идут с `powerup_mode=off`. Применяется после рестарта BeamMP.
- `history` отключается сразу, без рестарта: панель перестаёт ингестить NDJSON, History-эндпоинты отвечают 409. Данные, offset и сезоны остаются.
- `time` отключает синхронизацию, сохранение и команды времени; естественное время игры остаётся. Сервер передаёт флаги клиенту через `ke_modules`, клиент сообщает значение `hud` приложению через `KunetskaModules`. При `hud=0` остаются только окна готовности, выбора машины и голосования за неё.
- `missions` отключает «Работу» (соло-миссии такси и доставки и автобусные рейсы): при `missions=0` сервер игнорирует все обработчики `ke_mission_*` и `ke_bus_*`, не тикает активные миссии/рейсы (`KE.bus.tick`), а клиент получает `missions=0` в `ke_modules`, блокирует экран «Работа» и сбрасывает состояние/визуал автобуса (`M._bus`, `hud/bus.js`). Это единственный переключатель; `missions_enabled` в `settings.txt` не используется. Статистика водителей (`runtime/mission_stats.json`), результаты (`mission_results`) и библиотека автобусных маршрутов (`runtime/bus_routes.txt`) при отключении не удаляются.
- `race` и `admin` всегда включены; `admin` не гейтится намеренно. Отсутствующий файл или некорректное значение флага означает включённый модуль.
- Переключение пишет `modules.json` и рядом `modules.runtime`; Lua читает второй файл при старте. Hot-reload нет.
- Модель A и отдельные ресурсы на модуль не реализованы. Ниже описаны границы и порядок, если до этого дойдёт.

Цель прежняя — дать отключаемость функций без разрыва уже работающих заездов, панели и старых клиентских архивов. Это не план немедленного переноса файлов: сначала фиксируются контракты, затем выносится по одному безопасному шву.

## Что связано сейчас

![Два контракта: сеть BeamMP и один каталог runtime — клиент BeamNG, сервер BeamMP, файлы runtime, панель Flask и SQLite](../diagrams/01_runtime-files.ru.png)

*Источники: `plugins/server/KunetskaEvents/main.lua`, `plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua`, `dashboard/events_api.py`, `dashboard/p0_core.py`, `docs/contracts/p0.md`.*

### Сервер

`plugins/server/KunetskaEvents/main.lua` — единая программа, а не набор независимых плагинов.

- Общий `local state` смешивает фазу/участников/результаты и `taken_powerups`, синхронизацию времени, powerup-настройки, collision/repair и настройки гонки. Например, `launchRaceWithStart` создаёт состояние гонки, выбирает checkpoints и powerups, строит payload; `ke_onPosUpdate`/`ke_onArrived`/`ke_onDnf` меняют результат и состояние, нужное HUD и истории.
- `ke_onInit` загружает все настройки/состояния, регистрирует все callbacks и один `ke_tick` 500 мс. Нельзя просто убрать функции: команды и tick ещё ссылаются на них.
- Межфункциональные швы: `writeStateJson` сериализует настройки гонки, время и powerups; `loadSettings` читает один `settings.txt`, включая repair/checkpoints/powerup/balance; `processCommandLine` обслуживает `runtime/cmd.txt` (append-протокол `cmd.txt.append`; при недоступном runtime — приватный `$XDG_RUNTIME_DIR/kunetska_events_runtime`); `ke_onChatMessage` содержит команды гонки, дуэлей, лидерборда и администрирования.
- Общие данные/файлы: `Resources/Server/KunetskaEvents/settings.txt`, `mission_config.txt`, `active_pool.txt`, `finish_point.txt`, `leaderboard.txt`; `runtime/state.json`, `runtime/cmd.txt`, `runtime/events.ndjson`, `runtime/players.json`, `runtime/mission_stats.json`, `runtime/mission_routes.txt`, `runtime/bus_routes.txt`, `runtime/vehicle_classes.txt` (при недоступном runtime — приватный `$XDG_RUNTIME_DIR/kunetska_events_runtime` или отключение файлового обмена; `/tmp/kunetska_*` не используется). Имена и форматы уже являются интерфейсами с Flask.
- Пересечения событий: `ke_prepare`, `ke_stop`, `ke_countdown`, `ke_standings` обслуживают несколько клиентских экранов; `ke_time_*` и `ke_night_track`/`ke_dynasty_track` связывают time, night и эффекты; `ke_powerup*`, `ke_balance`, `ke_target_debuff` используют race-участников/лидера; дуэльные `ke_duel_request/challenge/respond/cancel/finish` и `ke_duel_players/invite/status/pick_route` зависят от списка игроков и занятости гонкой. Все серверные callbacks зарегистрированы централизованно в `ke_onInit`.

### Клиент и HUD

- `plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua` содержит почти всю клиентскую логику. В `M.onExtensionLoaded` подключаются handlers всех подсистем; `M.onUpdate` и `M.onPreRender` обслуживают race, физику/telemetry, powerups, time retry и заезды общими тиками. Race state (`raceActive`, `raceMode`, участники/маршрут) используется powerups/checkpoints/boost и HUD.
- Конкретные швы: обработчики `onPrepare`/`onStop` сбрасывают и race-, и powerup-, и proposal-состояние; блок `TIME SYNC` публикует `ke_time_set`, `ke_time_request`, `ke_time_report`; блок `RACE FORMAT HUD` публикует формат. `addSafeHandler` и список подписок — единая точка регистрации.
- Клиентские события → сервер: `ke_send_pos`, `ke_arrived`, `ke_dnf`, `ke_powerup`, `ke_powerup_claim`, `ke_player_hit`, `ke_propose_race`, `ke_vote_race`, `ke_time_report`, `ke_telemetry`, `ke_cp`, `ke_cp_realign`, `ke_ready`, `ke_car_pick`/`ke_send_car`, `ke_car_vote`/`ke_vote_car`, `ke_duel_request`, `ke_duel_challenge`, `ke_duel_respond`, `ke_duel_cancel`, `ke_duel_finish`, а также события соло-миссий `ke_mission_start`, `ke_mission_route`, `ke_mission_point`, `ke_mission_accept`, `ke_mission_arrive`, `ke_mission_door`, `ke_mission_damage`, `ke_mission_abandon`, `ke_mission_profile_request`, а также автобусные `ke_bus_hello`, `ke_bus_start`, `ke_bus_route`, `ke_bus_route_failed`, `ke_bus_accept`, `ke_bus_arrive`, `ke_bus_skip`, `ke_bus_damage`, `ke_bus_continue`, `ke_bus_decline`, `ke_bus_cancel`, `ke_bus_end_shift` (см. [contracts/missions.md](../contracts/missions.md)). Серверные `ke_*` handlers не версионированы; payload-строки — контракт.
- Lua → HUD через `guihooks.trigger`: `KunetskaLeaderboard`, `KunetskaRaceIntro`, `KunetskaRaceRoulette`, `KunetskaRaceCountdown`, `KunetskaRaceResult`, `KunetskaMystery`, `KunetskaMusic`, `KunetskaBoost`, `KunetskaRaceProposal`, `KunetskaRaceFormat`, `KunetskaReadyCheck`, `KunetskaFairnessReset`, `KunetskaDuelPlayers`, `KunetskaDuelInvite`, `KunetskaDuelStatus`, `KunetskaCarPick`, `KunetskaCarVote`, `KunetskaRaceTrack`, `KunetskaTrackVote`, `KunetskaMission`, `KunetskaMissionOffers`, `KunetskaMissionProfile`, `KunetskaMissionBus`. Это не один только leaderboard.
- `plugins/client/KunetskaEvents/ui/modules/apps/KunetskaLeaderboard/app.vue` подписан на эти имена в `onMounted`; он объединяет таблицу, формат, result/intros, proposal, boost, ready-check, счётчик ресетов, оверлеи пикера/голосования и подключает HUD-модули `hud/*.js`, включая отдельный `hud/bus.js` для автобусного экрана «Работа». Музыкальные вызовы ожидают `KunetskaMusic` UI API.
- `plugins/client/KunetskaEvents/scripts/KunetskaEvents/modScript.lua` добавляет no-op глобальные мосты, затем `load("kunetskaEvents")` и `registerCoreModule`. `settings/inputmaps/keyboard_kunetska.diff` и `lua/ge/extensions/core/input/actions/kunetska.json` обеспечивают boost binding. Звуки и `art/sound/race/*` входят в тот же клиентский архив.

### Dashboard

- `dashboard/server_control.py`/`dashboard/mods_api.py` (ранее `app.py`): `MODS_DIR`/`DISABLED_MODS_DIR` и `SERVER_MODS_DIR`/`DISABLED_SERVER_MODS_DIR`; `/api/mods/toggle` и `/api/server-plugins/toggle` переносят zip/директорию, затем обычно вызывают restart. Batch endpoints аналогично. Это переключатель ресурсов целиком, без проверки зависимостей/согласованности; изменения файлов не являются live unload.
- `dashboard/p0_manifest.py::_scan_manifest` считает клиентские zip, SHA-256, размер, версию и `active/disabled`; база/ингест (`events_offset`, `events_file_identity`) принадлежат `dashboard/p0_core.py` и `dashboard/p0_history.py` и зависят от стабильного `runtime/events.ndjson`. Backup в `dashboard/p0_backups.py::_backup_create` требует весь `Resources/Server` и текущий `settings.txt`.
- Следствие: модули панели не равны Lua-плагинам. История и администрирование — функции dashboard/Python; сервер лишь публикует JSON/NDJSON/команды.

## Предлагаемые границы

Границы — логические модули внутри одного пакета. `core` всегда включён; перечисленные события — текущие имена, которые при выделении сохраняются.

| Модуль | Ответственность, файлы/события | Зависимости и безопасное отключение |
|---|---|---|
| `core` | bootstrap, конфигурация/валидация, player registry, чат/консоль/file-command dispatch, JSON snapshot, NDJSON writer, version/capability handshake. Сейчас: `main.lua` блоки `ke_onInit`, `ke_onPlayerJoin`, `ke_onPlayerDisconnect`, `ke_onChatMessage`, `processCommandLine`, `writeStateJson`. | Обязателен. Владение общими событиями BeamMP и файловыми контрактами. Не отключать. |
| `race` | гонки/дерби, форматы, старт/финиш, checkpoints/repair/collision/DNF, proposal, standings и finish timeout. Точки: `startRace`, `launchRaceWithStart`, `stopRace`, `ke_onPosUpdate`, `ke_onArrived`, `ke_onDnf`, race-фрагменты `ke_onTick`; клиентские `onPrepare`/`onStop`, маршрут и HUD-таблица. События `ke_prepare/countdown/stop/standings/arrived/dnf`, `ke_send_*`, proposal. | `core`; опционально `time` для команд/эффектов времени, `powerups` не обязателен. При выключении — отклонять race-команды, прислать `ke_stop`/режим `disabled`, не принимать старые race-события. Не отключать посреди заезда. |
| `time` | базовое время, restore, night и dynasty/evening; `ke_onTimeReport`, `requestBaseTime`, `restoreBaseTime`, `tickNightEvent`, `tickEveningEvent`; client time handlers и track events. `settings.txt` пока содержит только часть конфигурации, runtime — `state.base_time/current_time/night_until/evening_until`. | `core`; `race` только если включить соответствующие команды/эффекты в race. Отключить безопасно после завершения активного night/evening: восстановить базовое время и больше не менять его. `time` ядра нельзя путать с визуальными night powerups. |
| `powerups` | pickups, sabotage/debuff/shield/balance/boost; server `ke_onPowerup*`, `pickSabotageCandidates`, `sendBalanceUpdates`; client таблицы `powerups`, `POWERUP_META`, `applyPowerup`, `updatePowerups`, debuffs. `powerup_mode`, `balance_enabled`, `sabotage_target`; события `ke_powerup*`, `ke_balance`. | `core`; для pickups — `race`. Выключение сбрасывает pickups/debuffs/сферы, игнорирует claim/action, оставляет race корректным без powerups. Не выключать посреди эффекта без очистки. |
| `missions` | «Работа»: соло-миссии «Такси» и «Доставка» (`KE.mission`, `ke_onMission*`, `runtime/mission_routes.txt`, общая библиотека маршрутов и рынок заказов, `mission_complete`) и автобусные рейсы (`KE.bus`, `ke_onBus*`, `runtime/bus_routes.txt` с номерами линий/сигнатурами/`uses`, лимит 300 маршрутов на карту, `mission_complete` с `format=bus`), общие `runtime/mission_stats.json`, `runtime/vehicle_classes.txt`, `mission_config.txt` (классы, таймауты, переопределения модов, опциональные `bus_*`), `ke_mission_route`, `ke_bus_route`; HUD-экран «Работа» (`hud/bus.js` для автобуса) и вкладка «Работа» в панели. | `core`; отдельный флаг модуля `missions` (`modules.runtime`, не `settings.txt`). При выключении игнорировать все обработчики миссий/автобуса и не тикать активные миссии/рейсы, не трогать накопленную статистику, результаты и библиотеки маршрутов. `mission_config.txt` перечитывается при старте миссии/рейса; без файла — значения по умолчанию. Применяется после рестарта сервера и переподключения клиента. |
| `hud` (клиент) | визуальные apps/мосты; начальный состав — нынешний `KunetskaLeaderboard/app.vue` целиком и его `Kunetska*` события, включая музыку/boost/proposal. Клиентские UI настройки, `app.json`, `modScript.lua`; action mapping — отдельная опция boost. | Клиентский `core` extension; race/time/powerups-события только отображаются. Безопасно скрыть app, но отключение app удаляет также музыку/proposal UI до более мелкого разбиения. Тогда серверные функции продолжают работать без визуализации. |
| `history` | dashboard ingest SQLite и API `dashboard/p0_core.py`, `dashboard/p0_history.py`, таблицы/offset, отображение истории в `index.html`/`p0.js`; источник — `events.ndjson`. | Не BeamMP-модуль; зависит от формата событий core/race. Можно выключить UI/ingest отдельно, не меняя серверный append-only журнал. Не удалять NDJSON и offset при отключении. |
| `admin` | RBAC, аудит, backup/restore, расписания, mod manifest, plugin toggles в `dashboard/app.py`, `dashboard/server_control.py`, `dashboard/mods_api.py`, `dashboard/p0_core.py` и `dashboard/p0_admin.py`. | Dashboard-only, файловые пути и PAM. Не зависит от `race`; безопасно отключается независимо. Включение/отключение самого server/client пакета остаётся админ-действием, но требует dependency validation и restart. |

На первом этапе не дробить HUD на `hud/music/boost`: физически они связаны одним app и Lua extension. В manifest можно описать capability отдельно для будущего выноса.

## Модель доставки

| Тема | A. Отдельные BeamMP resources | B. Один ресурс, внутренние модули/флаги |
|---|---|---|
| Загрузка и shared state | BeamMP сам обнаруживает `Resources/Server/<module>/main.lua` и клиентские zip, но модули получают независимые `local state`; порядок загрузки и `require`/`dofile` между plugin-папками нельзя считать контрактом без отдельного теста на целевой версии. Нужны публичные API/события и обработка отсутствующего dependency. | Общая таблица/API доступна в одном процессе. Разделение файлов не должно подразумевать динамическую загрузку: `require`/`dofile` и cwd/package path проверяются прототипом. Надёжный вариант — сборка модулей в один `main.lua`/client extension с детерминированным bootstrap. Feature flags не требуют runtime unload. |
| События и зависимости | Event bus — фактически глобальные имена `MP.RegisterEvent`; коллизии/повторная регистрация и порядок между ресурсами риск. Контракты становятся межресурсными. | События и callback registration централизованы; можно проверить зависимости при старте. Меньше сетевых/API границ. |
| Toggle/live | Серверный каталог можно переносить через имеющийся dashboard, но активный Lua нельзя безопасно выгрузить; всё равно нужен restart. Client zip меняется на сервере, игроку для гарантированного состава нужна reconnect/redownload; текущий client manifest не управляет server feature compatibility. | Toggle флага также применяется только после restart/reconnect. Изменение одной общей версии проще сделать атомарно, но невозможно независимо обновить части без пересборки всего пакета. |
| Upgrade, test, rollback | Меньше blast radius при полностью независимых модулях, зато риск несовместимых версий/dependency order и миграций state между ресурсами. По отдельности тестируется только после появления API. | Совместимый релизный комплект и rollback одного артефакта проще; модульные unit/contract tests возможны до разрезания ресурсов. Сбой одного модуля может сорвать общий bootstrap — изолировать optional init через проверку manifest и graceful-disable. |

**Решение: модель B, с логическим разделением и собираемым артефактом, не динамическим hot-loading.** Сейчас race/time/powerups активно мутируют один `local state`, имеют единый tick и file-command/chat dispatch. Модель A заставила бы вынести интерфейсы до появления безопасных seam. Оставить BeamMP одним server resource и одним client zip на ранних фазах. Если позже отдельный мод станет действительно независимым, повторно оценить A после теста конкретной BeamMP-версии, загрузки/путей и reconnect delivery.

Если будет включён отдельный исходный файл-модуль, не полагаться на неиспытанные Lua `require`/`dofile`: сначала smoke test в чистом тестовом сервере. До этого модульная сборка должна выдавать существующие точки входа `plugins/server/KunetskaEvents/main.lua` и один `kunetskaEvents.lua`; deployed runtime получает bundle, а не требует произвольных путей. Проверки сохраняют лимит LuaJIT для клиентского итогового файла: ≤200 top-level locals, ≤60 upvalues/function.

## Manifest и зависимости

Версионируемый JSON рядом с ресурсом. Канонический файл — `plugins/server/KunetskaEvents/modules.json`; отдельного манифеста в клиентском zip сейчас нет, поэтому версия клиента не подтверждена. Минимальная схема:

```json
{
  "schema_version": 1,
  "modules": [{
    "id": "race", "name": "Заезды", "version": "1.0.0",
    "requires": [{"id": "core", "version": ">=1.0.0,<2.0.0"}],
    "server": true, "client": true,
    "optional": true,
    "settings": {"finish_timeout": 30},
    "restart_policy": "server_restart_and_client_reconnect"
  }]
}
```

Правило из проекта: dependency включается автоматически вместе с зависимым модулем; отключить/удалить dependency можно только после отключения всех его dependents. В текущей реализации автоматического включения нет: панель отвечает `dependency_missing` и просит включить зависимость явно. Циклы, неизвестные имена, повторные имена, несовпадение версий и отсутствующий обязательный модуль — отказ от изменения и понятная ошибка, не best effort. `core` имеет `optional:false`; для чисто серверных модулей `client:false`, для UI-пакета отдельно отметить `server:false`. Позже добавить `api_version`/capabilities, не подменяя ими `version` ресурса.

## Toggle protocol и клиентская совместимость

1. Считать фактические manifests и файлы в `Resources/Server`, `Server_Disabled`, `Client`, `Client_Disabled`; проверить schema, хеш/версию, зависимости, клиент-серверный комплект и свободное место/пути. До мутации показать diff и требуемый restart/reconnect.
2. Вычислить полный желаемый graph enabled modules. Отказаться при отсутствующем обязательном артефакте или несовместимой версии. Для KunetskaEvents это уже делает `/api/p0/modules`: проверка зависимостей, версий и optional. Legacy `/api/*toggle` остаётся для файловых zip и capability-флагами KunetskaEvents не управляет.
3. Записать манифест и runtime-проекцию атомарно, предварительно сохранив предыдущую копию для отката, и добавить запись в журнал. Перемещений каталогов для capability-флагов нет. Если шаг не прошёл — вернуть манифест и runtime назад. Не перезапускать между половинными шагами.
4. Серверные флаги действуют только после полного перезапуска BeamMP. Lua читает `modules.runtime`; граф зависимостей проверяет панель при записи, а не bootstrap. Не пытаться unregister/load Lua module на лету.
5. Client zip старой версии: в проекте сервер при join сообщает `ke_capabilities` (protocol version + нужные module IDs/версии). Сейчас handshake не реализован. Старый клиент не понимает такое событие — совместимость сохраняется старым wire contract; модуль с новым обязательным клиентским payload нельзя включать, пока клиентский архив доступен и sync подтверждён. При несовпадении отключить только клиент-зависимую функцию и объяснить переподключение/обновление; не запускать гонку с обязательной механикой, которой клиент не поддерживает. Текущий zip раздаётся BeamMP, dashboard manifest — только аудит, не доказательство, что подключённый клиент уже обновился.

Операции остаются restart policy даже для внутреннего feature flag. Исключение — dashboard-only `history`: он гейтится сразу, без рестарта. Не обещать «мгновенное отключение» серверных модулей игрокам в текущей сессии.

## Владение состоянием

- `core`: player registry, event writer и файловые API. Один владелец `runtime/events.ndjson`; только append. Схема событий из `docs/contracts/p0.md` (race_start/finish/end, incident, player_join/leave, time_set) не меняется при отключении истории.
- `race`: единственный владелец race phase/id, участников, finish order, countdown, deadline и формата. В текущем коде это подмножество `state.phase`, `race_id`, `participants`, `finish_order`, `finish_deadline`, `race_format` плюс `prepare_payloads`/pending race. Эволюция — в `KE.race`, но snapshot `runtime/state.json` остаётся совместимым фасадом.
- `time`: единственный владелец `base_time/current_time`, pending restore, night/evening таймеров; клиентское зеркало отдельно в `M._timeState`. Выключение сначала завершает/восстанавливает временный event.
- `powerups`: `taken_powerups`, pickups/debuffs/shields/balance; гонка читает публичные команды/запросы, но не пишет внутреннюю таблицу powerups. Временный общий race context передаётся через узкий API.
- `missions`: активные миссии `state.missions` и автобусные сессии `state.bus_missions` (browsing/active/result, смена, продолжение), статистика `state.mission_stats` (`runtime/mission_stats.json`), маршруты `state.mission_routes` (`runtime/mission_routes.txt`, дедупликация с `map_key`/`dropoff.z`, `uses`), автобусная библиотека `state.bus_routes`/`state.bus_route_sigs`/`state.bus_line_next` (`runtime/bus_routes.txt`, сигнатуры, непереиспользуемые номера линий, до 300 маршрутов на карту, `uses`) и рынок `state.mission_orders`, журнал `mission_complete`. Флаг модуля `missions` — единственный источник отключения; выключение не удаляет статистику, результаты `mission_results` и библиотеки маршрутов.
- `history`: SQLite/offset принадлежат `dashboard/p0_core.py` и `dashboard/p0_history.py`; NDJSON — core. `settings.txt` нельзя сделать владельцем настроек модулей: до миграции core читает старые ключи, новые файлы/ключи имеют одно назначение и обратную совместимость. `active_pool.txt`, `finish_point.txt`, `leaderboard.txt` остаются у соответствующих модулей до отдельной миграции.
- Любая панельная команда идёт через общий command dispatcher; модуль владеет только своим валидатором и handler. Snapshot формирует core из read-only проекций модулей, а не несколько writers в один JSON.

## Поэтапная миграция

1. **Зафиксировать контракты, без поведения:** manifest schema, таблица событий/GUI hooks, mapping старых settings и тестовые golden payloads. Добавить в дизайн/API список владельцев. Артефакты остаются прежними.
2. **Выделить безопасные листья:** dashboard `history` и `admin` уже разнесены в Python (`dashboard/p0_core.py`, `dashboard/p0_history.py`, `dashboard/p0_admin.py`, доменные `dashboard/*_api.py`/`server_control.py` vs точка входа `app.py`); закрепить границы и тесты, не переносить state из Lua. В клиенте отделить документально HUD event contract, оставить один `app.vue`.
3. **Сборка без логических изменений:** разложить исходник по модулям с одним общим namespace/API, собрать прежний server/client entrypoint. Сравнить поведение/артефакты на тестовых сценариях, прогнать LuaJIT лимиты и client manifest. Если deterministic build невозможен — оставить один source-файл и не рисковать runtime loader.
4. **Первый реальный toggle — optional powerups — сделан:** флаг default-on, preflight, очистка состояния и выключенные handlers есть; гонка в `powerup_mode=off` проходит. Старый settings по-прежнему читается. Rollback — предыдущий bundle + settings backup. Второй toggle, `history`, тоже сделан: он dashboard-only и гейтится без рестарта.
5. Добавлять `time` или `hud` по одному после контрактных тестов и capability handshake. Race/core последними не делить; модель A рассматривать лишь после нескольких стабильных релизов B и проверки BeamMP.

На каждом этапе: тест старой конфигурации, старого client zip, reconnect, start/stop race, перезапуск с активным NDJSON history, LuaJIT check, dashboard manifest/toggle tests. Без теста на живом сервере — никакого production deploy.

## Что не делить

- `core` / writer NDJSON / command dispatcher / player registry — на зависимые optional resources.
- Race phase/participant lifecycle (`ke_prepare` → countdown → racing → finish/stop) — до появления узкого стабильного API.
- Один `ke_tick` и клиентские `onUpdate`/`onPreRender` на отдельные runtime-циклы без измерения частоты и порядка.
- Существующий wire contract `ke_*`, JSON snapshot и форматы `runtime/cmd.txt`, NDJSON; переименование событий не является «рефакторингом модулей».
- `KunetskaLeaderboard/app.vue` сейчас на несколько разных приложений: выносить музыку, proposal или boost отдельно без собственного UI lifecycle и fallback не безопасно.
- `settings.txt` и полный клиентский zip на отдельные пакеты в первом проходе: это наиболее вероятный путь к смешанным версиям и неполной установке.
