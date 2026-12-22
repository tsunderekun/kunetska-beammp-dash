# Track cache contract

Обновлено: 2026-12-22.

Расширяет `docs/contracts/p0.md` и `docs/contracts/race-formats.md`. Цель — не строить маршрут заново на каждом заезде: панель хранит библиотеку трасс в SQLite, сервер получает компактную проекцию в `Resources/Server/KunetskaEvents/runtime/`, клиент — готовый `.trk` через событие `ke_track`. Клиентская генерация остаётся fallback-ом и источником новых трасс.

Термины:

- **контекст карты** — `map_path` (путь из `ServerConfig.toml`), `map_fp`, `map_sig`, `algo_version`;
- **корзина дедупликации** — `(map_path, map_fp, map_sig, algo_version, format, surface)`. Трассы из разных корзин никогда не склеиваются;
- **бакет лимита** — `format`, а для `rally` ещё и `surface` (`gravel` / `asphalt`): у ралли отдельные лимиты на гравий и асфальт, у остальных форматов один бакет на формат. Лимит всегда считается в пределах контекста текущей карты (`map_path` + `map_fp` + `map_sig` + `algo_version`) и бакета;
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
  name TEXT NOT NULL DEFAULT '',        -- отображаемое имя, см. ниже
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

`name` — человеческое имя трассы (до 80 символов, без `|`/`~`/управляющих). Если в `.trk` (`NAME|...`) или в `add_track` имя не задано, панель генерирует Jitsi-style `Adjective Noun` в автомобильной тематике (английские прилагательное и существительное, например `Midnight Apex`, `Rusty Piston`, `Chrome Drift`), уникальное в пределах таблицы без учёта регистра; при коллизии берётся другой вариант, после 64 попыток — числовой суффикс ` 2`, ` 3`, … Заданное имя сохраняется, дедупликация существующую трассу не переименовывает. Старые строки с пустым `name` добираются в `ensure_schema` (`backfill_track_names`); при следующем старте панели имена получат все трассы без ручной миграции. Имя попадает в `NAME|` файла `.trk` и в 10-е поле `T|...`; в проекции пустое имя тоже заменяется сгенерированным. Сервер использует имя как `label` финиша (`state.finish.label`), поэтому оно видно в событиях и истории заездов.

`map_fp` и `map_sig` — 16 hex-символов (SHA-256 префикс), их считает панель и публикует в `current_map.txt`:

- `map_fp`: для стоковой карты — `sha256("ke-map-v1\0<map_path>\0stock\0")[:16]`; для модовой карты — `sha256("ke-map-v1\0<map_path>\0mod\0<sha256 zip-архива карты>")[:16]`;
- `map_sig`: `sha256("ke-mapmods-v1\0" + строки "<имя.zip>:<size>:<mtime_ns>", отсортированные по имени)[:16]` только по активным `Resources/Client/*.zip`, которые содержат файлы `levels/` (модовые карты). Смена такого мода меняет подпись и изолирует старые трассы. Наши клиентские архивы `Kunetska*` (HUD, музыка, зимние конфиги) и обычные моды машин в подпись не входят, поэтому обновление `KunetskaEvents.zip` не скрывает библиотеку трасс.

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
NAME|<до 80 символов; пустое при ingest заменяется сгенерированным>|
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
- в `tracks_index.txt` попадают **только активные** строки: выбранные по лимиту бакета плюс все `favorite=1` и `source=manual`. Скрытые лимитом строки не попадают ни в индекс, ни в `tracks/<id>.trk`;
- сервер выбирает только `enabled=1` (и только из строк с нужным `format`/`surface`); сервер помнит кольцо последних 4 использованных id (обновляется при выборе/старте заезда) и исключает их, пока есть другие кандидаты; если все кандидаты недавние — выбирается самый давний. `favorite=1` имеет приоритет только среди не-recent трасс. Это работает даже если панель ещё не обновила `last_used_at` в индексе: две трассы чередуются.
- лимит `tracks_max` — **на бакет** (карта + формат; для `rally` — карта + `rally` + `surface`), по умолчанию 25, допустимый диапазон 10..100 (старые значения >100 клампятся к 100, отсутствующее — к 25). Строки с `favorite=1` и `source=manual` сохраняются всегда и могут превышать лимит; остальные обычные строки сортируются по текущему приоритету (сначала включённые и чаще/свежее использованные, затем по id) и лишние сверх лимита в бакет скрываются из проекции. Скрытие не удаляет строки из SQLite: при увеличении лимита они возвращаются в индекс и `tracks/<id>.trk`, при уменьшении ничего не удаляется из БД. Для `rally` у `gravel` и `asphalt` независимые лимиты;
- `last_used_epoch` — unix seconds, `0` если трасса ещё не выбиралась;
- `name` — имя трассы из `tracks.name` (непустое: при пустом значении подставляется сгенерированное).

