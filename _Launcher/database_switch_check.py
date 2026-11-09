"""Exercise real switching/store/supervisor and SQLite draining; substitute only process and remote I/O."""
import asyncio
from datetime import datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / '_Prj/SD_SMA_COMMON'), str(ROOT / '_Prj/SD_SMA_DATA_COLLECTOR')]
from database.db_manager import DatabaseManager
from database.data_storage import DataStorageProcessor
from database.persistent_queue import PersistentQueueStore
from sd_sma_common.database_control import pending_outbox
from launcher_database import DatabaseController
from launcher_security import LauncherSecurityStore, DATABASE_SERVICES
from launcher_supervisor import ServiceSupervisor
from sd_sma_launcher import service_with_launcher_credential
from web_config.collector_host import CollectorHost


async def check_drain(directory):
    for persistent in (False, True):
        db = DatabaseManager(dict(type='sqlite', name=str(directory / f'data-{persistent}.db')))
        assert db.connect()
        processor = DataStorageProcessor(db, persistent_queue_config=dict(enabled=persistent, path=str(directory / 'outbox.db')))
        processor.group_data_points['Data_Test'] = ['Value']
        processor.group_partition_interval_years['Data_Test'] = 0
        assert processor.initialize_tables_for_runtime()
        record = dict(group_name='Data_Test', collection_time=datetime.now(), data={'Value': {'value': 'old-target'}})
        processor.add_data(record)
        await processor.start_processing()
        state = await processor.drain_for_database_switch()
        assert not state['queue_size'] and not state['retry_queue_size'] and not state['outbox_pending_size']
        assert db.execute_query('SELECT Value FROM Data_Test') == [('old-target',)]
        db.disconnect()
        db.db_config['name'] = str(directory)
        db.engine = db._create_engine(f'sqlite:///{directory}')
        processor.add_data(record)
        state = await processor.drain_for_database_switch()
        assert state['retry_queue_size'] + state['dead_letter_queue_size'] + state['outbox_retry_size'] > 0
        if persistent:
            assert any(pending_outbox(directory / 'outbox.db').values())
            processor.persistent_store.close()
        else:
            await check_host_stop(processor, directory)
        db.disconnect()
    print('PASS real storage: memory and persistent queues drain to old SQLite; failures retain rows')


async def check_host_stop(processor, directory):
    class RuntimeBoundary:
        def __init__(self, *args, **kwargs):
            self.storage_processor = processor
            self.running = False

        async def initialize(self):
            return True

        async def start(self):
            self.running = True
            while self.running:
                await asyncio.sleep(.01)

        async def stop(self):
            self.running = False

    (directory / 'host.json').write_text('{}', encoding='utf-8')
    host = CollectorHost()
    with patch('web_config.collector_host.DataCollectionSystem', RuntimeBoundary):
        await host.start('host.json', directory)
        for _ in range(100):
            if host.phase == 'running':
                break
            await asyncio.sleep(.01)
        await host.stop()
        assert host.database_state()['storage']['retry_queue_size'] > 0
        try:
            await host.start('host.json', directory)
        except RuntimeError as error:
            assert '上次采集仍有内存待写任务' in str(error)
        else:
            raise AssertionError('Normal host stop discarded failed in-memory rows')


class Process:
    def __init__(self):
        self.pid = 123456789
        self.code = None

    def poll(self):
        return self.code


class BoundaryController(DatabaseController):
    def rpc(self, name, action='', body=None):
        if name == 'db_admin' and action == 'pause' and self.busy:
            raise RuntimeError('busy database task')
        if action:
            return dict(storage={'queue_size': self.pending}, outboxes={}, held=action != 'resume')
        return dict(connected=not self.unavailable, target=self.runtime[name],
                    running=False, filename='', phase='idle', task_active=False, storage={}, tools_available=True)


