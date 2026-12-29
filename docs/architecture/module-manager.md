# Архитектура менеджера модулей KunetskaEvents

Статус: реализовано в dashboard по модели B из `docs/architecture/modules.md`. В BeamMP остаются один ресурс `Resources/Server/KunetskaEvents` и один клиентский архив `Resources/Client/KunetskaEvents.zip`. Модули — логические capability-флаги внутри детерминированно собранного bundle, не отдельные BeamMP-ресурсы. Hot-loading нет.

## Статус реализации

Вкладка «Модули и плагины» (реестр модулей + админ-карточка серверных плагинов), API `/api/p0/modules` и запись манифеста работают. Реализованы: список и детали модуля, `enable` / `disable`, `bulk`, пресеты (`/api/p0/modules/presets`, сохранение и применение), health, аудит в SQLite, статус `pending_restart`.

- `powerups` переключается и применяется после рестарта BeamMP.
- `history` гейтится сразу, без рестарта: ingest останавливается, History-эндпоинты дают 409.
- `time` и `hud` применяются после рестарта BeamMP и переподключения клиентов: `time=0` выключает синхронизацию и команды времени, `hud=0` оставляет только окна готовности, выбора машины и голосования за неё. Подробности — в [contracts/modules-runtime.md](../contracts/modules-runtime.md).
- `missions` отключает соло-миссии после рестарта BeamMP (`missions=0` в `modules.runtime`): сервер игнорирует все обработчики миссий и не тикает активные миссии, клиент получает `missions=0` в `ke_modules` и блокирует экран «Работа» в HUD. Это единственный переключатель миссий, `missions_enabled` в `settings.txt` не используется. `state_files` модуля включает `runtime/mission_stats.json`; при отключении файл и `mission_results` не удаляются, а вкладка «Работа» показывает баннер и сохранённую статистику.
- `race` и `admin` помечены «Всегда включён»: `disable` возвращает 400 `module_not_optional`.
- `client_bundle_changed` и `reconnect_required` всегда `false`: toggle не пересобирает клиентский zip.
- Отдельного `/preview` и одноразового `confirm_token` нет. UI показывает диалог подтверждения, backend заново читает манифест и проверяет зависимости и optional в момент записи.
- Журнал транзакции хранится в SQLite (`modules_recovery_status`, `modules_recovery_journal`), отдельного `module-toggle.json` нет.

Ниже — контракт и оставшиеся требования. Что ещё не сделано, помечено в тексте.

## Реестр и состояние

Канонический реестр и желаемые флаги хранить в `plugins/server/KunetskaEvents/modules.json`, включать в server resource. Отдельного манифеста в клиентском ZIP нет: версия клиента не подтверждена. Dashboard изменяет этот файл и рядом пишет `modules.runtime`. Lua при старте читает `modules.runtime`, а не JSON: манифест остаётся источником для панели и API. SQLite `dashboard/data/kunetska.db` хранит пресеты и аудит, но не дублирует актуальный enabled state. Bootstrap принудительно включает `core` и `race` и пропускает регистрацию/вызовы отключённых модулей; граф зависимостей проверяет панель при записи. Это не выгружает уже загруженный Lua-код: любое изменение серверного флага применяется только после полного рестарта.

Формат реестра:

```json
{
  "schema_version": 1,
  "bundle_version": "1.0.0",
  "modules": [{
    "id": "core", "name": "Ядро", "version": "1.0.0",
    "server": true, "client": true, "enabled": true,
    "requires": [], "optional": false,
    "restart_policy": "server_restart",
    "settings": {"events_enabled": true},
    "state_files": ["runtime/state.json", "runtime/events.ndjson"]
  }, {
    "id": "race", "name": "Заезды", "version": "1.0.0",
    "server": true, "client": true, "enabled": true,
    "requires": [{"id": "core", "version": ">=1.0.0,<2.0.0"}],
    "optional": false,
    "restart_policy": "server_restart_and_client_reconnect",
    "settings": {"finish_timeout": 30},
    "state_files": ["active_pool.txt", "finish_point.txt", "runtime/state.json"]
  }]
}
```