### `tracks/<id>.trk`

Каноническая копия трассы в формате `.trk` v1 с `ID|<id>`. Пишется атомарно. Устаревшие `.trk` удаляются после замены `tracks_index.txt`.

### `track_pending/<race_id>.trk`

Входящая очередь от сервера: новый маршрут от клиента (`ke_track_submit`) или fallback-генерация. Имя файла — безопасный `race_id` (или иной `[A-Za-z0-9_.-]{1,64}`), расширение `.trk`. Сервер пишет файл атомарно (tmp + rename), панель забирает его (rename в `.processing`), валидирует, добавляет/дедуплицирует и удаляет. Битый/невалидный файл переименовывается в `<имя>.trk.bad` и не блокирует watcher. При ingest серверные `MAP_PATH`/`MAP_FP`/`MAP_SIG`/`ALGO` должны соответствовать `current_map.txt`.

В режиме `generate` панель не добавляет pending в библиотеку: watcher забирает и удаляет `.trk`-файлы, считая их в `ignored` (без записи в `tracks`/`track_seen`), а не в `added`/`duplicates`/`rejected`. В режиме `library` ingest идёт как раньше, дедупликация всегда включена (`tracks_dedupe=1`).

### `track_used.txt`

Необязательный отчёт сервера о выборе трассы из библиотеки (одна строка, атомарно):

```text
<track_id>|<race_id>|<epoch_seconds>
```

Панель забирает файл (rename в `.processing`), обновляет `last_used_at`, `times_used += 1`, `race_id` и пишет `track_seen` с `source=used`, затем удаляет файл.

## Режимы `tracks_mode`

Настройки лежат в `pool_config.json` и дублируются в `Resources/Server/KunetskaEvents/settings.txt`:

```text
tracks_mode=library
tracks_max=25
tracks_dedupe=1
```

Значений режима два: `library` (по умолчанию) и `generate`. В `pool_config.json` и `settings.txt` пишутся только они. Старые имена режимов не маппятся: пустое, неизвестное или устаревшее значение при чтении считается `library`.

- `library` («Из библиотеки») — сервер ищет подходящую `enabled=1` трассу нужного формата/покрытия в `tracks_index.txt`. Если есть трасса, которой давно не пользовались, выбирается она (с ротацией последних использованных id и favorite только среди не-recent). Если подходящей нет или все кандидаты недавние и лимит бакета ещё не достигнут (число активных `T`-строк бакета в индексе меньше `tracks_max`), сервер шлёт заголовок-контекст `parts=0` с `race_id`, клиент генерирует маршрут и после сборки отправляет `ke_track_submit`; панель добавляет новую трассу (с дедупликацией) до достижения лимита бакета. После достижения лимита новые трассы не запрашиваются и не добавляются: сервер только ротирует подходящие `enabled=1` строки из библиотеки (при их отсутствии — локальная генерация без записи); в этом случае сервер не шлёт `ke_track` (в том числе заголовок `parts=0`), а `ke_track_submit` сверх лимита бакета игнорируется.
- `generate` («Рандомные») — библиотека не используется: сервер не шлёт трассу через `ke_track`, клиент всегда генерирует маршрут сам и не пополняет библиотеку; `ke_track_submit` в этом режиме не пишет `track_pending` (сервер игнорирует), а панель не ингестит pending-файлы (удаляет/игнорирует их, считая в `ignored`). Повторов генерация избегает по недавним сгенерированным трассам, которые сервер держит в памяти сессии (см. `avoid` ниже). Библиотека в БД при этом сохраняется, но в проекции для `generate` сервер не выбирает трассы.

