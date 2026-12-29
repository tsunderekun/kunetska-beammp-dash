# Контракт соло-миссий (Такси/Доставка)

Обновлено: 2026-12-29.

Пер-игровые миссии, работающие независимо от глобального заезда. Игрок запускает миссию из HUD или чата, проезжает цикл «подбор → доставка» и получает счёт в лидерборд.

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

Каждый offer в `offers` (~-разделённые подполя):
`passenger_name|distance_m|px|py|pz`

Три точки подбора (близко 200–500 м, средне 500–1200 м, далеко 1200–3000 м)
выбирает клиент на дорожной сети в ответ на `request_point`; сервер формирует
три предложения с разными пассажирами/грузами. Водитель принимает одно
через `ke_mission_accept` (индекс 1–3), после чего сервер отправляет `start`
с выбранной точкой. Точку доставки (500–3000 м от подбора) клиент выбирает
также через `request_point` → `ke_mission_point` (одна точка → `loaded`).

## События клиента (C→S)

```text
ke_mission_start          <taxi|delivery>|<hp>
ke_mission_point          <x>|<y>|<z>  (3 раза для pickup, 1 для dropoff)
ke_mission_accept         <index 1-3>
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
