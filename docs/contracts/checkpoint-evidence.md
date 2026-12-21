# Checkpoint evidence contract

Обновлено: 2026-12-22.

Серверное подтверждение чекпоинтов и штрафы за срез для fairness. Чекпоинты по-прежнему генерирует клиент; сервер получает последовательность, штрафует пропуски и отклоняет финиш с незакрытыми чекпоинтами.

## События client → server

`ke_cp_total` payload:

```text
<total>
```

- `total` — сколько чекпоинтов сгенерировано в заезде (0, если чекпоинтов нет).
- Отправлять в `onPrepare` после `generateCheckpoints`, пока сервер в `countdown`/`racing`.

`ke_cp` payload:

```text
index|total
```

- `index` — номер пройденного чекпоинта, начиная с 1.
- `total` — сколько чекпоинтов в заезде.
- Отправлять после каждого фактического прохождения, один раз на индекс.

`ke_cut` payload:

```text
current|total
```

- Отправлять при попытке финиша, когда текущий чекпоинт ещё не пройден.
- Повторно можно отправлять после того, как игрок прошёл следующий чекпоинт (клиент сбрасывает `_cutReported` при прохождении CP).

## Сервер

- `ke_cp_total`: принять в `countdown`/`racing`, только от участника; хранить `p.cp_total`.
- `ke_cp`: принять только во время `racing`, только от участника; хранить `p.cp_progress`.
  - `index == cp_progress + 1` — проверить сектор от предыдущего CP: если `dt >= 2` и `moved / dt > 150 м/с` (и не grace/ignore), это `cut`-нарушение `sector too fast`; обновить прогресс и `cp_last_at`/`cp_last_dist`.
  - `index > cp_progress + 1` — пропущено `skipped = index - progress - 1`; записать `incident kind="cut"` с деталями `checkpoint <progress>/<total>`, начислить штраф по настройкам; обновить прогресс до `index`.
  - `index <= cp_progress` — игнорировать дубль.
- `ke_cut`: принять во время `racing` от участника, не finished/disq; `missing = total - (current - 1)`; throttle 2 сек (`allowAt(playerID, "ke_cut", 2)`); `incident cut`, штраф по настройкам. `p.cut_finish_charged` помнит максимум уже покрытых оставшихся CP, поэтому повторные `ke_cut`/`ke_arrived` без новых пройденных CP не штрафуют за них повторно.
- `ke_offroute`: принять во время `racing` от участника, throttle 3 сек; пороги наблюдения на клиенте — уход >35 м, прогресс вперёд >100 м, возврат <=25 м; `incident cut` detail `offroute shortcut <payload>`; штраф как за один пропущенный CP (или только инцидент при `cut_mode=off`). Флаг `p.cut_since_cp` не даёт следующему `ke_cp`/`ke_cut`/`ke_arrived` оштрафовать за тот же чекпоинт второй раз; сбрасывается на следующем чекпоинте.
- `ke_onPosUpdate`: рывок вперёд больше `max(100 м, 150 м/с × dt)` вне grace/ignore — одно `cut`-нарушение (`route jump -Nm`) по правилам `cut_mode`/`cut_limit` (в `drag`/`derby` только инцидент); новое значение `p.dist` принимается сразу, база сектора (`cp_last_at`/`cp_last_dist`) сбрасывается, повторно тот же скачок не штрафуется. В `state.json` участника добавлено поле `dq_reason` (`null` без DQ).
- `ke_arrived`: если `state.checkpoints_enabled` и `cp_total > 0` и `cp_progress < cp_total` — при `cut_mode != off` отклонить финиш (не ставить `finished`, не запускать `finish_deadline`), начислить штраф за `missing` с тем же кулдауном 2 сек, отправить игроку сообщение «Финиш отклонён: не пройдены чекпоинты (X/Y)», записать `incident cut` (если кулдаун позволил), `writeStateJson`. При `cut_mode=off` финиш не отклоняется, пишется только инцидент.
- Настройки правил (`settings.txt`): `cut_mode=off|penalty|disq`, `cut_penalty_sec=5..60`, `cut_limit=0..10`. В `penalty` штраф `min(6, missing) * cut_penalty_sec` за событие; при `cut_limit > 0` DQ на `cut_count >= cut_limit`. В `disq` — DQ на первом подтверждённом нарушении. `cut_count` считает события нарушений, `cut_penalties` — накопленные секунды.
- Штрафы за срез не применяются в `derby` и `drag` и при `checkpoints_enabled != true`; в этих случаях `cut` остаётся только записью инцидента.
- Старые клиенты без `ke_cp_total`: при `cp_total = 0/nil` финиш не отклоняется, `ke_cp`/`ke_cut` работают как раньше.
- Сброс прогресса на новый заезд.
- `ring`: `ke_lap` принимается только при `cp_progress >= cp_total > 0` (throttle 2 сек); промежуточный круг сбрасывает `cp_progress`, `cut_since_cp`, `cut_finish_charged`; на последнем круге участник финиширует, `ke_arrived` в `ring` игнорируется. Отсутствие валидного цикла отменяет старт через `ke_ring_unavailable`, поэтому сервер никогда не ждёт `ke_lap` от клиента, который едет спринт.

## Клиент

