#!/bin/sh
set -eu
umask 077
mkdir -p /opt/beammp /opt/beammp-dashboard/data
if [ ! -f /opt/beammp/.docker-seeded ]; then
    cp -Rn /opt/beammp-seed/. /opt/beammp/
    touch /opt/beammp/.docker-seeded
fi
if [ ! -f /opt/beammp/ServerConfig.toml ]; then
    python3 - <<'PY'
import json, os
key = os.environ.get('BEAMMP_AUTH_KEY') or 'YOUR_AUTH_KEY_HERE'
with open('/opt/beammp/ServerConfig.toml', 'x', encoding='utf-8') as config:
    config.write('[General]\nName = "BeamMP Server"\nPort = 30814\nAuthKey = ' + json.dumps(key, ensure_ascii=False) + '\nAllowGuests = true\nLogChat = true\nDebug = false\nIP = "::"\nPrivate = true\nInformationPacket = true\nMaxCars = 2\nMaxPlayers = 10\nMap = "/levels/west_coast_usa/info.json"\nDescription = "BeamMP Server"\nResourceFolder = "Resources"\n\n[Misc]\nImScaredOfUpdates = false\nSendErrorsShowMessage = true\nSendErrors = true\n')
PY
fi
if [ -n "${DASHBOARD_ADMIN_PASSWORD:-}" ]; then
    if ! id admin >/dev/null 2>&1; then useradd -m -s /bin/sh admin; fi
    printf 'admin:%s\n' "$DASHBOARD_ADMIN_PASSWORD" | chpasswd
    case ",${DASHBOARD_ALLOWED_USERS:-}," in *,admin,*) ;; *) DASHBOARD_ALLOWED_USERS="admin${DASHBOARD_ALLOWED_USERS:+,$DASHBOARD_ALLOWED_USERS}" ;; esac
    export DASHBOARD_ALLOWED_USERS
fi
exec supervisord -c /etc/supervisor/conf.d/beammp.conf