`id` стабилен; `server`/`client` показывают, на какой стороне bundle имеет capability; `enabled` — единственный флаг логической активации (кроме `core`, который принудительно включён). `requires` задаёт обязательные модули и диапазоны их версий; `optional` — допустимость отключения capability, а не необязательность проверки зависимостей. `settings` — сохраняемые конфигурационные значения/ключи, `state_files` — внешние данные, которые переключатель не удаляет. `bundle_version` относится к единственному клиентскому ZIP; SHA-256 считает bundle-панель отдельно, в манифесте его нет. Отдельных путей и архивов на модуль нет. Версии сравниваются встроенным ограниченным парсером; неизвестный синтаксис — ошибка, не best effort.

## API-контракт

`/api/mods` продолжает перечислять ZIP всего контента, `/api/server-plugins` — сторонние/общие плагины. Их legacy toggle перемещают файлы и не должны управлять KunetskaEvents capability-флагами. Реализованный слой — в `dashboard/p0_modules.py` (фасад `dashboard/p0_backend.py`), `/api/p0/modules`, с общей формой ошибок `{"success":false,"error":"...","code":"...","details":{}}`.

- `GET /api/p0/modules` — реестр, текущие флаги, revision и диагностика; всем ролям.
- `GET /api/p0/modules/<id>` — модуль, зависимости, зависимые модули.
- `POST /api/p0/modules/<id>/enable` и `/disable` — admin-only; тело не требуется. Зависимости, версии и optional проверяются в момент записи, молча ничего не включается.
- `POST /api/p0/modules/bulk` — admin-only, атомарно меняет один revision по списку ID.
- `GET/POST /api/p0/modules/presets` и `POST /api/p0/modules/presets/<name>/apply` — чтение пресетов, создание и применение; изменения admin-only. Пресет содержит желаемые флаги и проходит тот же preflight.
- `GET /api/p0/modules/health` — проверка реестра, графа зависимостей, runtime-проекции и незавершённой recovery-записи.

Пример ответа списка:

```json
{"success":true,"revision":"sha256:91ab…","pending_restart":false,"health":"ok","modules":[{"id":"race","name":"Заезды","version":"1.0.0","enabled":true,"server":true,"client":true,"health":"enabled","restart_policy":"server_restart_and_client_reconnect","requires":[{"id":"core","range":">=1.0.0,<2.0.0","state":"satisfied"}],"dependents":[]}]}
```

Проектная форма preview (в коде отдельного endpoint пока нет):

```json
{"success":true,"plan":{"target":"race","enabled":false,"config_revision":"sha256:91ab…","server_restart_required":true,"client_bundle_changed":false,"reconnect_required":false,"affected_dependents":[]},"confirm_token":"opaque-token"}
```

Bulk принимает `{"action":"disable","ids":["powerups"]}`. Успех: `{"success":true,"revision":"sha256:33ef…","changed":["powerups"],"pending_restart":true,"server_restart_required":true,"client_bundle_changed":false,"reconnect_required":false,"modules":[…]}`. Обязательная зависимость отсутствует — HTTP 409 `code:"dependency_missing"` с `module` и `required`; несовпадение version — 409 `code:"version_mismatch"` с `required`/`found`; цикл манифеста — 422 `code:"dependency_cycle"`, `details.path:["a","b","a"]`. Запрос disable зависимости, от которой зависят включённые модули, — 409 `code:"required_by_enabled"`, список `dependents`; UI предлагает отдельный bulk-план, не меняет их автоматически. Попытка отключить core — 400 `code:"core_required"`, отключить всегда включённый модуль — 400 `code:"module_not_optional"`.

## Dependency checks и транзакция

Перед изменением проверить JSON/schema, уникальные ID, наличие core, типы settings/flags, диапазоны версий, неизвестные зависимости и циклы (обход графа с путём ошибки). Рассчитать итоговый граф целиком: каждое включённое capability должно иметь включённые required-модули совместимой версии. Bootstrap читает готовую runtime-проекцию: отключённый модуль пропускается, `core` и `race` загружаются всегда.

