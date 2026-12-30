# Контракт соло-миссий (Такси/Доставка)

Обновлено: 2026-12-30.

Пер-игровые миссии, работающие независимо от глобального заезда. Игрок запускает миссию из HUD, проезжает цикл «подбор → доставка» и получает счёт в лидерборд.

## Событие `ke_mission` (S→C)

Payload pipe-delimited, первое поле — тип:

```text
request_point|<pickup|dropoff>|<min_dist>|<max_dist>|<origin_x>|<origin_y>|<origin_z>
offers|<taxi|delivery>|<tariff>|<offer1>|<offer2>|<offer3>
start|<taxi|delivery>|<tariff>|<passenger_or_cargo>|<px>|<py>|<pz>
loaded|<dx>|<dy>|<dz>|<destination>
prompt|<wait_loading>
end|<score>|<stars>|<distance_m>|<time_sec>|<reason>
abandoned|<passenger_left|abandoned|timeout>
profile|<total>|<score>|<avg_stars>|<best_streak>|<failures>|<tariff>
```

Три точки подбора (кольца 200–500 м, 500–1200 м и 1200–3000 м) выбирает клиент на дорожной сети в ответ на `request_point`; сервер формирует три предложения с разными пассажирами/грузами. Каждый offer в `offers` состоит из пяти `|`-полей: `passenger_name|distance_m|px|py|pz` (три offer'а идут подряд после `format` и `tariff`).

Водитель принимает одно предложение через `ke_mission_accept` (индекс 1–3), после чего сервер отправляет `start` с выбранной точкой. До принятия заказ можно отменить (`ke_mission_abandon` в стадии `awaiting_offers`): миссия снимается без `mission_complete` и не считается провалом. Если водитель не выбрал предложение за 90 с ожидания, сервер также снимает заказ без записи провала и уведомляет клиента (`abandoned|timeout`). После погрузки сервер запрашивает точку доставки (500–3000 м от подбора) через `request_point|dropoff` → клиент присылает одну точку `ke_mission_point`, сервер отвечает `loaded`.

Стадии активной миссии: `awaiting_offers` → (accept) `to_pickup` → (arrive) `loading` → (doors open/close) → выбор точки доставки → `to_dropoff` → (arrive) `unloading` → (doors open/close) `end`. Таймаут ожидания офферов по умолчанию 90 с (`offer_timeout`, 10..600), активной миссии — 1200 с (`active_timeout`, 60..7200); значения задаются в панели «Работа» → «Настройки работы» и пишутся в `mission_config.txt`.

Сервер валидирует точки: pickup — в пределах 0..3500 м от серверной позиции игрока; dropoff — не дальше 4000 м от pickup и 12000 м от игрока. Прибытие считается в 2D (`x,y`), радиус 10 м, координаты клиента сверяются с серверной позицией игрока.

Классы машин: по умолчанию такси разрешено только легковым (`passenger`), доставка — только пикапам и фургонам (`pickup_van`). Сервер проверяет класс модели из третьего поля `ke_mission_start` по `runtime/vehicle_classes.txt`; неподходящая машина получает отказ. Неизвестная модель или отсутствие `vehicle_classes.txt` трактуются fail-open. Списки классов для такси и доставки, а также ручные переопределения классов модовых машин (`class_override=model|class`) задаются в панели вкладки «Работа» → «Настройки работы» и хранятся в `Resources/Server/KunetskaEvents/mission_config.txt`; сервер перечитывает файл при старте миссии. Переопределение из `mission_config.txt` имеет приоритет над `vehicle_classes.txt` и действует только на миссии. Без файла действуют значения по умолчанию (`passenger` / `pickup_van`, таймауты 90/1200 с).

## События клиента (C→S)

```text
ke_mission_start          <taxi|delivery>|<hp>|<model>
ke_mission_point          <x>|<y>|<z>|<label>  (3 раза для pickup, 1 для dropoff)
ke_mission_accept         <index 1-3>
ke_mission_arrive         <x>|<y>|<z>
ke_mission_door           <open|close>
ke_mission_damage         <amount>|<harsh>
ke_mission_abandon        (без payload; до принятия — отмена без провала)
ke_mission_profile_request  (без payload)
```

`<hp>` в `ke_mission_start` — мощность в PS (диапазон 20..2000). `<label>` в `ke_mission_point` — название ближайшей точки интереса карты (POI, до 150 м от точки) или пусто. Сервер очищает label (не более 60 байт UTF-8, без `|` и переводов строк; обрезка по байтам UTF-8 безопасна и не разрывает символ) и при пустом значении подставляет локализованное «Точка на карте» / «Map point» в `destination` команды `loaded`.

## Тарифы

Определяются по мощности машины (HP в PS передаёт клиент). Для доставки тариф всегда `cargo`:

| Тариф | PS | База | За км |
|---|---|---|---|
| econom | ≤100 | 50 | 25 |
| comfort | ≤200 | 80 | 40 |
| comfortPlus | ≤300 | 120 | 60 |
| business | >300 | 200 | 100 |
| cargo (доставка) | — | 80 | 40 |

## Рейтинг 5 звёзд и счёт

Множитель к тарифу такси:

| Звёзды | × |
|---|---|
| 5 | 1.2 |
| 4 | 0.9 |
| 3 | 0.75 |
| 2 | 0.5 |
| 1 | 0.25 |

Такси: старт с 5★. Событие урона >3% за раз снижает рейтинг на 1★; резкое движение (`ke_mission_damage` с флагом `harsh`, ускорение >18 м/с²) снижает на 1★ не чаще раза в 2 с (минимум 1★) и добавляет 0.5% урона. Урон такси >50% → пассажир уходит (`passenger_left`), счёт 0. Иначе счёт = `floor((база + км × за_км) × множитель звёзд)`.

Доставка: счёт = `floor((база + км × за_км) × (100 − урон) / 100)`. Повреждения не завершают заказ автоматически: даже при 100% урона его можно довезти, счёт будет 0 (`completed`). Причина `cargo_destroyed` больше не выдаётся (остаётся только в старых записях).

Причины завершения: `completed`, `passenger_left`, `abandoned`, `timeout`. Отмена после принятия (`ke_mission_abandon` в активной миссии) завершает её с `reason=abandoned`, счётом 0 и записывается как провалом. После ненормального завершения HUD на экране «Работа» показывает причину (`passenger_left`, `timeout`, `abandoned` и т.п.), а при обычном `completed` уведомление не показывается.

## Двери, пассажир и маркер

Цикл дверей/багажника выполняет сам мод: `latchesOpen`/`latchesClose` через `core_vehicleBridge.executeAction`, если API доступно; иначе анимации нет (фоллбек). Клиент ждёт 1.8 с перед `ke_mission_door|close`, сервер требует не менее 1 с между `open` и `close`.

В такси на пассажирское место садится манекен через `gameplay_seatOccupants.setDummyOccupant` (BeamNG 0.40+); без API миссия продолжается без манекена. Маркер цели — нативный `ringMarker` (как финиш в заездах), при недоступности модуля или выключенных маркерах используется debug-луч.

## Настройки «Работы»

Хранятся в `Resources/Server/KunetskaEvents/mission_config.txt` (key=value, пишет только панель):

```text
taxi_classes=passenger,pickup_van
delivery_classes=pickup_van
offer_timeout=90
active_timeout=1200
class_override=<model>|<class>
```

`taxi_classes` и `delivery_classes` — непустые списки классов из `passenger`, `pickup_van`, `truck`, `bus`, `offroad`, `other`. `offer_timeout` — 10..600 с, `active_timeout` — 60..7200 с (значения вне диапазона зажимаются). `class_override` повторяется для каждой модели; модель приводится к нижнему регистру, класс — из того же набора. Панель отдаёт и сохраняет настройки через `GET`/`POST /api/p0/missions/config` (см. [p0.md](p0.md)); `POST` доступен `operator`/`admin`, `viewer` получает 403. Вкладка «Работа» показывает чипы классов для такси и доставки, поля таймаутов и список модовых машин с выбором класса (по умолчанию — авто по эвристике `classify_mod_vehicle`: `Van`/`Pickup`/`Фургон`/`Газель` и т.п. относятся к `pickup_van` до проверки грузовиков).

## Журнал и статистика

`mission_complete` пишется в `events.ndjson` для завершённой или провальной активной миссии (отмена до принятия и таймаут ожидания офферов не пишутся):

```json
{"ts":1760000000,"type":"mission_complete","data":{"pid":0,"name":"Driver0","format":"taxi","tariff":"comfort","score":123,"stars":4,"distance":1500,"time":95,"reason":"completed"}}
```

Записи `mission_complete` попадают в таблицу `mission_results` (`pid`, `name`, `format`, `tariff`, `score`, `stars`, `distance`, `time`, `reason`, `ts`, `season_id`) и складываются в общий лидерборд и очки активного сезона (`season_points`).

Статистика водителя `mission_stats` хранится по имени игрока в `runtime/mission_stats.json` и переживает рестарт. Это серверная статистика только для HUD-профиля водителя: профиль отдаёт `total`, `score`, `avg_stars`, `best_streak`, `failures`, `tariff`; тариф активной миссии приоритетнее сохранённого. Вкладка панели «Работа» читает не этот файл, а таблицу `mission_results` из SQLite через `GET /api/p0/missions` (см. [p0.md](p0.md)): сводку, последние миссии и топ водителей.

## Флаги

Миссии включаются и отключаются только модулем `missions` во вкладке «Модули и плагины» (`modules.json` и `modules.runtime`, строка `missions=1/0`). При `missions=0` сервер игнорирует все обработчики миссий (`ke_mission_start`, `ke_mission_point`, `ke_mission_accept`, `ke_mission_arrive`, `ke_mission_door`, `ke_mission_damage`, `ke_mission_abandon`, `ke_mission_profile_request`) и не тикает активные миссии, не выдаёт офферы и не пишет `mission_complete`. Клиент получает `missions=0` в `ke_modules`, скрывает/блокирует экран «Работа» в HUD (показывает сообщение «Соло-миссии отключены» / «Solo missions are disabled» и не отправляет `ke_mission_*`). Настройка `missions_enabled` в `settings.txt` не используется. Флаг применяется после рестарта BeamMP и переподключения клиента.

## Очистка

При отключении игрока `state.missions[pid]` очищается, статистика (`mission_stats`) сохраняется.
