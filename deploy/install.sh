#!/usr/bin/env bash
set -euo pipefail

# BeamMP Dashboard + KunetskaEvents Installer
# Usage: bash deploy/install.sh [BEAMMP_DIR] [DASHBOARD_DIR]

USER_NAME="${SUDO_USER:-$USER}"
USER_HOME="$(eval echo "~$USER_NAME")"
BEAMMP_DIR="${1:-$USER_HOME/beammp}"
DASHBOARD_DIR="${2:-$USER_HOME/beammp-dashboard}"
BEAMMP_SERVICE="${BEAMMP_SERVICE:-beammp}"
DASHBOARD_PORT="${DASHBOARD_PORT:-8080}"
DASHBOARD_ALLOWED_USERS="${DASHBOARD_ALLOWED_USERS:-$USER_NAME}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "=== BeamMP Dashboard & KunetskaEvents Installer ==="
echo "User:          $USER_NAME"
echo "BeamMP Dir:    $BEAMMP_DIR"
echo "Dashboard Dir: $DASHBOARD_DIR"
echo "Port:          $DASHBOARD_PORT"
echo ""

if [ ! -d "$BEAMMP_DIR" ]; then
  echo "[!] Directory $BEAMMP_DIR does not exist. Create it or pass path as 1st arg."
  exit 1
fi

echo "[1/5] Installing system dependencies..."
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip python3-pam zip screen

echo "[2/5] Deploying dashboard to $DASHBOARD_DIR..."
mkdir -p "$DASHBOARD_DIR/templates" "$DASHBOARD_DIR/static" "$DASHBOARD_DIR/scripts"
cp "$REPO_DIR/dashboard/app.py" "$DASHBOARD_DIR/app.py"
cp "$REPO_DIR/dashboard/p0_backend.py" "$DASHBOARD_DIR/p0_backend.py"
for module in audio_module.py audio_store.py background.py db.py fsutil.py game_admins.py moderation.py notify.py proxy.py metrics.py mod_versions.py prometheus.py track_library.py panel_api.py server_control.py mods_api.py events_api.py events_journal.py events_state.py track_api.py map_vote.py p0_core.py p0_history.py p0_analytics.py p0_manifest.py p0_backups.py p0_modules.py p0_calendar.py p0_presets.py p0_crash.py p0_mods.py p0_admin.py p0_scheduler.py p0_runtime.py race_configs.py race_proposal.py; do
  if [ -f "$REPO_DIR/dashboard/$module" ]; then
    cp "$REPO_DIR/dashboard/$module" "$DASHBOARD_DIR/$module"
  fi
done
TRANSMISSION_DATA_MISSING=0
if [ -f "$REPO_DIR/dashboard/vanilla_power_ps.json" ]; then
  cp "$REPO_DIR/dashboard/vanilla_power_ps.json" "$DASHBOARD_DIR/vanilla_power_ps.json"
else
  echo "[!] WARNING: dashboard/vanilla_power_ps.json is missing - the power filter will treat all vehicles as unknown."
fi
if [ -f "$REPO_DIR/dashboard/vanilla_stats.json" ]; then
  cp "$REPO_DIR/dashboard/vanilla_stats.json" "$DASHBOARD_DIR/vanilla_stats.json"
else
  echo "[!] WARNING: dashboard/vanilla_stats.json is missing - car picker cards will show no specs/previews for stock configs."
fi
if [ -f "$REPO_DIR/dashboard/vanilla_transmission.json" ]; then
  cp "$REPO_DIR/dashboard/vanilla_transmission.json" "$DASHBOARD_DIR/vanilla_transmission.json"
else
  TRANSMISSION_DATA_MISSING=1
  echo "[!] WARNING: dashboard/vanilla_transmission.json is missing - the transmission filter will treat all vehicles as unknown."
fi
cp -r "$REPO_DIR/dashboard/templates/." "$DASHBOARD_DIR/templates/"
cp -r "$REPO_DIR/dashboard/static/." "$DASHBOARD_DIR/static/"
if [ -d "$REPO_DIR/dashboard/vendor" ]; then
  cp -r "$REPO_DIR/dashboard/vendor" "$DASHBOARD_DIR/"
