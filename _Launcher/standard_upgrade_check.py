"""Exercise the real upgrade config script and credential store without installing services."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from launcher_security import DATABASE_SERVICES, LauncherSecurityStore
from sd_sma_launcher import service_with_launcher_credential


def main():
    launcher = Path(__file__).resolve().parent
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        package = root / 'package'
        (package / '_Launcher').mkdir(parents=True)
        defaults = json.loads((launcher / 'launcher_config.json').read_text(encoding='utf-8'))
        defaults['managed_database']['enabled'] = True
        (package / '_Launcher/launcher_config.json').write_text(json.dumps(defaults), encoding='utf-8')
        data = root / 'data'
        config = data / 'runtime/launcher_config.json'
        config.parent.mkdir(parents=True)
        command = ['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                   str(launcher / 'installer/Update-SD_SMA-LauncherConfig.ps1'),
                   '-ProgramRoot', str(package), '-DataRoot', str(data)]
        env = {key: value for key, value in os.environ.items() if key.lower() != 'psmodulepath'}
        subprocess.run(command, check=True, capture_output=True, env=env)
        assert json.loads(config.read_text()) == defaults
        security = data / 'secrets/launcher_security.json'
        security.parent.mkdir()
        legacy = dict(version=1, pin_mode='disabled', credentials='invalid legacy credentials', assignments=23)
        security.write_text(json.dumps(legacy), encoding='utf-8')
        old = dict(management={'port': 18090}, services=[{'name': 'report_copy', 'port': 18094}], custom='keep')
        config.write_text(json.dumps(old), encoding='utf-8')
        original = config.read_bytes()
        subprocess.run(command, check=True, capture_output=True, env=env)
        updated = json.loads(config.read_text())
        assert updated == dict(
            old,
            required_imports=defaults['required_imports'],
            managed_database=dict(defaults['managed_database'], configuration_required=True),
        )
        assert (data / 'backups/standard-upgrade/launcher_config.json').read_bytes() == original
        assert (data / 'backups/standard-upgrade/launcher_security.json').read_bytes() == security.read_bytes()
        upgraded = config.read_bytes()
        subprocess.run(command, check=True, capture_output=True, env=env)
        assert config.read_bytes() == upgraded
        stale = dict(updated, required_imports=defaults['required_imports'] + [{'package': 'opcua', 'import': 'opcua'}])
        config.write_text(json.dumps(stale), encoding='utf-8')
        subprocess.run(command, check=True, capture_output=True, env=env)
        assert json.loads(config.read_text())['required_imports'] == defaults['required_imports']
        store = LauncherSecurityStore(security, database_configuration_required=True,
                                      managed_loader=lambda: (_ for _ in ()).throw(AssertionError('used old/default database')))
        assert store.database_configuration_required and not store.load_error
        assert store.public_credentials()['credentials'] == []
        for name in DATABASE_SERVICES:
            try:
                service_with_launcher_credential({'name': name}, store)
            except RuntimeError as error:
                assert str(error) == '请重新配置数据库'
            else:
                raise AssertionError('Unconfigured service could start with a legacy/default database')
        assert service_with_launcher_credential({'name': 'report_copy'}, store) == {'name': 'report_copy'}
        assert security.read_text() == json.dumps(legacy)
        snapshot = store.database_snapshot()
        credential = dict(id='new', engine='mysql', host='127.0.0.1', port=3306, username='test',
                          database='test', password='test-only')
        store.apply_database_binding(dict(mode='external', external_credential_id='new'), credential)
        assert not store.database_configuration_required
        reloaded = LauncherSecurityStore(security, database_configuration_required=True)
        assert not reloaded.database_configuration_required
        assert reloaded.credential_for_service('collector_web') == credential
        store.restore_database(snapshot)
        assert store.database_configuration_required
        for content in ('invalid-json', '[]', '42', 'null'):
            config.write_text(content, encoding='utf-8')
            result = subprocess.run(command, capture_output=True, env=env)
            assert result.returncode != 0 and config.read_text() == content
    print('standard_upgrade_check: fresh install, legacy config/credential isolation, backup, repeat upgrade, apply/restart/rollback passed')


if __name__ == '__main__':
    main()
