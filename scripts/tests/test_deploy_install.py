"""Regression checks for the bare-metal and Docker installers."""
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from dashboard import mod_versions
from scripts import build_client_zip as builder

ROOT = Path(__file__).resolve().parents[2]
INSTALL_SH = ROOT / 'deploy' / 'install.sh'
BARE_SH = ROOT / 'deploy' / 'install_beammp_server.sh'
DOCKERFILE = ROOT / 'deploy' / 'docker' / 'Dockerfile'
COMPOSE = ROOT / 'deploy' / 'docker' / 'docker-compose.yml'
ENTRYPOINT = ROOT / 'deploy' / 'docker' / 'entrypoint.sh'
BUILDER = ROOT / 'scripts' / 'build_client_zip.py'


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

    def test_docker_zip_uses_shared_builder_with_version_metadata(self):
        dockerfile = DOCKERFILE.read_text(encoding='utf-8')
        self.assertIn('COPY scripts/build_client_zip.py /tmp/build_client_zip.py', dockerfile)
        self.assertIn('python3 /tmp/build_client_zip.py', dockerfile)
        self.assertIn('--source /tmp/client', dockerfile)
        self.assertIn(
            '--modules /opt/beammp-seed/Resources/Server/KunetskaEvents/modules.json',
            dockerfile)
        self.assertIn('/opt/beammp-seed/Resources/Client/KunetskaEvents.zip', dockerfile)
        self.assertNotIn('zip -rq', dockerfile)

    def test_install_sh_uses_shared_builder_with_version_metadata(self):
        text = INSTALL_SH.read_text(encoding='utf-8')
        self.assertIn('CLIENT_ZIP="$BEAMMP_DIR/Resources/Client/KunetskaEvents.zip"', text)
        self.assertIn('"$REPO_DIR/scripts/build_client_zip.py"', text)
        self.assertIn('--source "$REPO_DIR/plugins/client/KunetskaEvents"', text)
        self.assertIn(
            '--modules "$REPO_DIR/plugins/server/KunetskaEvents/modules.json"', text)
        self.assertNotIn('zip -rq', text)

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


class ClientZipBuilderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.source = self.root / 'client'
        (self.source / 'scripts' / 'KunetskaEvents').mkdir(parents=True)
        (self.source / 'lua' / 'ge' / 'extensions').mkdir(parents=True)
        (self.source / 'settings').mkdir(parents=True)
        (self.source / 'scripts' / 'KunetskaEvents' / 'modScript.lua').write_text('-- mod\n', encoding='utf-8')
        (self.source / 'lua' / 'ge' / 'extensions' / 'kunetskaEvents.lua').write_text('-- client\n', encoding='utf-8')
        (self.source / 'settings' / 'input.diff').write_text('diff\n', encoding='utf-8')
        self.modules = self.root / 'modules.json'
        self.modules.write_text(json.dumps({'bundle_version': '9.8.7'}), encoding='utf-8')

    def test_cli_embeds_metadata_without_mutating_source(self):
        output = self.root / 'out' / 'KunetskaEvents.zip'
        result = subprocess.run(
            [sys.executable, str(BUILDER), '--source', str(self.source),
             '--modules', str(self.modules), str(output)],
            check=True, capture_output=True, text=True)
        self.assertEqual(result.stdout, '')
        self.assertTrue(output.is_file())
        self.assertFalse((self.source / 'info.json').exists())
        with zipfile.ZipFile(output) as archive:
            names = set(archive.namelist())
            metadata = json.loads(archive.read('info.json').decode('utf-8'))
        self.assertEqual(metadata, {'name': 'KunetskaEvents', 'version': '9.8.7'})
        self.assertTrue({'scripts/KunetskaEvents/modScript.lua', 'lua/ge/extensions/kunetskaEvents.lua',
                         'settings/input.diff'} <= names)
        self.assertFalse(any(name.startswith('/') or '..' in name.split('/') for name in names))
        self.assertEqual(mod_versions.read_zip_info(str(output)),
                         {'version': '9.8.7', 'author': '', 'title': 'KunetskaEvents'})

    def test_atomic_failure_keeps_existing_archive(self):
        output = self.root / 'KunetskaEvents.zip'
        output.write_bytes(b'previous')
        bad_manifest = self.root / 'bad_modules.json'
        for content in ('not json', '{}', '{"bundle_version": ""}',
                        '{"bundle_version": 12}', '{"bundle_version": "' + '9' * 81 + '"}'):
            with self.subTest(content=content):
                bad_manifest.write_text(content, encoding='utf-8')
                with self.assertRaises(ValueError):
                    builder.build_client_zip(
                        output, source_dir=self.source, modules_path=bad_manifest)
                self.assertEqual(output.read_bytes(), b'previous')
                leftovers = [p.name for p in self.root.iterdir()
                             if p.name.startswith('.KunetskaEvents.zip.')]
                self.assertEqual(leftovers, [])
        failed = subprocess.run(
            [sys.executable, str(BUILDER), '--source', str(self.source),
             '--modules', str(bad_manifest), str(output)],
            capture_output=True, text=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('bundle_version', failed.stderr)
        self.assertEqual(output.read_bytes(), b'previous')

    def test_write_error_preserves_archive_and_removes_temporary_file(self):
        output = self.root / 'KunetskaEvents.zip'
        output.write_bytes(b'previous')
        with mock.patch.object(zipfile.ZipFile, 'write', side_effect=OSError('write failed')):
            with self.assertRaisesRegex(OSError, 'write failed'):
                builder.build_client_zip(output, self.source, self.modules)
        self.assertEqual(output.read_bytes(), b'previous')
        self.assertEqual(list(self.root.glob('.KunetskaEvents.zip.*')), [])

    def test_incomplete_client_cannot_replace_existing_zip(self):
        output = self.root / 'KunetskaEvents.zip'
        output.write_bytes(b'previous')
        (self.source / 'scripts/KunetskaEvents/modScript.lua').unlink()
        with self.assertRaisesRegex(ValueError, 'modScript.lua'):
            builder.build_client_zip(output, self.source, self.modules)
        self.assertEqual(output.read_bytes(), b'previous')

    def test_output_cannot_include_itself(self):
        with self.assertRaisesRegex(ValueError, 'outside'):
            builder.build_client_zip(self.source / 'lua/client.zip', self.source, self.modules)

    def test_repository_builder_reads_modules_bundle_version(self):
        modules = ROOT / 'plugins' / 'server' / 'KunetskaEvents' / 'modules.json'
        expected = json.loads(modules.read_text(encoding='utf-8'))['bundle_version']
        self.assertEqual(builder.read_bundle_version(modules), expected)
        output = self.root / 'repo.zip'
        builder.build_client_zip(output)
        self.assertFalse((ROOT / 'plugins' / 'client' / 'KunetskaEvents' / 'info.json').exists())
        self.assertEqual(mod_versions.read_zip_info(str(output))['version'], expected)


if __name__ == '__main__':
    unittest.main()