def check_switch(directory):
    for fault in ('none', 'preflight', 'busy', 'memory', 'start', 'rollback', 'stopped',
                  'pending', 'processing', 'retry', 'dead_letter', 'unconfigured', 'unconfigured-start'):
        folder = directory / fault
        folder.mkdir()
        store = LauncherSecurityStore(folder / 'security.json', database_configuration_required=fault.startswith('unconfigured'))
        old = dict(id='old', host='example.invalid', port=3306, database='old_db', username='root', password='test-only')
        if store.database_configuration_required:
            store.disable_pin()
        else:
            store.upsert_credential(old)
            store.apply_database_binding(dict(mode='external', external_credential_id='old'))
        runtime = {}
        fail_start = []
        def start(service):
            name = service['name']
            credential = store.credential_for_service(name)
            if name == 'collector_web' and fault.startswith('unconfigured'):
                assert service['env']['SD_SMA_DATABASE_SWITCH_HOLD'] == 'initial'
            if fail_start and name == 'query_web' and (credential['database'] == 'new_db' or fault == 'rollback'):
                raise RuntimeError('injected process start failure')
            runtime[name] = DatabaseController._target(credential) if credential else None
            assert 'SD_SMA_DB_PASSWORD' in service_with_launcher_credential(service, store).get('env', {}) or name == 'report_copy'
            return SimpleNamespace(process=Process())
        supervisor = ServiceSupervisor([dict(name=name, port=0) for name in (*DATABASE_SERVICES, 'report_copy')],
                                       folder / 'services.json', start_process=start,
                                       stop_process=lambda process: setattr(process.process, 'code', 0),
                                       health_check=lambda service: True, poll_interval_seconds=0.005, max_restarts=0)
        supervisor.database_configuration_required(store.database_configuration_required)
        supervisor.start()
        import time
        for _ in range(100):
            if all(row['state'] == 'running' for row in supervisor.status()['services']):
                break
            time.sleep(0.01)
        if fault == 'stopped':
            supervisor.stop_for_database(['query_web'])
        controller = BoundaryController(store, supervisor, folder, folder)
        controller.runtime = runtime
        controller.busy = fault == 'busy'
        controller.pending = int(fault == 'memory')
        controller.unavailable = False
        outbox = None
        if fault in ('pending', 'processing', 'retry', 'dead_letter'):
            outbox = PersistentQueueStore(str(folder / 'outbox.db'))
            record_id = outbox.enqueue({'group_name': 'retained-old-task'})
            if fault == 'processing':
                outbox.mark_processing([record_id])
            elif fault == 'retry':
                outbox.mark_retry([record_id], 'test-only', 3600)
            elif fault == 'dead_letter':
                outbox.mark_dead_letter([record_id], 'test-only')
            (folder / 'collector.json').write_text(json.dumps({'persistent_queue': {'enabled': True, 'path': outbox.path}}), encoding='utf-8')
        initial = store.path.read_bytes()
        if fault in ('start', 'rollback', 'unconfigured-start'):
            fail_start.append(True)
        payload = dict(mode='external', credential=dict(host='example.invalid', port=3308, database='new_db',
                                                       username='operator', password='new-test-only'))
        try:
            with patch('launcher_database.connection_preflight', return_value={'ok': fault != 'preflight'}):
                result = controller.apply(payload)
            if fault in ('none', 'stopped', 'unconfigured'):
                assert result['ok'], result
                assert store.credential_for_service('collector_web')['database'] == 'new_db'
                assert not store.database_configuration_required
                if fault == 'unconfigured':
                    assert all(row['connected'] for row in result['services'].values())
            else:
                assert not result['ok'], result
                assert json.loads(store.path.read_bytes()) == json.loads(initial), result
                if fault in ('start', 'rollback', 'unconfigured-start'):
                    assert result['rollback']['ok'] == (fault in ('start', 'unconfigured-start')), result
            states = {row['name']: row for row in supervisor.status()['services']}
            assert states['report_copy']['state'] == 'running'
            if fault == 'stopped':
                assert not states['query_web']['desired_running'] and states['query_web']['pid'] is None
            if outbox:
                assert pending_outbox(Path(outbox.path)) == {fault: 1}
            if fault == 'unconfigured-start':
                assert store.database_configuration_required
                fail_start.clear()
                with patch('launcher_database.connection_preflight', return_value={'ok': True}):
                    result = controller.apply(payload)
                assert result['ok'] and len(result['services']) == 3, result
        finally:
            supervisor.shutdown()
            if outbox:
                outbox.close()
    print('PASS real apply/supervisor/store: candidate failure, busy, memory backlog, start failure, rollback failure, stopped service')


def check_stopped_managed_service(directory):
    class ManagedBoundary:
        ready = False

        def credentials(self):
            return {name: dict(engine='mysql', host='127.0.0.1', port=3307, database='sd_sma', username=name,
                               password='test-only', managed_storage=True) for name in DATABASE_SERVICES}

        def start_installed_service(self):
            self.started = True

        def wait_ready(self, credential, timeout):
            assert self.started and credential['managed_storage'] and timeout == 5
            self.ready = True

    store = LauncherSecurityStore(directory / 'stopped-managed-security.json')
    store.disable_pin()
    original = store.path.read_bytes()
    managed = ManagedBoundary()
    supervisor = SimpleNamespace(status=lambda: {'services': [dict(name='db_admin', state='stopped')]})
    controller = DatabaseController(store, supervisor, directory, directory, managed)

    def connected(credential, required):
        assert managed.ready, 'Connection test ran before the stopped managed service was ready'
        return dict(ok=True)

    with patch('launcher_database.connection_preflight', side_effect=connected):
        assert controller.test({'mode': 'managed'})['ok']
    assert store.path.read_bytes() == original
    print('PASS managed preflight starts the installed service before testing, without applying a binding')


def main():
    with TemporaryDirectory() as temporary:
        directory = Path(temporary)
        asyncio.run(check_drain(directory))
        check_switch(directory)
        check_stopped_managed_service(directory)
    print('database_switch_check: all assertions passed')


if __name__ == '__main__':
    main()
