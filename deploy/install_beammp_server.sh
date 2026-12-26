#!/usr/bin/env bash
set -euo pipefail

# BeamMP Server Auto-Installer & Systemd Setup (Ubuntu / Debian)
# Usage:
#   bash deploy/install_beammp_server.sh [BEAMMP_DIR]
# Optional env vars:
#   BEAMMP_AUTH_KEY, BEAMMP_NAME, BEAMMP_PORT, BEAMMP_MAX_PLAYERS, BEAMMP_MAP, BEAMMP_PRIVATE, BEAMMP_SERVICE, WITH_DASHBOARD=1

USER_NAME="${SUDO_USER:-$USER}"
USER_HOME="$(eval echo "~$USER_NAME")"
BEAMMP_DIR="${1:-$USER_HOME/beammp}"
BEAMMP_SERVICE="${BEAMMP_SERVICE:-beammp}"
BEAMMP_PORT="${BEAMMP_PORT:-30814}"
BEAMMP_MAX_PLAYERS="${BEAMMP_MAX_PLAYERS:-10}"
BEAMMP_NAME="${BEAMMP_NAME:-BeamMP Server}"
BEAMMP_MAP="${BEAMMP_MAP:-/levels/west_coast_usa/info.json}"
BEAMMP_PRIVATE="${BEAMMP_PRIVATE:-true}"
BEAMMP_AUTH_KEY="${BEAMMP_AUTH_KEY:-}"
WITH_DASHBOARD="${WITH_DASHBOARD:-0}"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "=== BeamMP Server Auto-Installer ==="
echo "User:       $USER_NAME"
echo "InstallDir: $BEAMMP_DIR"
echo "Service:    $BEAMMP_SERVICE"
echo ""

echo "[1/5] Installing required packages..."
sudo apt-get update -qq
sudo apt-get install -y -qq curl screen unzip jq ca-certificates

mkdir -p "$BEAMMP_DIR/Resources/Client" "$BEAMMP_DIR/Resources/Server"

echo "[2/5] Fetching latest BeamMP-Server release from GitHub..."
ARCH="$(uname -m)"
if [ "$ARCH" = "x86_64" ]; then
  ARCH_PAT="x86_64"
elif [ "$ARCH" = "aarch64" ] || [ "$ARCH" = "arm64" ]; then
  ARCH_PAT="arm64"
else
  echo "[!] Unsupported architecture: $ARCH (Linux x86_64/arm64 only)"
  exit 1
fi

# BeamMP publishes OS/arch-specific Linux binaries, e.g.
# BeamMP-Server.ubuntu.22.04.x86_64, BeamMP-Server.debian.12.arm64.
# Pick the exact asset for this Linux host; Windows (.exe) is not supported.
OS_ID=""
OS_VERSION=""
OS_LIKE=""
if [ -r /etc/os-release ]; then
  # shellcheck disable=SC1091
  . /etc/os-release
  OS_ID="${ID:-}"
  OS_VERSION="${VERSION_ID:-}"
  OS_LIKE="${ID_LIKE:-}"
fi
OS_ASSET=""
case "$OS_ID" in
  ubuntu)
    OS_ASSET="ubuntu.${OS_VERSION}"
    ;;
  debian)
    OS_ASSET="debian.${OS_VERSION%%.*}"
    ;;
  *)
    case "$OS_LIKE" in
      *ubuntu*)
        case "${UBUNTU_CODENAME:-}" in
          jammy) OS_ASSET="ubuntu.22.04" ;;
          noble) OS_ASSET="ubuntu.24.04" ;;
        esac
        ;;
      *debian*)
        if [ -n "$OS_VERSION" ]; then OS_ASSET="debian.${OS_VERSION%%.*}"; fi
        ;;
    esac
    ;;
esac
if [ -z "$OS_ASSET" ]; then
  echo "[!] Unsupported Linux distribution: ${OS_ID:-unknown} ${OS_VERSION:-}. Supported: Ubuntu 22.04/24.04, Debian 12/13."
  exit 1
fi

RELEASE_JSON="$(curl -fsSL https://api.github.com/repos/BeamMP/BeamMP-Server/releases/latest)"
ASSET_NAME="BeamMP-Server.${OS_ASSET}.${ARCH_PAT}"
DOWNLOAD_URL="$(echo "$RELEASE_JSON" | jq -r --arg name "$ASSET_NAME" '
  .assets[]
  | select(.name == $name)
  | .browser_download_url' | head -n 1)"

