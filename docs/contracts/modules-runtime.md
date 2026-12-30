# Runtime module flags

Обновлено: 2026-12-30.

Модель B: один серверный ресурс и один клиентский zip. Dashboard пишет `modules.json` для людей и API, а рядом — простой `modules.runtime` для Lua.

## Файл

`Resources/Server/KunetskaEvents/modules.runtime`, по одной строке:

```text
core=1
race=1
time=1
powerups=1
missions=1
hud=1
history=1
admin=1
```

`1` — включён, `0` — выключен. `core=1` всегда. Если файла нет, все модули считаются включёнными; некорректное значение известного флага также означает включение. Неизвестные строки игнорируются.

## Сервер

- Читать файл при старте вместе с настройками.
- Флаги читаются при запуске; поведение отдельных отключённых модулей описано ниже.
- `powerups=0`: не регистрировать powerup/sabotage события, не обновлять powerups в tick, при старте заезда принудительно ставить `powerup_mode="off"`, не спавнить сферы.
- `missions=0`: сервер игнорирует все обработчики/события миссий (`ke_mission_start`, `ke_mission_route`, `ke_mission_point`, `ke_mission_accept`, `ke_mission_arrive`, `ke_mission_door`, `ke_mission_damage`, `ke_mission_abandon`, `ke_mission_profile_request`) и не тикает активные миссии, не выдаёт офферы и не пишет `mission_complete`. Сервер передаёт флаг в `ke_modules` как `missions=0/1`; при `missions=0` клиент показывает «Соло-миссии отключены» / «Solo missions are disabled» на экране «Работа» и не отправляет `ke_mission_*`. Модуль `missions` — единственный переключатель соло-миссий: в `modules.json` у него пустой `settings` и `state_files: ["runtime/mission_stats.json", "runtime/mission_routes.txt"]`; настройка `missions_enabled` в `settings.txt` не читается и не учитывается. При включённом модуле статистика водителей хранится в `runtime/mission_stats.json`.
- `time=0`: синхронизация и сохранение времени отключены; команды и запросы получают уведомление. Естественные часы игры не останавливаются. В состоянии записываются `time_module=false` и `time_available=false`.
- `race=0` пока не поддерживается: race считается обязательным, как и core. Не давать выключить race в dashboard, пока runtime не готов.
- `hud=0`: при получении `ke_modules` и по запросу `ke_uiHudReady` клиент передаёт в Vue событие `KunetskaModules` с полем `hud` (boolean). Приложение остаётся в раскладке, скрывает таблицу и дополнительные панели, сбрасывает их таймеры. Клиент не отправляет в таблицу standings.
- При `hud=0` клиент добавляет приложение в пустую раскладку только для активных `ke_ready_check`, `ke_car_pick` и `ke_car_vote`. Повторный `ke_modules` не отменяет открытие такого окна. Закрытие или истечение срока до загрузки отменяет добавление. После загрузки `ke_uiHudReady` восстанавливает выбор и голосование, `ke_readyCheckHudReady` — готовность. Правила и таймеры сервера не меняются.

## Dashboard

- При каждом изменении `modules.json` атомарно писать `modules.runtime` рядом.
- `modules.json` остаётся источником для UI, `modules.runtime` — только runtime-проекция.
- При откате манифеста откатывать и runtime-файл.
- Если runtime-файл отсутствует, health показывает предупреждение, но сервер работает со всеми модулями.

## Ограничение

Это не hot-reload. Изменения применяются только после полного рестарта BeamMP.