Серверный и клиентский bundle должны иметь совместимые schema/API и release version. Меняется только один конфигурационный файл/набор ключей; никаких перемещений `Resources/Server`, `Server_Disabled`, `Resources/Client` или ZIP. Под lock повторно проверить revision, записать в SQLite журнал со статусом `prepared` (`settings.modules_recovery_status` и `modules_recovery_journal`), собрать новую конфигурацию в соседний временный файл, проверить JSON и граф, атомарно заменить через `os.replace`, рядом переписать `modules.runtime`, записать `clean` и audit. Bulk создаёт одну новую revision и одну замену файла, не серию промежуточных состояний. При ошибке вернуть предыдущий manifest/config и `modules.runtime` из сохранённой копии и отметить откат. Пресет использует ту же транзакцию.

Если процесс завершился между заменой и записью commit, при старте сверить journal, текущую revision и сохранённую предыдущую копию. Однозначно незавершённую транзакцию откатить к предыдущему manifest; если файл/хеши неоднозначны — ничего не перезаписывать, выставить `recovery_required`, заблокировать новые изменения до admin-проверки. Настройки и `state_files` не теряются.

Изменение server-side flags всегда требует полного рестарта BeamMP, чтобы bootstrap пересобрал регистрации callbacks и tick-поведение. Подключённый Lua runtime не выгружается. Переподключение/повторная загрузка клиентского архива требуется только когда меняется единственный client bundle или его конфигурация/версия, а не при чисто server-side toggle. Сейчас toggle не пересобирает zip, поэтому `client_bundle_changed` и `reconnect_required` всегда `false`. Если ZIP всё же меняется вручную или установщиком, его hash/version меняется целиком; старый архив у уже подключённого игрока не обновится автоматически. Так как точные версии архивов игроков сейчас неизвестны, UI показывает «версия клиента не подтверждена» вместо предположения о совпадении.

## Доступ, аудит и health

Чтение доступно admin/operator/viewer; enable/disable, bulk и применение/изменение preset — только `admin`, проверка на backend для каждого endpoint. Каждая попытка, включая отказ, commit и rollback, пишет audit (`module.enable`, `module.disable`, `module.bulk`, `module.preset.save`, `module.preset.apply`) с actor, IDs, исходной/новой revision, причиной и результатом. Не записывать значения секретных настроек.

Health состояния: `ok`, `enabled`, `disabled`, `pending_restart`, `degraded`, `manifest_error`, `recovery_required`. `pending_restart` имеет приоритет отображения над enabled/disabled, когда config уже изменён, но сервер ещё не перезапускался; желаемое состояние при этом остаётся в поле `enabled`. `degraded` — отключённая обязательная dependency или невалидные настройки; `version_mismatch` в состоянии зависимости — версия не попадает в диапазон `requires`. Битый/отсутствующий manifest закрывает toggle: API отвечает 503 `manifest_error`, health показывает причину и путь. Health возвращает конкретные ID, revision, найденную/ожидаемую версию и recovery-инструкцию.

## UI

Вкладка «Модули и плагины» есть в навигации `dashboard/templates/index.html`. Список модулей показывает имя/ID, server/client capability, версию, желаемый флаг, health и затрагиваемые настройки. Раскрытие показывает граф `requires`/`optional`, активных dependents и состояние bundle. Admin видит toggle, bulk, presets и карточку серверных плагинов; operator/viewer — read-only без карточки плагинов.

Реализовано: подтверждение через диалог, баннер «Ожидает перезапуска», чтение health и ошибок. Пока нет отдельного diff-предпросмотра и истории последнего изменения в карточке модуля. Client reconnect показывать только если изменён client bundle; сейчас toggle его не меняет. Для `degraded`, `version_mismatch`, `manifest_error`, `recovery_required` дать конкретную причину и следующий безопасный шаг; опасные toggles блокировать.

