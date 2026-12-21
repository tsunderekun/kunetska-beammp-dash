# Track cache contract

Обновлено: 2026-12-22.

Расширяет `docs/contracts/p0.md` и `docs/contracts/race-formats.md`. Цель — не строить маршрут заново на каждом заезде: панель хранит библиотеку трасс в SQLite, сервер получает компактную проекцию в `Resources/Server/KunetskaEvents/runtime/`, клиент — готовый `.trk` через событие `ke_track`. Клиентская генерация остаётся fallback-ом и источником новых трасс.

Термины:

- **контекст карты** — `map_path` (путь из `ServerConfig.toml`), `map_fp`, `map_sig`, `algo_version`;
- **корзина** — `(map_path, map_fp, map_sig, algo_version, format, surface)`. Трассы из разных корзин никогда не склеиваются;
- **алгоритм** — `algo_version = ke-route-v1`. Трассы с другим `algo_version` не используются и не сравниваются.

## SQLite

Таблицы создаются идемпотентно в `dashboard/p0_backend.py::_init_db` (`dashboard/track_library.py::TRACK_SCHEMA_SQL`). База — `dashboard/data/kunetska.db`.

```sql
CREATE TABLE IF NOT EXISTS tracks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  map_path TEXT NOT NULL,
  map_fp TEXT NOT NULL DEFAULT '',
  map_sig TEXT NOT NULL DEFAULT '',
  algo_version TEXT NOT NULL DEFAULT 'ke-route-v1',
  format TEXT NOT NULL,
  surface TEXT NOT NULL DEFAULT 'asphalt',
  name TEXT NOT NULL DEFAULT '',
  finish_x REAL NOT NULL DEFAULT 0,
  finish_y REAL NOT NULL DEFAULT 0,
  finish_z REAL NOT NULL DEFAULT 0,
  start_x REAL NOT NULL DEFAULT 0,
  start_y REAL NOT NULL DEFAULT 0,
  start_z REAL NOT NULL DEFAULT 0,
  radius REAL NOT NULL DEFAULT 15,
  length REAL NOT NULL DEFAULT 0,
  route TEXT NOT NULL,              -- JSON [[x,y,z], ...], ровный ресемплинг ~8 м
  checkpoints TEXT NOT NULL DEFAULT '[]', -- JSON [[route_index,x,y,z], ...]
  route_hash TEXT NOT NULL,
  favorite INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  source TEXT NOT NULL DEFAULT 'pending', -- pending | manual | import | client
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  last_used_at INTEGER,
  times_used INTEGER NOT NULL DEFAULT 0,
  seen_count INTEGER NOT NULL DEFAULT 1,
  race_id TEXT NOT NULL DEFAULT '',
  client_build TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS track_seen (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  track_id INTEGER NOT NULL,
  race_id TEXT NOT NULL DEFAULT '',
  map_path TEXT NOT NULL DEFAULT '',
  map_fp TEXT NOT NULL DEFAULT '',
  map_sig TEXT NOT NULL DEFAULT '',
  alias_track_id INTEGER,            -- похожая, но не дубль трасса
  similarity REAL,
  reversed INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT '',
  seen_at INTEGER NOT NULL
);
```

`format` — `sprint`, `rally`, `drag`, `ring`, `heat_final`. `derby` трассу не кэширует.
`surface` — `asphalt`, `gravel`, `mixed`, `dirt`, `snow`. Для `rally` клиент/сервер пишет `gravel` или `asphalt` (как `ke_rally_surface`).

`map_fp` и `map_sig` — 16 hex-символов (SHA-256 префикс), их считает панель и публикует в `current_map.txt`:

