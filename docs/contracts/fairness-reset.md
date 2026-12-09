# Fairness MVP: reset limit

Обновлено: 2026-12-09.

Первый шаг P1 fairness. Ghosting, синие флаги и auto-DQ за контакт сюда не входят.

## Правило

- `reset_limit` — сколько ресетов разрешено за заезд: `0` выключает правило, значения `1..5`, по умолчанию `2`.
- Считать только серверный `ke_onVehicleReset` во время `racing`.
- Не считать: стартовый grace, `ignore_reset_until` от powerup, ремонт и ремонтный возврат на чекпоинт.
- При превышении лимита — один раз DQ: `p.disq=true`, причина `reset_limit`, событие `ke_disq`, обновление таблицы, `checkAllFinished`.
- Счётчик и лимит видны в HUD.

## Настройки и команды

- `settings.txt`: `reset_limit=2`.
- Команда: `SET_RESET_LIMIT|0..5`.
- Pool config / пресет: поле `reset_limit`.

## State JSON

Добавить `"reset_limit":N`. У участника уже есть `resets`; не ломать поле.

## События

Server -> client:

- `ke_fairness_reset` payload `resets|limit|action`, где `action` = `warn` или `dq`.
- Отправлять локальному игроку при каждом принятом ресете; при DQ — всем.

Client:

- Показать компактный счётчик `ресеты N/L` и toast при `warn`/`dq`.
- Сбросить счётчик на `ke_prepare`/`ke_stop`.

## Dashboard

- Select в правилах Events: `0 — выкл`, `1`, `2`, `3`, `5`.
- Сохранять в pool config/settings, отправлять `SET_RESET_LIMIT|N`.
- Добавить поле в race preset config.
- Не менять repair_mode: это отдельное правило.