if [ -z "$DOWNLOAD_URL" ] || [ "$DOWNLOAD_URL" = "null" ]; then
  # Release may not have this exact distro version: use any Linux asset for
  # the same architecture (never .exe/debuginfo).
  DOWNLOAD_URL="$(echo "$RELEASE_JSON" | jq -r --arg arch "$ARCH_PAT" '
    .assets[]
    | select(.name | test("^BeamMP-Server\\.(ubuntu|debian)\\.[0-9.]+\\." + $arch + "$"))
    | .browser_download_url' | head -n 1)"
fi

if [ -z "$DOWNLOAD_URL" ] || [ "$DOWNLOAD_URL" = "null" ]; then
  echo "[!] No Linux BeamMP-Server binary for ${OS_ASSET}/${ARCH_PAT} in the latest release."
  exit 1
fi

echo "Downloading: $DOWNLOAD_URL"
curl -fL "$DOWNLOAD_URL" -o "$BEAMMP_DIR/BeamMP-Server"
chmod +x "$BEAMMP_DIR/BeamMP-Server"

echo "[3/5] Configuring ServerConfig.toml..."
CFG_PATH="$BEAMMP_DIR/ServerConfig.toml"
if [ ! -f "$CFG_PATH" ]; then
  if [ -z "$BEAMMP_AUTH_KEY" ] && [ -t 0 ]; then
    read -rp "Enter BeamMP AuthKey (from keymaster.beammp.com, or press Enter to set later): " BEAMMP_AUTH_KEY
  fi
  [ -z "$BEAMMP_AUTH_KEY" ] && BEAMMP_AUTH_KEY="YOUR_AUTH_KEY_HERE"

  cat <<EOF > "$CFG_PATH"
[General]
Name = "$BEAMMP_NAME"
Port = $BEAMMP_PORT
AuthKey = "$BEAMMP_AUTH_KEY"
AllowGuests = true
LogChat = true
Debug = false
IP = "::"
Private = $BEAMMP_PRIVATE
InformationPacket = true
MaxCars = 2
MaxPlayers = $BEAMMP_MAX_PLAYERS
Map = "$BEAMMP_MAP"
Description = "BeamMP Server"
ResourceFolder = "Resources"

[Misc]
ImScaredOfUpdates = false
SendErrorsShowMessage = true
SendErrors = true
EOF
  echo "Created $CFG_PATH"
else
  echo "Existing $CFG_PATH preserved."
fi

# Running the installer through sudo leaves files owned by root; the service
# itself runs as $USER_NAME, so restore ownership before starting it.
if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then
  OWNER_GROUP="$(id -gn "$USER_NAME" 2>/dev/null || echo "$USER_NAME")"
  chown -R "$USER_NAME:$OWNER_GROUP" "$BEAMMP_DIR"
fi

echo "[4/5] Creating systemd service $BEAMMP_SERVICE.service (running in screen)..."
cat <<EOF | sudo tee "/etc/systemd/system/$BEAMMP_SERVICE.service" >/dev/null
[Unit]
Description=BeamMP Server
After=network.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$BEAMMP_DIR
ExecStart=/usr/bin/screen -DmS $BEAMMP_SERVICE /bin/sh -c 'exec $BEAMMP_DIR/BeamMP-Server >/dev/null 2>&1'
ExecStop=/usr/bin/screen -S $BEAMMP_SERVICE -X quit
TimeoutStartSec=60
TimeoutStopSec=120
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

sudo systemctl daemon-reload
sudo systemctl enable "$BEAMMP_SERVICE"

if grep -q "YOUR_AUTH_KEY_HERE" "$CFG_PATH"; then
  echo ""
  echo "[!] AuthKey is not set yet in $CFG_PATH!"
  echo "    1. Get a key at https://keymaster.beammp.com/"
  echo "    2. Put it into AuthKey = \"...\" inside $CFG_PATH"
  echo "    3. Start server: sudo systemctl start $BEAMMP_SERVICE"
else
  sudo systemctl restart "$BEAMMP_SERVICE"
  echo "[OK] $BEAMMP_SERVICE started!"
fi

echo "[5/5] Opening firewall port $BEAMMP_PORT (if ufw is active)..."
if command -v ufw >/dev/null 2>&1 && sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow "$BEAMMP_PORT/tcp" >/dev/null || true
  sudo ufw allow "$BEAMMP_PORT/udp" >/dev/null || true
fi

if [ "$WITH_DASHBOARD" = "1" ]; then
  echo ""
  echo "=== Launching Dashboard & KunetskaEvents Installer ==="
  bash "$REPO_DIR/deploy/install.sh" "$BEAMMP_DIR"
  if ! grep -q "YOUR_AUTH_KEY_HERE" "$CFG_PATH"; then
    echo "Restarting $BEAMMP_SERVICE to load KunetskaEvents..."
    sudo systemctl restart "$BEAMMP_SERVICE"
  fi
fi

echo ""
echo "[OK] BeamMP Server setup complete in $BEAMMP_DIR"