- `map_fp`: для стоковой карты — `sha256("ke-map-v1\0<map_path>\0stock\0")[:16]`; для модовой карты — `sha256("ke-map-v1\0<map_path>\0mod\0<sha256 zip-архива карты>")[:16]`;
- `map_sig`: `sha256("ke-mods-v1\0" + строки "<имя.zip>:<size>:<mtime_ns>", отсортированные по имени)[:16]` по активным `Resources/Client/*.zip`. Смена набора/файла мода меняет подпись и изолирует старые трассы.

## Формат `.trk` v1

Простой построчный UTF-8 текст, LF, без JSON. Поля разделяются `|`; в строковых полях запрещены `|`, `~`, переводы строк и управляющие символы. Координаты и длина — конечные числа, координаты в метрах с 2 знаками. Файл пишется атомарно (временный файл + rename).

```text
KETRK|1
ID|<int, 0 для новой/ожидающей>|
RACE_ID|<[A-Za-z0-9_.-]{0,64}>|
MAP_PATH|/levels/utah/info.json|
MAP_FP|<hex 8..64>|
MAP_SIG|<hex 8..64>|
ALGO|ke-route-v1|
FORMAT|sprint|rally|drag|ring|heat_final|
SURFACE|asphalt|gravel|mixed|dirt|snow|
NAME|<до 80 символов, может быть пустым>|
FINISH|x|y|z|
START|x|y|z|
RADIUS|<2..150, по умолчанию 15>|
LENGTH|<длина полилинии, м, >0>|
CLIENT_BUILD|<до 80 символов, может быть пустым>|
P|x|y|z
P|x|y|z
...
CP|<route_index>|x|y|z
...
END
```

Правила:

- первая строка строго `KETRK|1`, последняя значимая строка строго `END`; пустые строки и `#`-комментарии игнорируются;
- неизвестные `KEY|value` в шапке игнорируются (совместимость в пределах v1), неизвестные типы строк — ошибка;
- `P` — 2..2000 точек маршрута в порядке движения; для `ring` маршрут замкнутый (последняя точка не обязана совпадать с первой); consecutive-дубли удаляются, затем полилиния ресемплится с шагом около 8 м (не более 2000 точек);
- `CP` — 0..64 чекпоинта, `route_index` — 0-based индекс ближайшей точки ресемплированного маршрута (панель пересчитывает его при ingest); направление чекпоинта не хранится и берётся из маршрута;
- `FINISH` и `START` обязательны; для `ring` они совпадают (старт = финиш);
- `LENGTH` обязателен для v1 и должен совпадать с длиной `P` в пределах `max(50 м, 15%)`, иначе файл отклоняется; панель пересчитывает длину после ресемплинга;
- лимиты: файл ≤ 512 КиБ, `P` 2..2000, `CP` 0..64, длина маршрута в допустимом диапазоне формата (`drag` 50..2000 м, `ring` 100..20000 м, `rally` 100..50000 м, `sprint`/`heat_final` 50..30000 м);
- `RADIUS` 2..150; координаты по модулю ≤ 1 000 000 м; `MAP_PATH` соответствует `/levels/<имя>/info.json`.

## Файлы проекции в runtime

Каталог: `Resources/Server/KunetskaEvents/runtime/` (на не-Linux fallback — `/tmp/kunetska_events_runtime`; на сервере это тот же приватный runtime, что и `state.json`).

### `current_map.txt`

Одна строка, поля через `|`:

```text
<map_path>|<map_fp>|<map_sig>|<algo>|<name>
```

Пример: `/levels/utah/info.json|7f3a1b2c4d5e6f70|9a8b7c6d5e4f3a21|ke-route-v1|Utah`.
Пустой `map_path` (`||||`) или отсутствующий файл означают «контекст карты неизвестен»: библиотеку использовать нельзя, клиент строит трассу сам. Файл пишет панель атомарно при старте, смене карты (включая голосование в игре), изменении списка/файлов модов и при сохранении настроек трасс.

### `tracks_index.txt`

Индекс для текущей карты и текущего контекста (старые `map_fp`/`map_sig` не попадают):

