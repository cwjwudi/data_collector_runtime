"""Offline checks for path relocation, WAL archives and bounded collector shutdown."""
from __future__ import annotations

import asyncio
import hashlib
import time
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
COLLECTOR = ROOT / '_Prj/SD_SMA_DATA_COLLECTOR'
sys.path[:0] = [str(ROOT / '_Prj/SD_SMA_COMMON'), str(COLLECTOR)]

from database.data_storage import DataStorageProcessor
from database.db_manager import DatabaseManager
from database.persistent_queue import PersistentQueueStore
from runtime_migration import migrate_runtime
from sd_sma_common.database_control import archive_outbox, collector_outboxes, collector_pending_outboxes
from sd_sma_common.runtime_paths import recovery_outbox, sqlite_name


def check_migration(root: Path):
    data = root / 'ProgramData/SmartData'
    old_data = data / 'SD SMA'
    program = root / 'Program Files/SmartData'
    old_program = program / 'SD SMA'
    collector = old_program / '_Prj/SD_SMA_DATA_COLLECTOR'
    configs = old_data / 'config/collector'
    configs.mkdir(parents=True)
    old_queue = collector / 'runtime/queue/legacy.db'
    old_queue.parent.mkdir(parents=True)
    old_sqlite = collector / 'legacy.sqlite'
    with closing(sqlite3.connect(old_sqlite)) as db, db:
        db.execute('CREATE TABLE retained(value)')
        db.execute('INSERT INTO retained VALUES (42)')
    raw = dict(persistent_queue=dict(enabled=True, path=str(old_queue)),
               database=dict(type='sqlite', name='legacy.sqlite'))
    (configs / 'a.json').write_text(json.dumps(raw), encoding='utf-8')
    raw['persistent_queue']['path'] = 'runtime/queue/legacy.db'
    (configs / 'b.json').write_text(json.dumps(raw), encoding='utf-8')
    secret = old_data / 'secrets/machine.dpapi'
    secret.parent.mkdir()
    secret.write_bytes(b'machine-bound-fixture')
    instance = old_data / 'database'
    instance.mkdir()
    (instance / 'my.ini').write_text(f'[mariadbd]\nbasedir="legacy"\ndatadir="{instance.as_posix()}"\nport=3307\n',
                                    encoding='utf-8')
    (instance / 'ibdata1').write_bytes(b'database-fixture')

    # Simulate an unclean close so the only copy of the records lives in the WAL.
    child = subprocess.run([sys.executable, '-B', __file__, str(old_queue)], timeout=20)
    assert child.returncode == 0 and old_queue.with_name('legacy.db-wal').stat().st_size > 0
    destination_secret = data / secret.relative_to(old_data)
    destination_secret.parent.mkdir()
    destination_secret.write_bytes(b'conflict')
    try:
        migrate_runtime(program, data, old_program, old_data)
    except RuntimeError as error:
        assert 'conflict' in str(error)
    else:
        raise AssertionError('Conflicting credentials were not rejected')
    assert destination_secret.read_bytes() == b'conflict'
    assert old_sqlite.is_file() and not (data / 'database/sqlite/legacy.sqlite').exists()
    destination_secret.unlink()

    migrate_runtime(program, data, old_program, old_data)
    migrate_runtime(program, data, old_program, old_data)
    assert destination_secret.read_bytes() == secret.read_bytes()
    ini = (data / 'database/mariadb/my.ini').read_text(encoding='utf-8')
    assert (data / 'database/mariadb').as_posix() in ini and (program / '_Database').as_posix() in ini
    assert (data / 'database/mariadb/ibdata1').read_bytes() == (instance / 'ibdata1').read_bytes()
    os.environ['SD_SMA_DATA_ROOT'] = str(data)
    with closing(sqlite3.connect(sqlite_name('legacy.sqlite'))) as db:
        assert db.execute('SELECT value FROM retained').fetchone() == (42,)

    new_configs = data / 'config/collector'
    rows = collector_outboxes(new_configs, COLLECTOR)
    assert len(rows) == 1 and rows[0]['configs'] == ['a.json', 'b.json']
    row = rows[0]
    assert row['original_path'] == str(old_queue)
    assert row['counts'] == dict(pending=1, processing=1, retry=1, dead_letter=1, completed=1)
    assert row['last_error'] == 'synthetic error'
    assert row['target'] is None and collector_pending_outboxes(new_configs, COLLECTOR) == rows

    # A writer holding the original database prevents retirement; the old queue remains active.
    queue = Path(row['path'])
    with closing(sqlite3.connect(queue)) as locked:
        locked.execute('BEGIN')
        locked.execute('SELECT COUNT(*) FROM outbox_records').fetchone()
        try:
            archive_outbox(row, data / 'backups/queue-archive')
        except (RuntimeError, sqlite3.Error):
            assert queue.is_file() and collector_outboxes(new_configs, COLLECTOR) == rows
        else:
            raise AssertionError('Archived a queue with a live WAL reader')
    archive = archive_outbox(row, data / 'backups/queue-archive')
    metadata = json.loads((archive / 'manifest.json').read_text(encoding='utf-8'))
    assert metadata['counts'] == row['counts'] and metadata['target_status'] == 'unknown'
    assert Path(metadata['retained_path']).is_file() and old_queue.is_file()
    with closing(sqlite3.connect(archive / 'outbox.db')) as db:
        assert db.execute('SELECT COUNT(*) FROM outbox_records').fetchone() == (5,)
    assert not collector_pending_outboxes(new_configs, COLLECTOR)
    assert not queue.exists()
    print('PASS migration and archive: conflicts preserve originals, moved paths retain data and WAL records')