Сохранить существующий shell и `api()`/fetch, использовать карточки/таблицы и `dashboard/static/css/tokens.css` (`--rc-ok`, `--rc-warn`, `--rc-danger`, graphite surfaces), без новой палитры. Обеспечить клавиатурную доступность и узкий экран.

## Ошибки и совместимость

- Сервер работает: manifest atomically обновлён, но показывается `pending_restart`; не заявлять, что код уже выгружен/загружен.
- Отсутствует обязательная capability/неподдерживаемая версия: 409, никаких записей; показать граф зависимости и исправимый шаг.
- Ошибка записи/readonly filesystem: предыдущий manifest остаётся активным; вернуть 500 `write_failed`, записать audit.
- Повреждённый manifest: сохранить файлы/данные, health показывает `manifest_error`; toggle отвечают 503. Исправить JSON из резервной копии и повторить проверку.
- Аварийный обрыв: восстановить previous revision по journal, иначе `recovery_required`; ручное решение не должно автоматически менять Lua bundle.
- Клиентский ZIP: сейчас module health его версию и hash не сверяет, это делает карточка bundle отдельно. План — `degraded`/`version_mismatch` при несовпадении и запрет capability, требующей client support; восстанавливать штатный собранный ZIP целиком. Смешанные по-модульные client archives не поддерживаются.

Compatibility mode: существующая одиночная установка `Resources/Server/KunetskaEvents` + `Resources/Client/KunetskaEvents.zip` представляется как `core` и все известные модули enabled. Так и сделано: manifest с default-on flags лёг поверх прежнего поведения, `settings.txt`, `active_pool.txt`, `finish_point.txt`, `leaderboard.txt`, `runtime/state.json`, `runtime/events.ndjson`, `runtime/mission_stats.json` и SQLite история не тронуты. Откат возвращает прежний manifest/config; единственные BeamMP paths не меняются.

Физический split на отдельные BeamMP server resources/client zips — только будущая отдельная опция после стабильных contract tests и live BeamMP loading tests на целевой версии, включая порядок загрузки, пути, зависимости, клиентскую доставку и reconnect. Это не текущая архитектура и не prerequisite для логического разделения.

## Критерии приёмки и тесты

1. Legacy установка определяется как `core` + все модули enabled; существующие resource paths и единственный `KunetskaEvents.zip` не меняются.
2. Enable/disable меняет только manifest/settings через atomic replace; проверяются хеш/revision, права файла и неизменность истории/state files.
3. Зависимость отсутствует/отключена, версия не подходит, обнаружен цикл, отключаемый мод имеет enabled dependents, core выключается — точные 409/422/400; revision до/после идентична.
4. Bulk с ошибкой preflight не пишет ничего; ошибка атомарной записи оставляет прежнюю revision; аварийное завершение между prepared/commit восстанавливает предыдущий manifest или блокирует изменения как `recovery_required`.
5. Server-side toggle при запущенном BeamMP получает `pending_restart`; после рестарта health отражает применённые flags. Чисто серверное изменение не требует client redownload; смена bundle hash/version требует reconnect/redownload.
6. Отключённые flags пропускаются bootstrap, core остаётся включённым; контрактные тесты доказывают, что отключённая функция не регистрирует handlers и не нарушает старый wire contract.
7. Admin может менять; operator/viewer получают 403 на все mutation endpoints и 200 на чтение. Audit покрывает успех, отказ и rollback.
8. Повреждённый manifest, несовместимый bundle, path traversal в ID/settings ref, отсутствующая/непишущая директория и несогласованный recovery journal не приводят к потере данных; health показывает причину.
9. UI показывает граф зависимостей, подтверждение diff, ожидающий рестарт, bundle reconnect/redownload только при реальном изменении ZIP, все health-состояния и read-only роли; проверены клавиатура и мобильная ширина.
10. Автотесты контрактов сборки и manifest обязательны до любого решения о физическом split; загрузка ресурсов должна быть проверена отдельно на живом тестовом BeamMP, не на production-сервере.