`tracks_dedupe` всегда равен `1` (true): склейка дублей в библиотеке всегда включена, ключ остаётся в конфиге/`settings.txt` только для совместимости, панель принудительно пишет `tracks_dedupe=1` и возвращает `dedupe: true` в API. Опции отключения дедупликации в UI нет.

## Генерация и avoid-список

Когда сервер запрашивает у клиента случайный финиш или старт (в `library`, когда нужна новая генерация или fallback, и всегда в `generate`), он передаёт список уже использованных точек текущей карты/формата/покрытия, чтобы генерация не повторяла почти ту же трассу. В `generate` сервер ведёт отдельный список недавних сгенерированных finish/start в памяти сессии (не пишет их в SQLite и `track_pending`); при смене карты/контекста список очищается. Для дуэлей и дерби прежний формат сохраняется.

Необязательные поля payload:

```text
ke_pick_random_finish:  <mode>|<min>|<max>|avoid=x1:y1;x2:y2;...
ke_pick_random_start:   <x>|<y>|<z>|<min>|<max>|avoid=x1:y1;x2:y2;...
```

- Поле `avoid=` необязательное: без него picker работает как прежде.
- Сервер собирает avoid из `enabled=1` строк `tracks_index.txt` нужного `format` (для `rally` — совпадающего `surface`), читает `tracks/<id>.trk` через `KE_TRACK.parse` и берёт `FINISH` для пикера финиша и `START` для пикера старта; до 32 уникальных точек (дубли ближе 25 м отбрасываются). Дополнительно в памяти сервера до ингеста панелью хранятся последние принятые `ke_track_submit` (12 записей: finish/start/format/surface/контекст); при смене карты или контекста (`map_path`/`map_fp`/`map_sig`/`algo`) этот список очищается.
- Список avoid сохраняется в `pending_random_race`/`pending_start_race` и повторяется в ретраях по таймауту с тем же содержимым.
- Клиент парсит avoid как горизонтальные точки. Перед ранжированием прямых/POI он отбрасывает кандидатов ближе 180 м к avoid для финиша и ближе 250 м для старта. Если после фильтра пусто, пробуются меньшие радиусы (1/2 и 1/4), затем остаются самые удалённые от avoid кандидаты — пустой ответ не возвращается. Straight-ranking, выбор покрытия и POI-fallback сохраняются.

## Дедупликация

Дедупликация всегда включена (`tracks_dedupe=1`): каждый новый маршрут сравнивается с существующими в своей корзине и при совпадении склеивается с ними; отключить её через UI/конфиг нельзя. Сравнение идёт только внутри одной корзины дедупликации.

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

В режиме `library`, когда сервер выбрал трассу из библиотеки, он до `ke_prepare` (или вместе с подготовкой, но раньше `ke_prepare`) отправляет всем участникам:

1. Заголовок:
   `H|<race_id>|<track_id>|<format>|<surface>|<algo>|<parts>|<crc32>|<bytes>`
2. Затем `parts` событий (порядок `idx` 0..parts-1):
   `C|<race_id>|<idx>|<lines>`
   где `<lines>` — строки `.trk` (включая `KETRK|1` … `END`), склеенные через `~`. Каждый чанк содержит целые строки; клиент соединяет чанки через `~` и парсит полученный текст.

Если в режиме `library` подходящей трассы нет (нужна новая генерация/fallback в пределах лимита бакета), сервер вместо трассы шлёт только заголовок-контекст без чанков:
`H|<race_id>|0|<format>|<surface>|ke-route-v1|0|00000000|0` (`parts=0`, `bytes=0`).
Он сообщает клиенту `race_id` для `ke_track_submit` и сбрасывает кэш предыдущего заезда; `C`-чанки за ним не следуют. В режиме `generate` сервер не отправляет `ke_track` и не ждёт `ke_track_submit` (клиент генерирует локально и ничего не записывает).

