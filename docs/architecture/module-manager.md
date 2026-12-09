# Архитектура менеджера модулей KunetskaEvents

Статус: проектирование dashboard-управления по модели B из `docs/architecture/modules.md`. В BeamMP остаются один ресурс `Resources/Server/KunetskaEvents` и один клиентский архив `Resources/Client/KunetskaEvents.zip`. Модули — логические capability-флаги внутри детерминированно собранного bundle, не отдельные BeamMP-ресурсы. Hot-loading нет.

## Реестр и состояние

Канонический реестр и желаемые флаги хранить в `plugins/server/KunetskaEvents/modules.json`, включать в server resource и клиентский ZIP. Dashboard изменяет этот файл и связанные с ним настройки; SQLite `dashboard/data/kunetska.db` хранит пресеты и аудит, но не дублирует актуальный enabled state. Runtime/bootstrap читает реестр при старте, всегда включает `core`, проверяет зависимости и пропускает регистрацию/вызовы отключённых модулей. Это не выгружает уже загруженный Lua-код: любое изменение серверного флага применяется только после полного рестарта.

Формат реестра:

```json
{
  "schema_version": 1,
  "bundle_version": "1.2.0",
  "modules": [{
    "id": "core", "name": "Ядро", "version": "1.2.0",
    "server": true, "client": true, "enabled": true,
    "requires": [], "optional": false,
    "restart_policy": "server_restart",
    "settings": {"events_enabled": true},
    "state_files": ["/tmp/kunetska_events_state.json", "/tmp/kunetska_events.ndjson"]
  }, {
    "id": "race", "name": "Заезды", "version": "1.2.0",
    "server": true, "client": true, "enabled": true,
    "requires": [{"id": "core", "version": ">=1.0.0,<2.0.0"}],
    "optional": true,
    "restart_policy": "server_restart_and_client_reconnect",
    "settings": {"finish_timeout": 30}, "state_files": []
  }]
}
```

`id` стабилен; `server`/`client` показывают, на какой стороне bundle имеет capability; `enabled` — единственный флаг логической активации (кроме `core`, который принудительно включён). `requires` задаёт обязательные модули и диапазоны их версий; `optional` — допустимость отключения capability, а не необязательность проверки зависимостей. `settings` — сохраняемые конфигурационные значения/ключи, `state_files` — внешние данные, которые переключатель не удаляет. `bundle_version` и SHA-256 относятся к единственному клиентскому ZIP; отдельных путей и архивов на модуль нет. Версии сравниваются встроенным ограниченным парсером; неизвестный синтаксис — ошибка, не best effort.

## API-контракт

`/api/mods` продолжает перечислять ZIP всего контента, `/api/server-plugins` — сторонние/общие плагины. Их legacy toggle перемещают файлы и не должны управлять KunetskaEvents capability-флагами. Новый слой — в `dashboard/p0_backend.py`, `/api/p0/modules`, с общей формой ошибок `{"success":false,"error":"...","code":"...","details":{}}`.

- `GET /api/p0/modules` — реестр, текущие флаги и диагностика; всем ролям.
- `GET /api/p0/modules/<id>` — модуль, зависимости, зависимые модули, план изменения.
- `POST /api/p0/modules/<id>/enable` и `/disable` — admin-only; тело `{"confirm_token":"..."}`. Preview содержит diff конфигурации и одноразовый токен, привязанный к revision/hash текущего файла. Подтверждение опциональной dependency не включается молча.
- `POST /api/p0/modules/bulk` — admin-only, атомарно меняет один revision по списку ID.
- `GET/POST /api/p0/modules/presets` и `POST /api/p0/modules/presets/<name>/apply` — чтение пресетов, создание и применение; изменения admin-only. Пресет содержит желаемые флаги, но проходит тот же preflight.
- `GET /api/p0/modules/health` — проверка реестра, bundle, графа зависимостей, согласованности server/client версий и незавершённой recovery-записи.

Пример ответа списка:

```json
{"success":true,"bundle":{"version":"1.2.0","sha256":"abc…","client_archive":"KunetskaEvents.zip"},"revision":"sha256:91ab…","modules":[{"id":"race","name":"Заезды","version":"1.2.0","enabled":true,"server":true,"client":true,"health":"enabled","restart_policy":"server_restart_and_client_reconnect","requires":[{"id":"core","range":">=1.0.0,<2.0.0","state":"satisfied"}],"dependents":[]}]}
```

Preview плана `POST /api/p0/modules/race/disable/preview`:

```json
{"success":true,"plan":{"target":"race","enabled":false,"config_revision":"sha256:91ab…","server_restart_required":true,"client_bundle_changed":false,"reconnect_required":false,"affected_dependents":[]},"confirm_token":"opaque-token"}
```

Bulk принимает `{"action":"disable","ids":["race","powerups"],"confirm_token":"opaque-token"}`. Успех: `{"success":true,"transaction":"tx-…","revision":"sha256:33ef…","changed":["race","powerups"],"server_restart_required":true,"client_bundle_changed":false,"reconnect_required":false}`. Обязательная зависимость отсутствует — HTTP 409 `code:"dependency_missing"` с `module` и `required`; несовпадение version — 409 `code:"version_mismatch"` с `required`/`found`; цикл манифеста — 422 `code:"dependency_cycle"`, `details.path:["a","b","a"]`. Запрос disable зависимости, от которой зависят включённые модули, — 409 `code:"required_by_enabled"`, список `dependents`; UI предлагает отдельный явно подтверждённый bulk-план, не меняет их автоматически. Попытка отключить core — 400 `code:"core_required"`.

## Dependency checks и транзакция