```text
INDEX|1|<algo>|<map_fp>|<map_sig>
T|<id>|<format>|<surface>|<length>|<favorite 0/1>|<enabled 0/1>|<times_used>|<last_used_epoch>|<name>
...
```

- первая строка — заголовок `INDEX|1`; сервер сверяет `algo`/`map_fp`/`map_sig` с `current_map.txt`; при несовпадении или отсутствии файла индекс считается пустым;
- `T`-строки отсортированы: `favorite` первыми, затем по формату, свежести использования и id;
- сервер выбирает только `enabled=1` (и только из строк с нужным `format`/`surface`); сервер помнит кольцо последних 4 использованных id (обновляется при выборе/старте заезда) и исключает их, пока есть другие кандидаты; если все кандидаты недавние — выбирается самый давний. `favorite=1` имеет приоритет только среди не-recent трасс, для `random` вес favorite не перебивает ротацию. Это работает даже если панель ещё не обновила `last_used_at` в индексе: две трассы чередуются.
- лимит `tracks_max` (по умолчанию 100, диапазон 10..500) действует на каждый формат в пределах текущей карты. Строки с `favorite=1` и `source=manual` сохраняются всегда; если их больше лимита, индекс может превысить лимит только на их количество. Остальные вытесняются по давности использования/числу использований;
- `last_used_epoch` — unix seconds, `0` если трасса ещё не выбиралась.

### `tracks/<id>.trk`

Каноническая копия трассы в формате `.trk` v1 с `ID|<id>`. Пишется атомарно. Устаревшие `.trk` удаляются после замены `tracks_index.txt`.

### `track_pending/<race_id>.trk`

Входящая очередь от сервера: новый маршрут от клиента (`ke_track_submit`) или fallback-генерация. Имя файла — безопасный `race_id` (или иной `[A-Za-z0-9_.-]{1,64}`), расширение `.trk`. Сервер пишет файл атомарно (tmp + rename), панель забирает его (rename в `.processing`), валидирует, добавляет/дедуплицирует и удаляет. Битый/невалидный файл переименовывается в `<имя>.trk.bad` и не блокирует watcher. При ingest серверные `MAP_PATH`/`MAP_FP`/`MAP_SIG`/`ALGO` должны соответствовать `current_map.txt`.

### `track_used.txt`

Необязательный отчёт сервера о выборе трассы из библиотеки (одна строка, атомарно):

```text
<track_id>|<race_id>|<epoch_seconds>
```

Панель забирает файл (rename в `.processing`), обновляет `last_used_at`, `times_used += 1`, `race_id` и пишет `track_seen` с `source=used`, затем удаляет файл.

## Режимы `tracks_mode`

Настройки лежат в `pool_config.json` и дублируются в `Resources/Server/KunetskaEvents/settings.txt`:

```text
tracks_mode=prefer_library
tracks_max=100
tracks_dedupe=1
```

- `off` — кэш не используется: сервер не шлёт `ke_track`, клиент строит маршрут как раньше и не отправляет `ke_track_submit`. Панель продолжает хранить библиотеку и ingest pending-файлы.
- `prefer_library` (по умолчанию) — сервер ищет подходящую `enabled=1` трассу нужного формата/покрытия в `tracks_index.txt`, исключая недавние id при наличии альтернатив, и отправляет её через `ke_track` до `ke_prepare`; если трассы нет, сервер шлёт заголовок-контекст `parts=0`, клиент строит сам и после сборки отправляет `ke_track_submit` (пополнение библиотеки).
- `collect` — сервер не отправляет саму трассу (только заголовок-контекст `parts=0` с `race_id`); клиент всегда строит маршрут сам и отправляет `ke_track_submit`; панель добавляет новые и обновляет `seen_count` у дублей.
- `random` — сервер выбирает случайную `enabled=1` трассу нужного формата/покрытия из индекса, исключая недавние id, пока есть другие кандидаты (favorite не обязателен, но при прочих равных предпочтительнее среди не-recent); при отсутствии подходящей работает как `prefer_library` (клиент строит и отправляет).