async def check_shutdown(root: Path):
    os.environ['SD_SMA_DATA_ROOT'] = str(root)
    first_cwd = Path.cwd()
    options = dict(enabled=True, path='runtime/queue/drain.db', retry_interval_seconds=0.05)
    try:
        os.chdir(root.parent)
        db = DatabaseManager(dict(type='sqlite', name='target.sqlite'))
        assert db.connect()
        record = dict(group_name='Data_Test', collection_time=datetime.now(), data={'Value': {'value': 'retained'}})
        processor = DataStorageProcessor(db, persistent_queue_config=options)
        processor.group_data_points['Data_Test'] = ['Value']
        processor.group_partition_interval_years['Data_Test'] = 0
        assert processor.initialize_tables_for_runtime()
        delayed = processor.persistent_store.enqueue(record)
        processor.persistent_store.mark_retry([delayed], 'later', 3600)
        processor.add_data(record)
        await processor.start_processing()
        os.chdir(root)
        result = await processor.stop_processing()
        assert result['ok'] and result['counts']['completed'] == 2, result
        assert db.execute_query('SELECT Value FROM Data_Test') == [('retained',), ('retained',)]
        db.disconnect()

        # Write to a real SQLite database opened read-only to exercise database failure.
        uri = (root / 'database/sqlite/target.sqlite').as_uri()
        db.engine = db._create_engine('sqlite:///' + uri + '?mode=ro&uri=true')
        for persistent in (False, True):
            config = root / 'config/collector/test.json'
            config.parent.mkdir(parents=True, exist_ok=True)
            config.write_text(json.dumps({'persistent_queue': options if persistent else {}}), encoding='utf-8')
            processor = DataStorageProcessor(db, persistent_queue_config=options if persistent else None,
                                             recovery_path=recovery_outbox(config))
            processor.group_partition_interval_years['Data_Test'] = 0
            processor.shutdown_flush_timeout_seconds = 0.1
            processor.add_data(record)
            result = await processor.stop_processing()
            assert not result['ok'] and result['remaining'] == 1, result
            rows = collector_pending_outboxes(config.parent, COLLECTOR)
            assert len(rows) == 1 and rows[0]['counts']['retry'] == 1, rows
            if not persistent:
                assert result['recovery'] == rows[0]['path']
                archive_outbox(rows[0], root / 'backups/queue-archive')
        db.disconnect()
    finally:
        os.chdir(first_cwd)
    print('PASS shutdown: delayed retry drained exactly once, SQLite write failure preserved on disk')