Клиент собирает чанки по `race_id`, проверяет `parts`, размер и `crc32`, парсит `.trk` v1 и использует `P`/`CP`/`START`/`FINISH`/`RADIUS`/`LENGTH` вместо локальной генерации. Перед применением клиент сверяет `map_path` с текущей миссией, `algo`, `format`, `surface` (для `rally` — с `ke_rally_surface`), `RADIUS` и `START`/`FINISH` из `ke_prepare`; `map_fp`/`map_sig` на клиенте не вычисляются и гарантируются проекцией сервера. Если `ke_track` не пришёл за 2 секунды до `ke_prepare`/`ke_countdown`, пришёл битым/неполным, `format`/`surface` не совпадают, алгоритм неизвестен или не сошлись координаты — клиент молча сбрасывает кэш и строит маршрут локально как раньше (fallback). Сервер при выборе трассы из индекса пишет `track_used.txt` (`<track_id>|<race_id>|<now>`); в `heat_final` финал переиспользует трассу отбора (в том числе принятую через `ke_track_submit`) с новым `race_id` и получает `ke_track` перед своим `ke_prepare`. Внутренний `RACE_ID` канонического `.trk` из библиотеки может отличаться от `H.race_id`: клиент собирает и сопоставляет трассу по `H.race_id`, а `ke_prepare` — по координатам/формату/покрытию.

### Клиент → сервер: `ke_track_submit`

В режиме `library` после локальной генерации (после заголовка-контекста `parts=0` или fallback при ошибке библиотеки) клиент отправляет серверу:

1. `H|<race_id>|<parts>|<crc32>|<bytes>`
2. `parts` событий `C|<race_id>|<idx>|<lines>` с полным `.trk` v1 (в шапке клиент может не заполнять `ID`, `MAP_PATH`, `MAP_FP`, `MAP_SIG`, `ALGO` — сервер подставит их сам; допустимы пустые значения или валидные hex-плейсхолдеры вроде `00000000`, `RACE_ID`/`ALGO` сервер тоже перезаписывает).

Сервер проверяет `race_id` (совпадает с активным заездом/этапом, отправитель — участник, фаза `countdown`/`racing`), CRC, лимиты, число чанков, формат/покрытие заезда, и после сборки атомарно пишет `runtime/track_pending/<race_id>.trk`, подставив в шапку `ID|0`, `RACE_ID`, `MAP_PATH`, `MAP_FP`, `MAP_SIG`, `ALGO` из `current_map.txt`. Сборка одного `race_id` принимается один раз (повторные и чужие `H`/`C` игнорируются), незавершённая сборка сбрасывается через ~10 с. Если `current_map.txt` отсутствует/невалиден или `tracks_mode=generate`, сервер не пишет pending. В `generate` клиент не отправляет `ke_track_submit` вовсе; если файл всё же пришёл, панель его удаляет без записи в библиотеку. Клиент не ждёт ответа; повторная отправка в одном заезде не нужна.

## Dashboard API и RBAC

Все маршруты требуют сессию панели (существующий `dashboard_guard`).

| Метод | Путь | Роль | Назначение |
|---|---|---|---|
| GET | `/api/events/tracks?map=current\|all\|<path>&format=&surface=&enabled=&favorite=` | viewer+ | список трасс (по умолчанию текущий контекст карты: `map_path`+`map_fp`+`map_sig`+`algo`), `groups` (бакеты: `format`, `surface` для `rally`, `active`, `count`, `limit`, `hidden`), `stats` (`total`/`active`/`hidden`/...), `mode`, `max`, `dedupe`, `pending`; у каждой трассы есть `active` и `hidden_by_limit` |
| GET | `/api/events/tracks/<id>` | viewer+ | одна трасса с `route`/`checkpoints` |
| POST | `/api/events/tracks/<id>/favorite` | operator+ | `{favorite: bool}` (или toggle без поля) |
| POST | `/api/events/tracks/<id>/enabled` | operator+ | `{enabled: bool}` |
| POST | `/api/events/tracks/<id>/run` | operator+ | принудительно запустить enabled-трассу текущей активной проекции: проверяет контекст карты, формат и лимит, пишет active pool и ставит в очередь `START_TRACK\|<id>\|<rep>\|<rad>\|1`; ответ `{success, queued, command, track}` |
| DELETE | `/api/events/tracks/<id>` | operator+ | удалить трассу и её `track_seen` |
| POST | `/api/events/tracks/ingest` | operator+ | ручной ingest `track_pending/` и `track_used.txt` |
| POST | `/api/events/tracks/purge` | admin | `{scope: "map"\|"all", map?}` — очистка трасс карты/всех |