`tracks_dedupe=0` отключает склейку: каждый присланный маршрут сохраняется новой записью, `track_seen` всё равно заполняется ближайшим похожим `alias_track_id`.

## Генерация и avoid-список

Когда сервер запрашивает у клиента случайный финиш или старт (режим `collect` и fallback в `prefer_library`/`random`), он передаёт список уже использованных точек текущей карты/формата/покрытия, чтобы генерация не повторяла почти ту же трассу. В режиме `off` поле avoid не отправляется; для `/randomfinish` без запуска заезда, дуэлей и дерби прежний формат сохраняется.

Необязательные поля payload:

```text
ke_pick_random_finish:  <mode>|<min>|<max>|avoid=x1:y1;x2:y2;...
ke_pick_random_start:   <x>|<y>|<z>|<min>|<max>|avoid=x1:y1;x2:y2;...
```

- Старые payload без четвёртого/шестого поля работают как раньше.
- Сервер собирает avoid из `enabled=1` строк `tracks_index.txt` нужного `format` (для `rally` — совпадающего `surface`), читает `tracks/<id>.trk` через `KE_TRACK.parse` и берёт `FINISH` для пикера финиша и `START` для пикера старта; до 32 уникальных точек (дубли ближе 25 м отбрасываются). Дополнительно в памяти сервера до ингеста панелью хранятся последние принятые `ke_track_submit` (12 записей: finish/start/format/surface/контекст); при смене карты или контекста (`map_path`/`map_fp`/`map_sig`/`algo`) этот список очищается.
- Список avoid сохраняется в `pending_random_race`/`pending_start_race` и повторяется в ретраях по таймауту с тем же содержимым.
- Клиент парсит avoid как горизонтальные точки. Перед ранжированием прямых/POI он отбрасывает кандидатов ближе 180 м к avoid для финиша и ближе 250 м для старта. Если после фильтра пусто, пробуются меньшие радиусы (1/2 и 1/4), затем остаются самые удалённые от avoid кандидаты — пустой ответ не возвращается. Straight-ranking, выбор покрытия и POI-fallback сохраняются.

## Дедупликация

Сравнение идёт только внутри одной корзины.

Открытые форматы (`sprint`, `rally`, `drag`, `heat_final`):

- старт и финиш совпадают в пределах 25 м (прямо или зеркально: `start↔finish` и `finish↔start`);
- длины отличаются не больше чем на `max(25 м, 4% от большей длины)`;
- симметричное расстояние точек одной полилинии до другой: `p95 <= 12 м` и `max <= 25 м` (берётся максимум из двух направлений).

Кольцо (`ring`):

- длина ±3% от большей;
- замкнутая полилиния ресемплится в 128 точек; перебираются все циклические сдвиги и оба направления; лучшее выравнивание выбирается по минимуму RMS;
- симметричное расстояние до полилинии: `p95 <= 15 м` и `max <= 30 м`; дополнительная проверка порядка обхода: выровненное расстояние `p95 <= 15 м + 0.75×Δдлины` и `max <= 30 м + 0.75×Δдлины` (отсекает разные порядки объезда перекрёстка);
- старт/финиш не участвуют в сравнении.

При дубле: `seen_count += 1`, `updated_at`, запись в `track_seen(track_id=существующий, reversed=..., similarity=...)`, возвращается существующий `id`. Похожие, но не прошедшие порог трассы не склеиваются; ближайшая из них пишется в `track_seen.alias_track_id` новой записи. `similarity = clamp(1 - p95 / (2 × порог p95), 0..1)`.