def check_mariadb_migration(package: Path, root: Path):
    """Prove a copied MariaDB instance keeps its actual rows and machine credentials."""
    from database_live_check import free_port
    from managed_database_check import TemporaryDatabase
    import pymysql

    data = root / 'SmartData'
    old_data = data / 'SD SMA'
    settings = dict(port=free_port(), database='sd_sma')
    legacy = TemporaryDatabase(package, old_data, settings)
    legacy.directory = old_data / 'database'
    legacy.initialize()
    original_secret = legacy.secret_file.read_bytes()

    for instance, original in ((legacy, True), (TemporaryDatabase(package, data, settings), False)):
        if not original:
            temp = data / 'runtime/temp'
            temp.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, SD_SMA_DATA_ROOT=str(data), TEMP=str(temp), TMP=str(temp))
            launcher = package / '_Launcher/SD_SMA_Launcher.exe'
            subprocess.run([launcher, '--migrate-data', root / 'old-program', old_data],
                           env=env, cwd=root, timeout=60, check=True)
            assert instance.secret_file.read_bytes() == original_secret
            instance.initialize()
        credentials = instance.credentials(include_root=True)['root']
        log_path = root / ('legacy-mariadb.log' if original else 'migrated-mariadb.log')
        with log_path.open('wb') as log:
            process = subprocess.Popen([instance.binary / 'mariadbd.exe', f'--defaults-file={instance.directory / "my.ini"}',
                                        '--console'], stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            instance.wait_ready(credentials)
            with pymysql.connect(host='127.0.0.1', port=credentials['port'], user='root',
                                 password=credentials['password'], database=credentials['database'], autocommit=True) as db:
                with db.cursor() as cursor:
                    if original:
                        cursor.execute('CREATE TABLE retention_probe(value INT)')
                        cursor.execute('INSERT INTO retention_probe VALUES (42)')
                    cursor.execute('SELECT value FROM retention_probe')
                    assert cursor.fetchall() == ((42,),)
                    cursor.execute('SHUTDOWN')
            assert process.wait(timeout=40) == 0
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    assert (legacy.directory / 'my.ini').is_file()
    print('PASS real MariaDB path migration: copied instance, retained DPAPI and identical historical row')


def check_package(package: Path, root: Path):
    """Exercise the actual bytecode payload and Launcher without registering machine services."""
    from database_live_check import call, free_port
    from launcher_security import LauncherSecurityStore
    from opcua import Server

    data = root / 'SmartData'
    temp = data / 'runtime/temp'
    temp.mkdir(parents=True)
    LauncherSecurityStore(data / 'secrets/launcher_security.json').disable_pin()
    env = {key: value for key, value in os.environ.items() if not key.startswith('SD_SMA_')}
    env.update(SD_SMA_DATA_ROOT=str(data), SD_SMA_INSTALLED='1', TEMP=str(temp), TMP=str(temp))
    launcher = package / '_Launcher/SD_SMA_Launcher.exe'
    subprocess.run([launcher, '--prepare-runtime'], env=env, cwd=root, timeout=60, check=True)

    def program_files():
        result = {}
        for file in package.rglob('*'):
            if file.is_file():
                result[file.relative_to(package)] = (file.stat().st_mtime_ns, hashlib.sha256(file.read_bytes()).digest())
        return result

    before = program_files()
    assert not any(path.suffix.lower() in {'.db', '.sqlite', '.sqlite3', '.db-shm', '.db-wal', '.log'}
                   for path in before if path.parts[0] in {'_Launcher', '_Prj', 'config', 'runtime', 'logs'})
    config = json.loads((package / '_Launcher/launcher_config.json').read_text(encoding='utf-8-sig'))
    config['managed_database']['enabled'] = False
    config['management']['port'] = management = free_port()
    for service in config['services']:
        service['port'] = free_port()
    collector = next(service['port'] for service in config['services'] if service['name'] == 'collector_web')
    config_path = data / 'launcher-fixture.json'
    config_path.write_text(json.dumps(config), encoding='utf-8')

    plc = Server()
    plc_port = free_port()
    plc.set_endpoint(f'opc.tcp://127.0.0.1:{plc_port}')
    namespace = plc.register_namespace('runtime-upgrade-check')
    value = plc.get_objects_node().add_variable(namespace, 'Value', 'retained')
    plc.start()
    try:
        with (root / 'launcher.log').open('wb') as log:
            process = subprocess.Popen([launcher, '--config', config_path, '--no-browser'], env=env, cwd=root,
                                       stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    state = call(management, '/api/launcher/status')
                    if all(row['state'] == 'running' for row in state['services']):
                        break
                except OSError:
                    pass
                time.sleep(.2)
            else:
                raise AssertionError((root / 'launcher.log').read_text(encoding='utf-8', errors='replace'))
            assert not list((data / 'runtime/queue').glob('*.db'))
            payload = dict(
                points=[dict(name='Value', path=value.nodeid.to_string(), datatype='string', description='fixture')],
                groups=[dict(name='Data_Runtime', interval_seconds=.1, trigger='time', description='fixture',
                             data_points=['Value'], batch_insert_size=100, partition_interval_years=0)],
                communications=[dict(name='plc', type='opcua', host='127.0.0.1', port=plc_port)],
                connections=[dict(name='plc', communication='plc', data_groups=['Data_Runtime'])],
                database=dict(type='sqlite', name='runtime.sqlite', data_groups=['Data_Runtime']),
                persistent_queue=dict(enabled=True, path='runtime/queue/check.db'),
            )
            for action in ('write', 'export'):
                saved = call(collector, '/api/config/' + action, dict(filename='check.json', payload=payload))
                assert Path(saved['path']).is_relative_to(data / 'config')
            call(collector, '/api/collector/start', {'filename': 'check.json'})
            for _ in range(120):
                status = call(collector, '/api/collector/status')
                if (status.get('snapshot') or {}).get('storage', {}).get('queue_size', 0):
                    break
                time.sleep(.1)
            else:
                raise AssertionError(f'No packaged collection: {status}')
            subprocess.run([launcher, '--request-stop'], env=env, cwd=root, timeout=60, check=True)
            assert process.wait(timeout=80) == 0
            with closing(sqlite3.connect(data / 'database/sqlite/runtime.sqlite')) as db:
                assert db.execute('SELECT COUNT(*) FROM Data_Runtime').fetchone()[0] > 0
            with closing(sqlite3.connect(data / 'runtime/queue/check.db')) as queue:
                assert queue.execute('SELECT DISTINCT status FROM outbox_records').fetchall() == [('completed',)]
            assert program_files() == before, 'Runtime modified the program files'
        finally:
            if process.poll() is None:
                (data / 'runtime/launcher.stop').touch()
                try:
                    process.wait(timeout=70)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=10)
    finally:
        plc.stop()
    print('PASS package: four services, OPC UA capture, config write/export, SQLite drain and identical program hashes')


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--package':
        with TemporaryDirectory() as temporary:
            package = Path(sys.argv[2]).resolve()
            root = Path(temporary)
            check_package(package, root / 'cycle')
            migration = root / 'migration'
            migration.mkdir()
            check_mariadb_migration(package, migration)
        raise SystemExit(0)
    if len(sys.argv) > 1:
        store = PersistentQueueStore(sys.argv[1])
        for status in ('pending', 'processing', 'retry', 'dead_letter', 'completed'):
            key = store.enqueue({'group_name': 'fixture'})
            if status == 'processing':
                store.mark_processing([key])
            elif status == 'retry':
                store.mark_retry([key], 'earlier', 300)
            elif status == 'dead_letter':
                store.mark_dead_letter([key], 'synthetic error')
            elif status == 'completed':
                store.mark_completed([key])
        os._exit(0)
    with TemporaryDirectory() as temporary:
        check_migration(Path(temporary))
        isolated = Path(temporary) / 'shutdown'
        isolated.mkdir()
        asyncio.run(check_shutdown(isolated))