Перед изменением проверить JSON/schema, уникальные ID, наличие core, типы settings/flags, диапазоны версий, неизвестные зависимости и циклы (обход графа с путём ошибки). Рассчитать итоговый граф целиком: каждое включённое capability должно иметь включённые required-модули совместимой версии. Bootstrap использует тот же контракт: отключённый модуль пропускается, core всегда загружается.

Серверный и клиентский bundle должны иметь совместимые schema/API и release version. Меняется только один конфигурационный файл/набор ключей; никаких перемещений `Resources/Server`, `Server_Disabled`, `Resources/Client` или ZIP. Под lock повторно проверить revision, создать `dashboard/data/module-toggle.json` со статусом `prepared`, собрать новую конфигурацию в соседний временный файл, проверить JSON и граф, атомарно заменить через `os.replace`, записать `committed` и audit. Bulk создаёт одну новую revision и одну замену файла, не серию промежуточных состояний. При ошибке вернуть предыдущий manifest/config из сохранённой копии и отметить `rolled_back`. Пресет использует ту же транзакцию.

Если процесс завершился между заменой и записью commit, при старте сверить journal, текущую revision и сохранённую предыдущую копию. Однозначно незавершённую транзакцию откатить к предыдущему manifest; если файл/хеши неоднозначны — ничего не перезаписывать, выставить `recovery_required`, заблокировать новые изменения до admin-проверки. Настройки и `state_files` не теряются.

Изменение server-side flags всегда требует полного рестарта BeamMP, чтобы bootstrap пересобрал регистрации callbacks и tick-поведение. Подключённый Lua runtime не выгружается. Переподключение/повторная загрузка клиентского архива требуется только когда меняется единственный client bundle или его конфигурация/версия, а не при чисто server-side toggle. При изменении ZIP его hash/version меняется целиком; старый архив у уже подключённого игрока не обновится автоматически. Так как точные версии архивов игроков сейчас неизвестны, UI показывает «версия клиента не подтверждена» вместо предположения о совпадении.

## Доступ, аудит и health

Чтение доступно admin/operator/viewer; enable/disable, bulk и применение/изменение preset — только `admin`, проверка на backend для каждого endpoint. Каждая попытка, включая отказ, commit и rollback, пишет audit (`module.enable`, `module.disable`, `module.bulk`, `module.preset.apply`) с actor, IDs, transaction, исходной/новой revision, причиной и результатом. Не записывать значения секретных настроек.

Health состояния: `enabled`, `disabled`, `pending_restart`, `degraded`, `version_mismatch`, `manifest_error`, `recovery_required`. `pending_restart` имеет приоритет отображения над enabled/disabled, когда config уже изменён, но сервер ещё не перезапускался; желаемое состояние при этом остаётся в поле `enabled`. `degraded` — отсутствующая capability в bundle, обязательная отключённая dependency или невалидные настройки; `version_mismatch` — разная несовместимая server/client bundle версия. Битый/отсутствующий manifest даёт read-only режим и закрывает все toggle. Health возвращает конкретные ID, revision, найденную/ожидаемую версию и recovery-инструкцию.

## UI

Добавить вкладку «Модули KunetskaEvents» в существующую навигацию `dashboard/templates/index.html`. Список показывает имя/ID, server/client capability, версию, желаемый флаг, health и затрагиваемые настройки. Раскрытие показывает граф `requires`/`optional`, активных dependents, общий `KunetskaEvents.zip` version/hash и историю последнего изменения. Admin видит toggle, bulk и presets; operator/viewer — read-only.

Перед подтверждением показать diff флагов/settings, блокирующие зависимости, требуемый server restart и меняется ли общий client bundle (тогда сообщить про reconnect/redownload). После commit, пока сервер работает на прежней конфигурации, показать баннер «Ожидает перезапуска» и отдельное действие рестарта. Client reconnect показывать только если изменён client bundle. Для `degraded`, `version_mismatch`, `manifest_error`, `recovery_required` дать конкретную причину и следующий безопасный шаг; опасные toggles блокировать.

Сохранить существующий shell и `api()`/fetch, использовать карточки/таблицы и `dashboard/static/css/tokens.css` (`--rc-ok`, `--rc-warn`, `--rc-danger`, graphite surfaces), без новой палитры. Обеспечить клавиатурную доступность и узкий экран.

## Ошибки и совместимость

- Сервер работает: manifest atomically обновлён, но показывается `pending_restart`; не заявлять, что код уже выгружен/загружен.
- Отсутствует обязательная capability/неподдерживаемая версия: 409, никаких записей; показать граф зависимости и исправимый шаг.
- Ошибка записи/readonly filesystem: предыдущий manifest остаётся активным; вернуть 500 `write_failed`, записать audit.
- Повреждённый manifest: сохранить файлы/данные, только health/read-only; исправить JSON из резервной копии и повторить проверку.
- Аварийный обрыв: восстановить previous revision по journal, иначе `recovery_required`; ручное решение не должно автоматически менять Lua bundle.
- Клиентский ZIP отсутствует/не соответствует `bundle_version`/hash: `degraded` или `version_mismatch`, не включать capability, требующую client support; восстановить штатный собранный ZIP целиком. Смешанные по-модульные client archives не поддерживаются.

Compatibility mode: существующая одиночная установка `Resources/Server/KunetskaEvents` + `Resources/Client/KunetskaEvents.zip` представляется как `core` и все известные модули enabled. Сначала только read-only обнаружение; сохранить `settings.txt`, `active_pool.txt`, `finish_point.txt`, `fun_settings.txt`, `radars.txt`, `leaderboard.txt`, `/tmp/kunetska_events_state.json`, `/tmp/kunetska_events.ndjson` и SQLite историю. Затем поставить manifest с default-on flags, сравнить его с legacy поведением и только после резервного копирования включить admin toggles. Откат возвращает прежний manifest/config; единственные BeamMP paths не меняются.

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