## Протокол `ke_track` / `ke_track_submit`
События BeamMP несут одну строку. Строки `.trk` внутри чанков соединяются разделителем `~` (в полях `.trk` символ `~` запрещён). Лимит одного чанка — 16 КиБ текста, всего до 64 чанков (512 КиБ). `race_id` — `[A-Za-z0-9_.-]{1,64}`; `track_id` — целое ≥ 0 (0 для новой трассы). `crc32` — IEEE CRC-32 (hex 8) от канонического текста `.trk` с LF и завершающим LF; клиент/сервер обязаны проверять CRC и число чанков.

### Сервер → клиент: `ke_track`

В режимах `prefer_library`/`random` сервер до `ke_prepare` (или вместе с подготовкой, но раньше `ke_prepare`) отправляет всем участникам:

1. Заголовок:
   `H|<race_id>|<track_id>|<format>|<surface>|<algo>|<parts>|<crc32>|<bytes>`
2. Затем `parts` событий (порядок `idx` 0..parts-1):
   `C|<race_id>|<idx>|<lines>`
   где `<lines>` — строки `.trk` (включая `KETRK|1` … `END`), склеенные через `~`. Каждый чанк содержит целые строки; клиент соединяет чанки через `~` и парсит полученный текст.

Если подходящей трассы нет (fallback в `prefer_library`/`random`) или включён режим `collect`, сервер вместо трассы шлёт только заголовок-контекст без чанков:
`H|<race_id>|0|<format>|<surface>|ke-route-v1|0|00000000|0` (`parts=0`, `bytes=0`).
Он сообщает клиенту `race_id` для `ke_track_submit` и сбрасывает кэш предыдущего заезда; `C`-чанки за ним не следуют. В режиме `off` сервер не отправляет `ke_track` вообще.

Клиент собирает чанки по `race_id`, проверяет `parts`, размер и `crc32`, парсит `.trk` v1 и использует `P`/`CP`/`START`/`FINISH`/`RADIUS`/`LENGTH` вместо локальной генерации. Перед применением клиент сверяет `map_path` с текущей миссией, `algo`, `format`, `surface` (для `rally` — с `ke_rally_surface`), `RADIUS` и `START`/`FINISH` из `ke_prepare`; `map_fp`/`map_sig` на клиенте не вычисляются и гарантируются проекцией сервера. Если `ke_track` не пришёл за 2 секунды до `ke_prepare`/`ke_countdown`, пришёл битым/неполным, `format`/`surface` не совпадают, алгоритм неизвестен или не сошлись координаты — клиент молча сбрасывает кэш и строит маршрут локально как раньше (fallback). Сервер при выборе трассы из индекса пишет `track_used.txt` (`<track_id>|<race_id>|<now>`); в `heat_final` финал переиспользует трассу отбора (в том числе принятую через `ke_track_submit`) с новым `race_id` и получает `ke_track` перед своим `ke_prepare`. Внутренний `RACE_ID` канонического `.trk` из библиотеки может отличаться от `H.race_id`: клиент собирает и сопоставляет трассу по `H.race_id`, а `ke_prepare` — по координатам/формату/покрытию.

### Клиент → сервер: `ke_track_submit`

В режиме `collect` (всегда после локальной генерации), а также в `prefer_library`/`random` после успешного fallback-построения (или если клиент построил трассу сам из-за ошибки библиотеки) клиент отправляет серверу:

1. `H|<race_id>|<parts>|<crc32>|<bytes>`
2. `parts` событий `C|<race_id>|<idx>|<lines>` с полным `.trk` v1 (в шапке клиент может не заполнять `ID`, `MAP_PATH`, `MAP_FP`, `MAP_SIG`, `ALGO` — сервер подставит их сам; допустимы пустые значения или валидные hex-плейсхолдеры вроде `00000000`, `RACE_ID`/`ALGO` сервер тоже перезаписывает).

