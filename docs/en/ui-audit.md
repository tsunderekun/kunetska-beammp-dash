**English** | [Русский](../ui-audit.md)

# UI audit

The repository has a Playwright verifier. It opens the dashboard, walks every tab and collects a report with screenshots.

## Run

```bash
python -m pip install -r scripts/requirements-ui-audit.txt
python -m playwright install chromium

DASH_PASS=your_password python scripts/verify_ui.py \
  --url http://127.0.0.1:8080 \
  --user youruser \
  --out artifacts/ui-audit
```

By default it checks the sizes `1920×1080`, `1280×800` and `390×844`. The result is in `artifacts/ui-audit`: `report.json` and screenshots.

## What is checked

- JS, console and page errors;
- HTTP 4xx and 5xx responses;
- horizontal scroll;
- contrast;
- UPPERCASE abuse and primary button abuse;
- accessibility: duplicate IDs, fields without labels, clickable divs, alt, tab semantics, dialog.

The `--strict-a11y` flag turns accessibility warnings into errors.

## Useful flags

| Flag | What it does |
|---|---|
| `--url` | Dashboard base address, default `http://127.0.0.1:8080` |
| `--user` | Login, default `admin` |
| `--password` | Password; if omitted, taken from `DASH_PASS` |
| `--out` | Directory for `report.json` and screenshots |
| `--timeout` | Playwright timeout in milliseconds |
| `--headed` | Show the browser window |
| `--strict-a11y` | Treat accessibility warnings as errors |

## See also

- [Web dashboard](dashboard.md)
- [Installation](installation.md)
