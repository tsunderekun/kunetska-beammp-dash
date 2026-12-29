FROM ubuntu:24.04
ARG BEAMMP_VERSION=latest
ARG TARGETARCH
ARG HTTP_PROXY
ARG HTTPS_PROXY
ARG NO_PROXY
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    python3 python3-venv python3-pip python3-pam screen supervisor curl unzip jq ca-certificates zip procps \
    && rm -rf /var/lib/apt/lists/*
RUN set -eu; export HTTP_PROXY HTTPS_PROXY NO_PROXY; \
    case "${TARGETARCH:-$(dpkg --print-architecture)}" in amd64) arch=x86_64 ;; arm64) arch=arm64 ;; *) echo 'Unsupported BeamMP architecture' >&2; exit 1 ;; esac; \
    . /etc/os-release; \
    case "${ID:-}" in ubuntu) os_asset="ubuntu.${VERSION_ID:-24.04}" ;; debian) os_asset="debian.${VERSION_ID:-12}" ;; *) echo 'Unsupported BeamMP Linux distribution' >&2; exit 1 ;; esac; \
    if [ "$BEAMMP_VERSION" = latest ]; then endpoint=latest; else endpoint="tags/$BEAMMP_VERSION"; fi; \
    curl -fsSL "https://api.github.com/repos/BeamMP/BeamMP-Server/releases/$endpoint" -o /tmp/release.json; \
    url="$(jq -r --arg name "BeamMP-Server.${os_asset}.${arch}" '[.assets[] | select(.name == $name) | .browser_download_url][0] // empty' /tmp/release.json)"; \
    if [ -z "$url" ]; then url="$(jq -r --arg arch "$arch" '[.assets[] | select(.name | test("^BeamMP-Server\\.(ubuntu|debian)\\.[0-9.]+\\." + $arch + "$")) | .browser_download_url][0] // empty' /tmp/release.json)"; fi; \
    if [ -z "$url" ]; then echo "No official BeamMP Linux binary for ${os_asset}/${arch} in release $BEAMMP_VERSION" >&2; exit 1; fi; \
    mkdir -p /opt/beammp-seed; curl -fsSL "$url" -o /opt/beammp-seed/BeamMP-Server; chmod 755 /opt/beammp-seed/BeamMP-Server; rm /tmp/release.json
COPY dashboard /opt/beammp-dashboard
RUN export HTTP_PROXY HTTPS_PROXY NO_PROXY; python3 -m venv --system-site-packages /opt/beammp-dashboard/.venv && /opt/beammp-dashboard/.venv/bin/pip install --no-cache-dir -r /opt/beammp-dashboard/requirements.txt
COPY scripts/build_client_zip.py /tmp/build_client_zip.py
COPY plugins/client/KunetskaEvents /tmp/client
COPY plugins/server/KunetskaEvents/main.lua plugins/server/KunetskaEvents/modules.json /opt/beammp-seed/Resources/Server/KunetskaEvents/
RUN mkdir -p /opt/beammp-seed/Resources/Client /opt/beammp \
    && python3 /tmp/build_client_zip.py \
        --source /tmp/client \
        --modules /opt/beammp-seed/Resources/Server/KunetskaEvents/modules.json \
        /opt/beammp-seed/Resources/Client/KunetskaEvents.zip \
    && rm -rf /tmp/client /tmp/build_client_zip.py
COPY plugins/client/winter/ /tmp/winter/
RUN for z in /tmp/winter/*.zip; do if [ -f "$z" ]; then cp "$z" /opt/beammp-seed/Resources/Client/; fi; done; rm -rf /tmp/winter
COPY deploy/docker/supervisord.conf /etc/supervisor/conf.d/beammp.conf
COPY deploy/docker/entrypoint.sh /usr/local/bin/beammp-entrypoint
RUN chmod 755 /usr/local/bin/beammp-entrypoint
ENV BEAMMP_DIR=/opt/beammp DASHBOARD_SECRET_FILE=/opt/beammp-dashboard/data/.dashboard_secret KUNETSKA_BACKUPS_DIR=/opt/beammp-dashboard/data/backups
EXPOSE 8080/tcp 30814/tcp 30814/udp
ENTRYPOINT ["/usr/local/bin/beammp-entrypoint"]
