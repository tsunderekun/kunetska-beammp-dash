"""Regression checks for the bare-metal and Docker installers."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = ROOT / 'deploy' / 'install.sh'
BARE_SH = ROOT / 'deploy' / 'install_beammp_server.sh'
DOCKERFILE = ROOT / 'deploy' / 'docker' / 'Dockerfile'
COMPOSE = ROOT / 'deploy' / 'docker' / 'docker-compose.yml'
ENTRYPOINT = ROOT / 'deploy' / 'docker' / 'entrypoint.sh'


class DeployInstallTests(unittest.TestCase):
    def test_install_sh_opens_dashboard_port_when_ufw_is_active(self):
        text = INSTALL_SH.read_text(encoding='utf-8')
        self.assertIn('sudo ufw allow "$DASHBOARD_PORT/tcp"', text)
        self.assertIn('grep -q "Status: active"', text)

    def test_scratch_installer_restarts_server_after_dashboard_install(self):
        text = BARE_SH.read_text(encoding='utf-8')
        block = text[text.index('if [ "$WITH_DASHBOARD" = "1" ]; then'):]
        self.assertIn('bash "$REPO_DIR/deploy/install.sh" "$BEAMMP_DIR"', block)
        self.assertIn('sudo systemctl restart "$BEAMMP_SERVICE"', block)
        self.assertIn('YOUR_AUTH_KEY_HERE', block)

    def test_docker_keeps_panel_backups_inside_dashboard_volume(self):
        dockerfile = DOCKERFILE.read_text(encoding='utf-8')
        compose = COMPOSE.read_text(encoding='utf-8')
        self.assertIn(
            'KUNETSKA_BACKUPS_DIR=/opt/beammp-dashboard/data/backups', dockerfile)
        self.assertIn('dashboard-data:/opt/beammp-dashboard/data', compose)
        self.assertIn('/opt/beammp-dashboard/data', ENTRYPOINT.read_text(encoding='utf-8'))

    def test_docker_zip_contains_all_client_mod_folders(self):
        dockerfile = DOCKERFILE.read_text(encoding='utf-8')
        self.assertIn(
            'zip -rq /opt/beammp-seed/Resources/Client/KunetskaEvents.zip '
            'scripts lua art ui settings', dockerfile)

    def test_dashboard_service_allows_installer_user_by_default(self):
        text = BARE_SH.read_text(encoding='utf-8')
        install = INSTALL_SH.read_text(encoding='utf-8')
        service = (ROOT / 'deploy' / 'beammp-dashboard.service.example').read_text(encoding='utf-8')
        self.assertIn('DASHBOARD_ALLOWED_USERS="${DASHBOARD_ALLOWED_USERS:-$USER_NAME}"', install)
        self.assertIn('Environment=DASHBOARD_ALLOWED_USERS=$DASHBOARD_ALLOWED_USERS', install)
        self.assertIn('Environment=DASHBOARD_ALLOWED_USERS=YOUR_USER', service)
        self.assertIn('SUDO_USER', text)

    def test_sudo_install_restores_ownership_for_service_user(self):
        for path in (INSTALL_SH, BARE_SH):
            text = path.read_text(encoding='utf-8')
            self.assertIn('if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != "root" ]; then', text)
            self.assertIn('chown -R "$USER_NAME:$OWNER_GROUP"', text)

    def test_linux_server_asset_selection_matches_os_and_arch(self):
        text = BARE_SH.read_text(encoding='utf-8')
        self.assertIn('/etc/os-release', text)
        self.assertIn('BeamMP-Server.${OS_ASSET}.${ARCH_PAT}', text)
        self.assertIn('ubuntu.${OS_VERSION}', text)
        self.assertIn('debian.${OS_VERSION%%.*}', text)
        self.assertIn('BeamMP-Server\\\\.(ubuntu|debian)', text)
        self.assertNotIn('BeamMP-Server.exe', text)
        dockerfile = DOCKERFILE.read_text(encoding='utf-8')
        self.assertIn('. /etc/os-release', dockerfile)
        self.assertIn('BeamMP-Server.${os_asset}.${arch}', dockerfile)
        self.assertIn('BeamMP-Server\\\\.(ubuntu|debian)', dockerfile)
        self.assertNotIn('BeamMP-Server.exe', dockerfile)


if __name__ == '__main__':
    unittest.main()
