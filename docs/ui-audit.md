**Русский** | [English](en/ui-audit.md)

# UI-аудит

В репозитории есть Playwright-верификатор. Он открывает панель, проходит все вкладки и собирает отчёт со скриншотами.

## Запуск

```bash
python -m pip install -r scripts/requirements-ui-audit.txt
python -m playwright install chromium

DASH_PASS=твой_пароль python scripts/verify_ui.py \
  --url http://127.0.0.1:8080 \
  --user youruser \
  --out artifacts/ui-audit
```

По умолчанию проверяются размеры `1920×1080`, `1280×800` и `390×844`. Результат лежит в `artifacts/ui-audit`: `report.json` и скриншоты.

## Что проверяется

- ошибки JS, консоли и страницы;
- ответы HTTP 4xx и 5xx;
- горизонтальный скролл;
- контраст;
- злоупотребление UPPERCASE и primary-кнопками;
- доступность: дубли ID, поля без label, clickable div, alt, tab-семантика, dialog.

Флаг `--strict-a11y` переводит предупреждения доступности в ошибки.

## Полезные флаги

| Флаг | Что делает |
|---|---|
| `--url` | Базовый адрес панели, по умолчанию `http://127.0.0.1:8080` |
| `--user` | Логин, по умолчанию `admin` |
| `--password` | Пароль; если не указан, берётся из `DASH_PASS` |
| `--out` | Папка для `report.json` и скриншотов |
| `--timeout` | Таймаут Playwright в миллисекундах |
| `--headed` | Показать окно браузера |
| `--strict-a11y` | Считать предупреждения доступности ошибками |

## Смотри также

- [Веб-панель](dashboard.md)
- [Установка](installation.md)
