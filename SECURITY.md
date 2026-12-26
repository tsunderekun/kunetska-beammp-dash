# Security policy

## Supported versions

Security fixes are prepared for the latest release line (`v1.8.x`). If you run an older tag, update to the latest release before reporting an issue that may already be fixed.

## Reporting a vulnerability

Do not open a public GitHub issue for a vulnerability or leaked secret. Use GitHub private vulnerability reporting (Security -> Advisories -> Report a vulnerability) for this repository, or contact the maintainer directly through GitHub.

Please include:

- affected version or commit;
- deployment type (Linux installer, Docker, local development);
- reproduction steps and impact;
- whether any credentials, tokens or private data may have been exposed.

Do not include real AuthKeys, passwords, tokens, private IP addresses or personal data in the report. If a credential may be exposed, rotate it first where possible.

## Security model and scope

- The dashboard is designed for a trusted local network. It serves HTTP without TLS and must not be exposed to the internet without a TLS reverse proxy. Do not publish port `8080` directly.
- Authentication uses Linux PAM accounts plus optional panel-only local users with roles. The installer allows the user who ran it and the panel falls back to its own process user; set `DASHBOARD_ALLOWED_USERS` explicitly and configure a secret for production use.
- Session secrets live in `.dashboard_secret` or `DASHBOARD_SECRET`/`DASHBOARD_SECRET_FILE`; runtime files use private directories and permissions. None of these files belong in git.
- Notification webhook URLs, bot tokens and proxy credentials are bearer secrets. They are masked in the API and UI and must not be posted in issues, logs or screenshots.
- Notification URLs are validated before sending; redirects are disabled. Report any bypass that allows requests to private or local addresses.
- The project has no anti-cheat subsystem. Client-reported positions, events and telemetry are treated as evidence for race rules and review, not as trusted server physics.

## Repository hygiene

The repository is public. Do not commit `dashboard/data/`, `dashboard/.dashboard_secret`, runtime directories, server configuration with AuthKeys, or generated archives. If you find a leaked secret or private address in the repository or its history, report it privately.