- Единый генератор чекпоинтов для `sprint`/`rally`/`ring`: кольцо — `clamp(round(длина/200), 3..8)` (отступ от старта 60 м, от финиша 70 м, шаг >=85 м), спринт/ралли — `clamp(ceil(длина/300), 3..16)`. Идеальные позиции `длина·i/(n+1)`, окно `lo = max(предыдущий+spacing, ideal−60)`, `hi = min(длина−finishMargin, nextIdeal−spacing, ideal+60)`; при нехватке места число CP уменьшается, но CP никогда не ставится вне окна (проверено на 250–290 м). Штрафы при выборе точки: перекрёсток ближе 20 м (+1000), поворот >35° на следующих 220 м, гребень `|z(d+15)-2z(d)+z(d-15)| > 2.5 м`, уклон >9%; бонус за прямую через 20–45 м после поворота/развилки.
- Каждый CP хранит `pos`, `dir`, `routeDist`, `radius` (в `M._cpMeta`, синхронно с `checkpoints`). Триггер: радиус 18 м (ралли 20 м), `dot(pos−cp, dir) >= -2`, `|dz| <= 6 м`, окно прогресса `|routeDist−cp.routeDist| <= 60 м` (если прогресс ещё не посчитан, допускается). Селектор `M._checkpointHit(index, pos[, progress])`.
- Финиш — плоскость `M._finishCrossed(pos, requireProgress)`: нормаль по последним 12 м маршрута (`racePath.finishNormal`), `dot(pos−finish, normal) >= 0`, боковое смещение <=13 м, `|dz| <= 4.5 м`; для `ring` дополнительно `racePath.lastAt >= длина−55`. Сфера 15 м остаётся только fallback, если маршрута/нормали нет (лобби/старые сценарии). У кольца финиш засчитывается только после всех CP круга.
- Ориентирование: спавн на решётке, `ke_recover_ok` и `ke_repair_checkpoint` (старт/CP) ставят курс по касательной маршрута вперёд через `M._routeTangentAt(pos, hintDist, fallback)`. Для кольца `hintDist=0` выбирает исходящий первый сегмент, а не входящий последний; у CP берётся `M._cpMeta[idx].dir`. Вектор на финиш используется только как fallback без маршрута.
- После `currentCpIdx = currentCpIdx + 1` отправить `ke_cp` с пройденным индексом и `#checkpoints`, сбросить `M._cutReported`.
- После генерации чекпоинтов отправить `ke_cp_total` (`#checkpoints` или `0`).
- Не отправлять, если `TriggerServerEvent` недоступен.
- Не менять существующие тосты, GPS и финиш.
- `ke_offroute` (клиент): отслеживается только в `sprint`/`rally`/`ring`/`heat_final` при `cut_mode != off`, не до `GO`, не после финиша/DQ, не в окне recovery grace и не при активном возврате на маршрут. Уход дальше 35 м запускает эпизод, предупреждение «ВНЕ МАРШРУТА» — через 3 с; при прогрессе вперёд >100 м и отсутствии возвращения клиент один раз шлёт `ke_offroute` (`advanced|offset`); возврат ближе 25 м сбрасывает эпизод. Порог входа всё ещё выше гистерезиса выхода, широкие перекрёстки/обочины до 35 м не штрафуются.
- Отказы маршрута (до `ke_cp_total`, во время `countdown`): `ke_ring_unavailable` (пусто), `ke_sprint_unavailable` (`длина|минимум`), `ke_rally_unavailable` (`причина`). Сервер отменяет старт сообщением и шлёт `ke_stop`; старые клиенты событий не шлют.
- Восстановление (`M._performRecover` / `ke_recover_ok`): безопасная точка на пройденном маршруте (`M._recoverPointSafe`, `M._findSafeRecoverPoint`) — локальный поворот на ±12 м <=15°, не ближе 10 м к перекрёстку (`buildJunctionGrid`/`isNearJunction`); если ближайшая проекция в повороте, откат назад по маршруту шагом 5 м до 120 м до первой безопасной точки. Безопасная прямая предпочтительнее CP/старта; иначе fallback на CP/старт. Впереди `_routeIdx`/текущего прогресса точка не выбирается, курс — касательная вперёд (`_routeTangentAt`).

## События правил

- Сервер → клиент `ke_fairness_config`: `cut_mode|cut_penalty_sec|cut_limit|drag_mode|drag_penalty_sec|drag_limit`. Отправляется по `ke_fairness_req` и при изменении команд `SET_CUT_*`/`SET_DRAG_*`.
- Сервер → игроку `ke_fairness_violation`: `kind|count|limit|penalty_sec|mode` (`kind=cut|drag`, `mode=penalty|disq`). Используется HUD для счётчика и причины.
- Команды `SET_CUT_MODE|off|penalty|disq`, `SET_CUT_PENALTY|N`, `SET_CUT_LIMIT|N`, `SET_DRAG_MODE|...`, `SET_DRAG_PENALTY|N`, `SET_DRAG_LIMIT|N` обновляют правила на лету и рассылают `ke_fairness_config`.

## Границы

- Сервер не хранит геометрию чекпоинтов и не проверяет позицию; `ke_offroute` и `ke_cp` — клиентские наблюдения, сервер применяет к ним throttle и правила, но не может доказать их при подменённом клиенте.
- Если клиент не отправил `ke_cp_total`, сервер не может отклонить финиш по числу CP, но штрафы по `ke_cp`/`ke_cut` работают.
- `ke_cut` остаётся отдельным сигналом попытки финиша без чекпоинтов.
