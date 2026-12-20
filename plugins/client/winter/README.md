# Зимние конфиг-паки

Здесь лежат только результаты локальной сборки:

- `KunetskaWinterStock.zip` — системный пак для стоковых моделей, оверлеев стоковых моделей и зимних частей шин;
- `KunetskaWinterMod_<model>.zip` — отдельные паки под каждую модовую машину.

???????? ?????? ??????? ??? ?????????? ? `[????] `, ????? ? ?????? ??????? ???????? ?? ?? ????????.

Сами zip-архивы **не хранятся в git** (внутри ассеты BeamNG и модов), они в
`.gitignore` и собираются локально скриптом `scripts/build_winter_packs.py`.
Для сборки нужны установленная BeamNG 0.41 (файлы `content/vehicles`),
активные клиентские моды сервера в `Resources/Client` и Pillow
(`pip install Pillow`).

```bash
python scripts/build_winter_packs.py \
  --game-dir "D:/SteamLibrary/steamapps/common/BeamNG.drive" \
  --client-dir "D:/BeamMP/Resources/Client" \
  --out-dir plugins/client/winter
```

Собранные паки лежат на сервере в `Resources/Client/` и раздаются клиентам
BeamMP. `deploy/install.sh` копирует `plugins/client/winter/KunetskaWinter*.zip`
в `Resources/Client`, если они есть, и удаляет старый `KunetskaWinterMods.zip`
и лишние `KunetskaWinterMod_*.zip`; `deploy/docker/Dockerfile` тоже копирует
все `*.zip` из этой папки, если они присутствуют в контексте сборки.