Мутации пишут аудит (`tracks.favorite`, `tracks.enabled`, `tracks.run`, `tracks.delete`, `tracks.ingest`, `tracks.purge`) и пересобирают runtime-проекцию. `tracks.run` возвращает 404 для неизвестного id и 409 для выключенной трассы, чужого контекста карты, неподдерживаемого формата, скрытой лимитом трассы или отсутствующего серверного мода. Настройки `tracks_mode`/`tracks_max`/`tracks_dedupe` сохраняются существующим `POST /api/events/pool` (поля необязательные, отсутствующие сохраняют текущее значение) и попадают в `GET /api/events/pool` (топ-уровневые поля) и `settings.txt`. `tracks_max` — лимит на бакет, 10..100, по умолчанию 25; `tracks_dedupe` всегда `true`/`1`. В persisted-конфиг и `settings.txt` пишутся только новые значения `tracks_mode` (`library`/`generate`).

### Принудительный запуск конкретной трассы

Панель ставит в `runtime/cmd.txt` команду `START_TRACK|<id>|<rep>|<rad>|<rs>`. Сервер ищет строку ровно с этим `id` в `tracks_index.txt` текущего контекста (`KE_TRACK.rowById`/`selectById`), требует `enabled=1` и валидный `.trk` текущей карты, затем применяет его формат и имя (`state.finish.label`) и запускает заезд как обычный выбор из библиотеки: без ротации недавних и без ограничений `tracks_mode` (в `generate` принудительно выбранная трасса всё равно отправляется клиентам через `ke_track` и отмечается в `track_used.txt`). Для `heat_final` работает обычный сценарий отбора и финала с переиспользованием трассы. Id одноразовый: он сбрасывается при любом исходе и не влияет на следующий обычный старт. Неизвестный, выключенный, чужой или скрытый лимитом id не запускает заезд и даёт сообщение в чат.

## Что остаётся Lua-агенту

Сервер (`plugins/server/KunetskaEvents/main.lua`):

- читать `tracks_mode`, `tracks_max`, `tracks_dedupe` из `settings.txt`; режим — только `library` или `generate` (любое другое значение считается `library`);
- читать `runtime/current_map.txt`, `runtime/tracks_index.txt`, `runtime/tracks/<id>.trk`; проверять `INDEX` и выбирать `enabled=1` по формату/покрытию в `library`;
- в `library`: выбирать подходящую трассу с ротацией недавних id; если подходящей нет/все недавние и активных строк бакета в индексе меньше `tracks_max` — слать заголовок-контекст `parts=0` для генерации и `ke_track_submit`; если активных строк бакета уже `tracks_max` — новую не запрашивать, только ротация по библиотеке; при выборе из библиотеки писать `runtime/track_used.txt`;
- в `generate`: не слать `ke_track`, не принимать/не писать `track_pending` на `ke_track_submit`; генерировать локально, избегая повторов по недавним сгенерированным finish/start в памяти сессии (отдельно от avoid библиотеки, очищать при смене контекста карты);
- принимать `ke_track_submit` в `library` (сборка по `race_id`, CRC, лимиты, таймаут), подставлять контекст карты из `current_map.txt` и атомарно писать `runtime/track_pending/<race_id>.trk`;
- при отсутствии/ошибке библиотеки не блокировать заезд: клиент получает fallback.

Клиент (`plugins/client/KunetskaEvents/lua/ge/extensions/kunetskaEvents.lua`):

- принимать `ke_track` (`H`/`C` чанки), собирать `.trk` v1, проверять CRC/лимиты, кэшировать в памяти на время заезда;
- применять `P`/`CP`/`START`/`FINISH`/`RADIUS`/`LENGTH` в `onPrepare`/`buildRoutePath`/`M._buildRingRoute`/`M._placeCheckpoints` вместо локальной генерации;
- при таймауте/ошибке/несовпадении формата падать в существующую локальную генерацию;
- в `library` после заголовка-контекста `parts=0` или fallback формировать `.trk` v1 из построенного маршрута/чекпоинтов и отправлять `ke_track_submit` чанками; в `generate` (когда `ke_track` не приходит и сервер не ждёт submit) генерировать локально и не отправлять `ke_track_submit`;
- не менять формат `ke_prepare`/`ke_countdown`/`ke_cp_*`; кэш трасс — отдельное событие.