Сервер проверяет `race_id` (совпадает с активным заездом/этапом, отправитель — участник, фаза `countdown`/`racing`), CRC, лимиты, число чанков, формат/покрытие заезда, и после сборки атомарно пишет `runtime/track_pending/<race_id>.trk`, подставив в шапку `ID|0`, `RACE_ID`, `MAP_PATH`, `MAP_FP`, `MAP_SIG`, `ALGO` из `current_map.txt`. Сборка одного `race_id` принимается один раз (повторные и чужие `H`/`C` игнорируются), незавершённая сборка сбрасывается через ~10 с. Если `current_map.txt` отсутствует/невалиден или `tracks_mode=off`, сервер не пишет pending. Клиент не ждёт ответа; повторная отправка в одном заезде не нужна.

## Dashboard API и RBAC

Все маршруты требуют сессию панели (существующий `dashboard_guard`).

| Метод | Путь | Роль | Назначение |
|---|---|---|---|
| GET | `/api/events/tracks?map=current\|all\|<path>&format=&surface=&enabled=&favorite=` | viewer+ | список трасс (по умолчанию текущий контекст карты: `map_path`+`map_fp`+`map_sig`+`algo`), `stats`, `mode`, `max`, `dedupe`, `pending` |
| GET | `/api/events/tracks/<id>` | viewer+ | одна трасса с `route`/`checkpoints` |
| POST | `/api/events/tracks/<id>/favorite` | operator+ | `{favorite: bool}` (или toggle без поля) |
| POST | `/api/events/tracks/<id>/enabled` | operator+ | `{enabled: bool}` |
| DELETE | `/api/events/tracks/<id>` | operator+ | удалить трассу и её `track_seen` |
| POST | `/api/events/tracks/ingest` | operator+ | ручной ingest `track_pending/` и `track_used.txt` |
| POST | `/api/events/tracks/purge` | admin | `{scope: "map"\|"all", map?}` — очистка трасс карты/всех |

Мутации пишут аудит (`tracks.favorite`, `tracks.enabled`, `tracks.delete`, `tracks.ingest`, `tracks.purge`) и пересобирают runtime-проекцию. Настройки `tracks_mode`/`tracks_max`/`tracks_dedupe` сохраняются существующим `POST /api/events/pool` (поля необязательные, отсутствующие сохраняют текущее значение) и попадают в `GET /api/events/pool` (топ-уровневые поля) и `settings.txt`.

## Что остаётся Lua-агенту

Сервер (`plugins/server/KunetskaEvents/main.lua`):

- читать `tracks_mode`, `tracks_max`, `tracks_dedupe` из `settings.txt`;
- читать `runtime/current_map.txt`, `runtime/tracks_index.txt`, `runtime/tracks/<id>.trk`; проверять `INDEX` и выбирать `enabled=1` по формату/покрытию согласно `tracks_mode`;
- отправлять `ke_track` участникам до `ke_prepare` и писать `runtime/track_used.txt` при выборе из библиотеки;
- принимать `ke_track_submit` (сборка по `race_id`, CRC, лимиты, таймаут), подставлять контекст карты из `current_map.txt` и атомарно писать `runtime/track_pending/<race_id>.trk` при `tracks_mode != off`;
- при отсутствии/ошибке библиотеки не блокировать заезд: клиент получает fallback.

Клиент (`plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua`):

- принимать `ke_track` (`H`/`C` чанки), собирать `.trk` v1, проверять CRC/лимиты, кэшировать в памяти на время заезда;
- применять `P`/`CP`/`START`/`FINISH`/`RADIUS`/`LENGTH` в `onPrepare`/`buildRoutePath`/`M._buildRingRoute`/`M._placeCheckpoints` вместо локальной генерации;
- при таймауте/ошибке/несовпадении формата падать в существующую локальную генерацию;
- в `collect` (и в fallback в `prefer_library`/`random`) формировать `.trk` v1 из построенного маршрута/чекпоинтов и отправлять `ke_track_submit` чанками;
- не менять формат `ke_prepare`/`ke_countdown`/`ke_cp_*`; кэш трасс — отдельное событие.
