# Контракт соло-миссий (Такси/Доставка)

Обновлено: 2026-12-30.

Пер-игровые миссии, работающие независимо от глобального заезда. Игрок запускает миссию из HUD, проезжает цикл «подбор → доставка» и получает счёт в лидерборд.

## Событие `ke_mission` (S→C)

Payload pipe-delimited, первый поле — тип:

```text
request_point|<pickup|dropoff>|<min_dist>|<max_dist>|<origin_x>|<origin_y>|<origin_z>
offers|<taxi|delivery>|<tariff>|<offer1>|<offer2>|<offer3>
start|<taxi|delivery>|<tariff>|<passenger_or_cargo>|<px>|<py>|<pz>
loaded|<dx>|<dy>|<dz>|<destination>
prompt|<wait_loading>
end|<score>|<stars>|<distance_m>|<time_sec>|<reason>
abandoned|<passenger_left|cargo_destroyed|abandoned>
profile|<total>|<score>|<avg_stars>|<best_streak>|<failures>|<tariff>
```

Три точки подбора (близко 200–500 м, средне 500–1200 м, далеко 1200–3000 м)
выбирает клиент на дорожной сети в ответ на `request_point`; сервер формирует
три предложения с разными пассажирами/грузами. Каждый offer в `offers` состоит
из пяти `|`-полей: `passenger_name|distance_m|px|py|pz` (три offer'а идут
подряд после `format` и `tariff`).

Водитель принимает одно предложение через `ke_mission_accept` (индекс 1–3),
после чего сервер отправляет `start` с выбранной точкой. До принятия заказ
можно отменить (`ke_mission_abandon` в стадии `awaiting_offers`): миссия
снимается без `mission_complete` и не считается провалом. Если водитель не
выбрал предложение до таймаута ожидания, сервер также снимает заказ без
записи провала и уведомляет клиента. Точку доставки (500–3000 м от подбора)
клиент выбирает через `request_point` → `ke_mission_point` (одна точка →
`loaded`).

Классы машин: такси разрешено только легковым (`passenger`), доставка — только
пикапам и фургонам (`pickup_van`). Сервер проверяет класс модели из третьего
поля `ke_mission_start`; неподходящая машина получает отказ.

## События клиента (C→S)

```text
ke_mission_start          <taxi|delivery>|<hp>|<model>
ke_mission_point          <x>|<y>|<z>|<label>  (3 раза для pickup, 1 для dropoff)
ke_mission_accept         <index 1-3>
ke_mission_arrive         <x>|<y>|<z>
ke_mission_door           <open|close>
ke_mission_damage         <damage_pct>
ke_mission_abandon        (без payload; до принятия — отмена без провала)
ke_mission_profile_request  (без payload)
```

`<label>` в `ke_mission_point` — название ближайшей точки интереса карты (POI, до 150 м от точки) или пусто. Если пусто, сервер подставляет локализованное «Точка на карте» / «Map point» в `destination` команды `loaded`.

## Тарифы

Определяются по мощности машины (HP передаёт клиент):

| Тариф | HP | База | За км |
|---|---|---|---|
| econom | ≤100 | 50 | 25 |
| comfort | ≤200 | 80 | 40 |
| comfortPlus | ≤300 | 120 | 60 |
| business | >300 | 200 | 100 |
| cargo (доставка) | — | 80 | 40 |

## Рейтинг 5 звёзд

Множитель к тарифу:

| Звёзды | × |
|---|---|
| 5 | 1.2 |
| 4 | 0.9 |
| 3 | 0.75 |
| 2 | 0.5 |
| 1 | 0.25 |

Такси: −1★ за тик урона >3%, −0.5★ за резкое движение (ускорение >18 м/с²,
отчёт не чаще раза в 2 с); урон >50% → пассажир уходит, счёт 0.
Доставка: счёт = тариф × сохранность груза (100−урон)%; урон >80% → груз уничтожен, счёт 0.
Отмена после принятия (`ke_mission_abandon` в активной миссии) завершает её с
`reason=abandoned`, счётом 0 и записывается как провал.

## Журнал

`mission_complete` в `events.ndjson`:

```json
{"type":"mission_complete","pid":0,"name":"Driver0","format":"taxi","tariff":"comfort","score":123,"stars":4,"distance":1500,"time":95,"reason":"delivered"}
```

Записи `mission_complete` попадают в `mission_results` и складываются в общий
лидерборд и в очки активного сезона (`season_points`).

## Очистка

При отключении игрока `state.missions[pid]` очищается, статистика (`mission_stats`) сохраняется.
