**English** | [Русский](../docker.md)

# Docker: BeamMP and dashboard

Use this container only on a trusted LAN. The dashboard uses HTTP without TLS, and container processes run as root for PAM and server control. Do not expose it to the internet.

## Start

Install Docker and Compose. From the repository root, set `BEAMMP_AUTH_KEY` and `DASHBOARD_ADMIN_PASSWORD` in your environment, then run:

```sh
docker compose -f deploy/docker/docker-compose.yml up -d --build
```

Open `http://server-address:8080/login` and sign in as `admin`. The game uses port 30814 TCP and UDP. Do not commit keys or passwords. Compose can also read a local `.env`; restrict access to container configuration.

## Configuration and storage

- `BEAMMP_AUTH_KEY` is written only when `ServerConfig.toml` is first created. If empty, a placeholder is used; edit the file in the volume later.
- `DASHBOARD_ADMIN_PASSWORD` creates the PAM user `admin` and sets its password at container startup. Without it the account is not created; it disappears on container recreation. Existing role assignments are not reset.
- `DASHBOARD_ALLOWED_USERS` is a comma-separated list of PAM names. When the password is set, `admin` is prepended. Dashboard-local users live separately in its database.
- `BEAMMP_VERSION` selects an official release tag at build time; the default is `latest`.
- `HTTP_PROXY`, `HTTPS_PROXY`, and `NO_PROXY` are optional build arguments. Set them only if the build host needs a proxy, for example `HTTPS_PROXY=http://proxy.example:3128`. Use an HTTP proxy URL for this build, not SOCKS (`socks5h://...` is not supported); never commit proxy credentials. These variables are not retained in the final image environment.

`beammp-data` holds the server binary, configuration, mods and server data; `dashboard-data` holds the dashboard database, session secret and panel backups (`data/backups/`). Back up both volumes before upgrading. Docker administrators can inspect container credentials.

## Updates and limitations

Rebuild and recreate with the start command above. Existing volume files are not overwritten: the binary and mods in `beammp-data` **do not update automatically**. Stop the server, back up the volume, then manually copy updated files from `/opt/beammp-seed` in the new image while preserving `ServerConfig.toml`, settings and `modules.runtime`.

Supervisor controls server power; there is no systemd. The server console uses the `beammp` screen session. Dashboard features depending on systemd, cron or the host environment may be unavailable. Stop without deleting data with `docker compose -f deploy/docker/docker-compose.yml down`.