fi
cp "$REPO_DIR/dashboard/requirements.txt" "$DASHBOARD_DIR/requirements.txt"
if [ -f "$REPO_DIR/scripts/verify_ui.py" ]; then
  cp "$REPO_DIR/scripts/verify_ui.py" "$DASHBOARD_DIR/scripts/verify_ui.py"
  cp "$REPO_DIR/scripts/requirements-ui-audit.txt" "$DASHBOARD_DIR/scripts/requirements-ui-audit.txt"
fi

if [ ! -d "$DASHBOARD_DIR/.venv" ]; then
  # System site packages are needed for the apt-provided python3-pam module.
  python3 -m venv --system-site-packages "$DASHBOARD_DIR/.venv"
fi
"$DASHBOARD_DIR/.venv/bin/pip" install --quiet --upgrade pip
"$DASHBOARD_DIR/.venv/bin/pip" install --quiet -r "$DASHBOARD_DIR/requirements.txt"

echo "[3/5] Installing KunetskaEvents server & client mods..."
mkdir -p "$BEAMMP_DIR/Resources/Server/KunetskaEvents"
mkdir -p "$BEAMMP_DIR/Resources/Client"
cp "$REPO_DIR/plugins/server/KunetskaEvents/main.lua" "$BEAMMP_DIR/Resources/Server/KunetskaEvents/main.lua"
MODULE_DIR="$BEAMMP_DIR/Resources/Server/KunetskaEvents"
if [ -f "$REPO_DIR/plugins/server/KunetskaEvents/modules.json" ]; then
  OLD_MODULES=""
  if [ -f "$MODULE_DIR/modules.json" ]; then
    OLD_MODULES="$(mktemp)"
    cp "$MODULE_DIR/modules.json" "$OLD_MODULES"
  fi
  cp "$REPO_DIR/plugins/server/KunetskaEvents/modules.json" "$MODULE_DIR/modules.json"
  # Keep user toggles from the previous install and rebuild modules.runtime.
  if command -v python3 >/dev/null 2>&1; then
    python3 "$REPO_DIR/scripts/merge_modules_manifest.py" "$OLD_MODULES" "$MODULE_DIR/modules.json" "$MODULE_DIR/modules.runtime" || \
      echo "[!] Could not merge module flags; check modules.json and modules.runtime by hand."
  fi
  if [ -n "$OLD_MODULES" ]; then
    rm -f "$OLD_MODULES"
  fi
fi

(
  cd "$REPO_DIR/plugins/client/KunetskaEvents"
  CLIENT_ZIP="$BEAMMP_DIR/Resources/Client/KunetskaEvents.zip"
  CLIENT_ZIP_TMP="$CLIENT_ZIP.tmp"
  rm -f "$CLIENT_ZIP_TMP"
  zip_targets=(scripts lua art)
  # UI apps and input-map defaults live in optional folders; older mod layouts
  # may not have them.
  for extra in ui settings; do
    if [ -d "$extra" ]; then
      zip_targets+=("$extra")
    fi
  done
  # Build beside the target and replace it only on success: a missing `zip`
  # must not leave the server without a client mod.
  if command -v zip >/dev/null 2>&1; then
    zip -rq "$CLIENT_ZIP_TMP" "${zip_targets[@]}"
  else
    python3 - "$CLIENT_ZIP_TMP" "${zip_targets[@]}" <<'PY'
import os
import sys
import zipfile

out = sys.argv[1]
root = os.getcwd()
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
    for name in sys.argv[2:]:
        base = os.path.join(root, name)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames.sort()
            filenames.sort()
            for filename in filenames:
                path = os.path.join(dirpath, filename)
                archive.write(path, os.path.relpath(path, root))
PY
  fi
  mv "$CLIENT_ZIP_TMP" "$CLIENT_ZIP"
)

