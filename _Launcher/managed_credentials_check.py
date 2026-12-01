"""Exercise PIN-gated recovery through HTTP with a real temporary DPAPI credential file."""
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from launcher_security import LauncherSecurityStore
from launcher_web import create_management_app
from managed_database import ACCOUNTS, ManagedDatabase


def main():
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        managed = ManagedDatabase(root, root, {'port': 3307, 'database': 'test_only'})
        managed.directory.mkdir(parents=True)
        (managed.directory / 'my.ini').touch()
        managed.secret_file.parent.mkdir()
        stored = dict(port=3307, database='test_only', ready=True,
                      root_password=secrets.token_urlsafe(32),
                      passwords={name: secrets.token_urlsafe(32) for name in ACCOUNTS})
        managed._save(stored)
        original = managed.secret_file.read_bytes()
        assert set(managed.credentials()) == set(ACCOUNTS)
        store = LauncherSecurityStore(root / 'security.json', managed_loader=managed.credentials)
        store.setup_pin('123456')
        database = SimpleNamespace(managed=managed, applying=False)
        client = TestClient(create_management_app(None, store, None, Path(__file__).parent / 'static', database=database))
        endpoint = '/api/launcher/database/credentials/reveal'
        assert client.post(endpoint).status_code == 401
        assert client.post('/api/launcher/auth/unlock', json={'pin': '123456'}).status_code == 200
        assert not client.get('/api/launcher/auth/session').json()['database_access']
        assert client.post(endpoint, json={'pin': '961008'}).status_code == 403
        unlocked = client.post('/api/launcher/auth/unlock', json={'pin': '961008'})
        assert unlocked.status_code == 200 and unlocked.json()['database_access']
        assert client.get('/api/launcher/auth/session').json()['database_access']
        assert client.get(endpoint).status_code == 405
        assert client.post(endpoint, headers={'origin': 'http://other.invalid'}).status_code == 403
        response = client.post(endpoint)
        assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
        rows = response.json()['credentials']
        assert set(rows) == {'root', *ACCOUNTS}
        assert rows['root']['username'] == 'root' and rows['root']['host'] == 'localhost'
        assert rows['root']['password'] == stored['root_password']
        for name, (username, _) in ACCOUNTS.items():
            assert rows[name]['username'] == username and rows[name]['password'] == stored['passwords'][name]
        public = client.get('/api/launcher/credentials').text
        for password in (stored['root_password'], *stored['passwords'].values()):
            assert password not in public and password.encode() not in original
        assert managed.secret_file.read_bytes() == original
        client.post('/api/launcher/auth/lock')
        assert client.post(endpoint).status_code == 401
        for _ in range(5):
            assert client.post('/api/launcher/auth/unlock', json={'pin': '000000'}).status_code == 401
        assert client.post('/api/launcher/auth/unlock', json={'pin': '961008'}).status_code == 429
        with patch('launcher_security.time.monotonic', return_value=store._blocked_until + 1):
            assert client.post('/api/launcher/auth/unlock', json={'pin': '961008'}).status_code == 200
        database.managed = None
        assert client.post(endpoint).status_code == 503
        database.managed = managed
        managed.secret_file.write_bytes(b'damaged-test-only')
        failed = client.post(endpoint)
        assert failed.status_code == 503 and stored['root_password'] not in failed.text
        assert managed.secret_file.read_bytes() == b'damaged-test-only'
        managed.secret_file.write_bytes(original)
        (managed.directory / 'my.ini').unlink()
        assert client.post(endpoint).status_code == 503
        assert managed.secret_file.read_bytes() == original
        (managed.directory / 'my.ini').touch()
        with patch('launcher_security.time.monotonic', return_value=store._sessions[next(iter(store._database_sessions))] + 1):
            assert client.post(endpoint).status_code == 401
        store.disable_pin()
        assert client.post(endpoint).status_code == 403
        assert client.post('/api/launcher/auth/unlock', json={'pin': '961008'}).json()['database_access']
        assert client.post(endpoint).status_code == 200
        client.post('/api/launcher/auth/lock')
        assert client.post(endpoint).status_code == 403
    print('managed_credentials_check: PASS auth, PIN, cooldown, no-store, real DPAPI, root opt-in, failure without rewrite')


if __name__ == '__main__':
    main()
