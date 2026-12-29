# Контракт соло-миссий (Такси/Доставка)

Обновлено: 2026-12-29.

Пер-игровые миссии, работающие независимо от глобального заезда. Игрок запускает миссию из HUD или чата, проезжает цикл «подбор → доставка» и получает счёт в лидерборд.

## Событие `ke_mission` (S→C)

Payload pipe-delimited, первый поле — тип:

```text
request_point|<pickup|dropoff>|<min_dist>|<max_dist>|<origin_x>|<origin_y>|<origin_z>
start|<taxi|delivery>|<tariff>|<passenger_or_cargo>|<px>|<py>|<pz>
loaded|<dx>|<dy>|<dz>|<destination>
prompt|<open_door|wait_loading|close_door>
end|<score>|<stars>|<distance_m>|<time_sec>|<reason>
abandoned|<passenger_left|cargo_destroyed|abandoned>
profile|<total>|<score>|<avg_stars>|<best_streak>|<failures>|<tariff>
```

Точку подбора (200–800 м от игрока) и точку доставки (500–3000 м от подбора)
выбирает клиент на дорожной сети карты в ответ на `request_point`; сервер сам
координаты не генерирует.

## События клиента (C→S)

```text
ke_mission_start          <taxi|delivery>|<hp>
ke_mission_point          <x>|<y>|<z>
ke_mission_arrive         <x>|<y>|<z>
ke_mission_door           <open|close>
ke_mission_damage         <damage_pct>
ke_mission_abandon        (без payload)
ke_mission_profile_request  (без payload)
```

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

Такси: −1★ за тик урона >3%; урон >30% → пассажир уходит, счёт 0.
Доставка: счёт = тариф × сохранность груза (100−урон)%; урон >80% → груз уничтожен, счёт 0.

## Журнал

`mission_complete` в `events.ndjson`:

```json
{"type":"mission_complete","pid":0,"name":"Driver0","format":"taxi","tariff":"comfort","score":123,"stars":4,"distance":1500,"time":95,"reason":"delivered"}
```

## Очистка

При отключении игрока `state.missions[pid]` очищается, статистика (`mission_stats`) сохраняется.