# Optional prebuilt winter config packs: stock system pack plus one
# config-pack mod per modded vehicle model.  Running from a clean checkout
# (no built packs) must not wipe the packs already deployed on the server.
# When local packs exist, copy them first and then drop the old monolithic
# pack and stale per-model packs so a removed model does not linger.
winter_local_found=0
for winter_zip in "$REPO_DIR"/plugins/client/winter/KunetskaWinter*.zip; do
  [ -f "$winter_zip" ] || continue
  winter_local_found=1
  cp "$winter_zip" "$BEAMMP_DIR/Resources/Client/"
done
if [ "$winter_local_found" -eq 0 ]; then
  echo "[3/5] No prebuilt winter packs found; keeping existing Resources/Client/KunetskaWinter*.zip"
else
  for existing in "$BEAMMP_DIR/Resources/Client/KunetskaWinterMods.zip" "$BEAMMP_DIR/Resources/Client"/KunetskaWinterMod_*.zip; do
    [ -f "$existing" ] || continue
    base="$(basename "$existing")"
    keep=0
    for winter_zip in "$REPO_DIR"/plugins/client/winter/KunetskaWinter*.zip; do
      [ -f "$winter_zip" ] || continue
      if [ "$base" = "$(basename "$winter_zip")" ]; then
        keep=1
        break
      fi
    done
    if [ "$keep" -eq 0 ]; then
      rm -f "$existing"
    fi
  done
fi

# When the installer is launched through sudo, its file operations run as
# root while the service runs as the invoking user ($USER_NAME). Restore
# ownership before starting the dashboard, otherwise Python/PAM runtime files
# under the user directories are unreadable/unwritable for the service.
if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
  OWNER_GROUP="$(id -gn "$USER_NAME" 2>/dev/null || echo "$USER_NAME")"
  chown -R "$USER_NAME:$OWNER_GROUP" "$DASHBOARD_DIR" "$BEAMMP_DIR"
fi

echo "[4/5] Configuring passwordless sudo for systemctl $BEAMMP_SERVICE..."
SUDOERS_FILE="/etc/sudoers.d/beammp-dashboard"
echo "$USER_NAME ALL=(ALL) NOPASSWD: /bin/systemctl start $BEAMMP_SERVICE, /bin/systemctl stop $BEAMMP_SERVICE, /bin/systemctl restart $BEAMMP_SERVICE, /usr/bin/systemctl start $BEAMMP_SERVICE, /usr/bin/systemctl stop $BEAMMP_SERVICE, /usr/bin/systemctl restart $BEAMMP_SERVICE" | sudo tee "$SUDOERS_FILE" >/dev/null
sudo chmod 440 "$SUDOERS_FILE"

echo "[5/5] Creating systemd service beammp-dashboard.service..."
cat <<EOF | sudo tee /etc/systemd/system/beammp-dashboard.service >/dev/null
[Unit]
Description=BeamMP Web Dashboard
After=network.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$DASHBOARD_DIR
Environment=BEAMMP_DIR=$BEAMMP_DIR
Environment=BEAMMP_SERVICE=$BEAMMP_SERVICE
Environment=BEAMMP_SCREEN=$BEAMMP_SERVICE
Environment=DASHBOARD_HOST=0.0.0.0
Environment=DASHBOARD_PORT=$DASHBOARD_PORT
Environment=DASHBOARD_ALLOWED_USERS=$DASHBOARD_ALLOWED_USERS
ExecStart=$DASHBOARD_DIR/.venv/bin/python $DASHBOARD_DIR/app.py
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable beammp-dashboard
sudo systemctl restart beammp-dashboard

if command -v ufw >/dev/null 2>&1 && sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow "$DASHBOARD_PORT/tcp" >/dev/null || true
fi

echo ""
if [ "$TRANSMISSION_DATA_MISSING" -eq 1 ]; then
  echo "[!] WARNING: vanilla_transmission.json was not deployed."
  echo "    The transmission filter will keep every config (all types unknown)."
  echo "    Copy dashboard/vanilla_transmission.json to $DASHBOARD_DIR and restart the dashboard."
fi
echo "[OK] Done! Dashboard is running on http://$(hostname -I | awk '{print $1}'):$DASHBOARD_PORT"
echo "[!] Restart your $BEAMMP_SERVICE service once so BeamMP Server loads KunetskaEvents."
