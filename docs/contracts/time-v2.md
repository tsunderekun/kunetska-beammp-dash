# Time v2 contract

Обновлено: 2026-12-09.

Свой time sync вместо ChronosMP. Без копирования GPL-кода: только поведение и публичный API BeamNG.

## Состояние сервера

```lua
time_state = {
  base_todo = nil,       -- normalized 0..1, 0 = noon, 0.5 = midnight
  base_epoch = nil,      -- os.time() when base_todo was set
  day_length = 1800,     -- real seconds for a full 24h cycle
  frozen = false,
  override = nil,        -- temporary HH:MM for night/evening
}
```

`now_todo()` = `override` normalized, иначе `(base_todo + (os.time()-base_epoch)/day_length) % 1`.
`HH:MM` считается из `now_todo` с учётом того, что 0.0 = полдень.

## Команды dashboard → server

Существующий файл команд, по одной строке:

- `SET_TIME|HH:MM` — поставить время, `base_todo = HH:MM`, `base_epoch = now`.
- `TIME_FREEZE|1` — заморозить: `frozen = true`, `base_todo = now_todo()`, `base_epoch = now`.
- `TIME_FREEZE|0` — разморозить: `frozen = false`, `base_epoch = now`.
- `SET_DAY_LENGTH|900|1800|7200|86400` — реальные секунды на полный цикл.
- `TIME_SYNC` — разослать текущее время всем клиентам.

## События server → client

`ke_time_sync` с payload:

```text
HH:MM|dayLength|frozen
```

Пример: `20:30|1800|0`.

Клиент применяет:

- `ge_utils.setTimeOfDay("HH:MM")`;
- `core_environment.setTimeOfDay({time=<normalized>, play=not frozen, dayLength=dayLength})`, если доступно;
- fallback на прямой объект `TimeOfDay` (поле `time` и `play`), если `core_environment` не сработал.

## События client → server

`ke_time_request` — пустой payload. Клиент отправляет при загрузке расширения, после `onClientStartMission` и с ретраями, пока не получит `ke_time_sync`.

Старый `ke_time_report` больше не является источником истины. Если он остаётся для диагностики, сервер его игнорирует.

## State JSON

Добавить поля:

```json
{
  "time": "20:30",
  "time_available": true,
  "time_frozen": false,
  "time_day_length": 1800
}
```

`time` обновляется в активных фазах вместе с heartbeat `state.json` (раз в 1–2 с), а в `idle`/`finished` — при смене отображаемой минуты или состояния; замороженные часы в `idle` файл не переписывают. Дашборд принимает старый mtime в `idle`/`finished`, пока процесс сервера жив, и требует свежий снимок в активных фазах (`ready`/`countdown`/`racing`/`intermission`). `time_available=false`, если часы ещё не инициализированы или процесс сервера остановлен.

## Персистентность

Файл `plugins/server/KunetskaEvents/time_state.json`:

```json
{
  "base_todo": 0.854,
  "base_epoch": 1760000000,
  "day_length": 1800,
  "frozen": false
}
```

При старте восстановить `base_todo` с учётом прошедшего времени. При записи использовать временный файл + rename.

## Ночной и вечерний ивенты

Не перезаписывать `base_todo`. Ставить `override`, рассылать `ke_time_sync`, по окончании сбрасывать `override` и рассылать вычисленное текущее время.

## Dashboard

`/api/time`:

- `settime` → `SET_TIME|HH:MM`;
- `freeze` → `TIME_FREEZE|1`;
- `unfreeze` → `TIME_FREEZE|0`;
- `setdaylength` → `SET_DAY_LENGTH|N`, допустимые значения 900/1800/7200/86400;
- `sync` → `TIME_SYNC`.

UI: слайдер времени, пресеты, кнопка freeze/unfreeze, селект длины суток, индикатор `frozen`. Без ChronosMP.

## Что не делаем

- Раздельные `dayLength` и `nightLength`: BeamNG даёт один `dayLength` на полный цикл.
- Управление `simTimeAuthority` / физическим timescale.
- Голосование за время и чат-команды ChronosMP.
- Копирование кода ChronosMP (GPL-3.0).
