# Ready-check contract

Обновлено: 2026-12-09.

Проверка готовности перед стартом. Входит в fairness MVP.

## Настройки

- `ready_check_enabled` — по умолчанию `0` (opt-in). Включается в панели на вкладке «Настройки заездов», `1` включает проверку.
- `ready_timeout` — 30 секунд, пока фиксировано.
- Команда: `SET_READY_CHECK|1|0`.
- Pool config / `settings.txt`: глобальное поле `ready_check_enabled`. В конфиг заезда (`race_presets`) оно не входит: применение, запуск, предложение из HUD и календарь ready-check не меняют.

## Поток

1. Игрок/админ/предложение запускает заезд, состав и точка старта уже выбраны.
2. Сервер не начинает countdown, а входит в фазу `ready`.
3. Всем участникам уходит `ke_ready_check` payload:
   `race_id|deadline_epoch|ready_count|total|required`
4. Клиент показывает окно «Готов / Не готов» и таймер. Кнопки отправляют:
   `ke_ready|race_id|1` или `ke_ready|race_id|0`.
5. Сервер проверяет: игрок в участниках, `race_id` совпадает, дедлайн не истёк. Один голос на игрока, можно менять.
6. Когда готовы все — countdown начинается сразу.
7. По дедлайну:
   - неготовые исключаются из состава;
   - если готовых >= 2, заезд стартует с ними;
   - иначе заезд отменяется с сообщением в чат.
8. Disconnect убирает игрока из ready state.
9. `stopRace`, смена режима, дуэль, новое предложение — очищают ready state.

## State JSON

Добавить:

```json
{
  "phase": "ready",
  "ready_count": 2,
  "ready_total": 3,
  "ready_deadline": 1760000030,
  "ready_required": 3
}
```

После старта phase снова `countdown`/`racing`, ready-поля можно очистить.

## События

- Server → client `ke_ready_check`: `race_id|deadline_epoch|ready_count|total|required`.
- Client → server `ke_ready`: `race_id|1|0`.
- Server → all `ke_ready_check` при изменении счётчиков и при закрытии (payload с `0|0` или отдельный `hide`).
- При отмене — `ke_ready_check` с `race_id|-1|0|0|0` и чат-сообщение.

## UI

- Оверлей по центру, `pointer-events` только на панели.
- Таймер, счётчик `готовы N/M`, кнопки «Готов» и «Не готов».
- Не перекрывать intro/result/boost/music/proposal.
- После голоса кнопка меняет состояние, можно передумать.
- На `ke_stop` и `ke_prepare` оверлей закрывается.

## Границы MVP

- Один общий ready-check на заезд, без сложных ролей.
- Без push-уведомлений; только HUD.
- Если клиент не понял событие, он просто не голосует и выпадает по таймауту.
- Не менять формат `ke_prepare`/`ke_countdown`; ready — отдельная фаза до них.
