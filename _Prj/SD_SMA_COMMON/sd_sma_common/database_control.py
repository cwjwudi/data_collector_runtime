"""Small internal database-switch contract shared by the three database services."""
import os
import json
from datetime import datetime
import uuid
from contextlib import closing
import sqlite3
from pathlib import Path

import pymysql
from fastapi import HTTPException, Request

from .session_bridge import machine_token_ok, MACHINE_TOKEN_HEADER
from .runtime_paths import DEFAULT_OUTBOX, recovery_outbox, resolve_data_root, runtime_path, sqlite_name

OUTBOX_STATES = ('pending', 'processing', 'retry', 'dead_letter', 'completed')


def require_database_controller(request: Request) -> None:
    if not machine_token_ok(request.headers.get(MACHINE_TOKEN_HEADER)):
        raise HTTPException(403, 'Launcher database controller required')


def database_target(config: dict) -> dict:
    return {key: config.get(key) for key in ('type', 'host', 'port', 'name', 'username')}


def database_connection_status(config: dict) -> dict:
    target = database_target(config)
    try:
        if config.get('type') == 'sqlite':
            path = sqlite_name(config.get('name') or ':memory:')
            with closing(sqlite3.connect(':memory:' if path == ':memory:' else Path(path).resolve().as_uri() + '?mode=ro',
                                         uri=path != ':memory:')) as connection:
                connection.execute('SELECT 1')
            return dict(target=target, connected=True)
        with pymysql.connect(host=config['host'], port=int(config['port']), user=config['username'],
                             password=config['password'], database=config['name'],
                             connect_timeout=5, read_timeout=5, write_timeout=5) as connection:
            with connection.cursor() as cursor:
                cursor.execute('SELECT DATABASE(), VERSION()')
                database, version = cursor.fetchone()
        return dict(target=target, connected=database == config['name'], version=version)
    except Exception:
        return dict(target=target, connected=False, error='database_unavailable')


def injected_database() -> dict:
    return dict(type=os.getenv('SD_SMA_DB_ENGINE', 'mysql'), host=os.getenv('SD_SMA_DB_HOST', ''),
                port=int(os.getenv('SD_SMA_DB_PORT') or 3306), name=os.getenv('SD_SMA_DB_DATABASE', ''),
                username=os.getenv('SD_SMA_DB_USERNAME', ''), password=os.getenv('SD_SMA_DB_PASSWORD', ''))


def _outbox_snapshot(connection) -> dict:
    counts = dict.fromkeys(OUTBOX_STATES, 0)
    counts.update(connection.execute('SELECT status, COUNT(*) FROM outbox_records GROUP BY status'))
    error = connection.execute(
        'SELECT last_error FROM outbox_records WHERE last_error IS NOT NULL ORDER BY updated_at DESC, rowid DESC LIMIT 1'
    ).fetchone()
    has_target = connection.execute("SELECT 1 FROM sqlite_master WHERE name='outbox_target'").fetchone()
    target = connection.execute('SELECT value FROM outbox_target').fetchone() if has_target else None
    return dict(counts=counts, last_error=error[0] if error else None,
                target=database_target(json.loads(target[0])) if target else None)


def pending_outbox(path: Path) -> dict:
    if not path.is_file():
        return {}
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as connection:
        return {name: count for name, count in _outbox_snapshot(connection)['counts'].items()
                if name != 'completed' and count}


def migrated_outbox_sources() -> dict:
    root = resolve_data_root()
    marker = root / 'state/runtime-path-migration.json'
    if not marker.is_file():
        return {}
    sources = json.loads(marker.read_text(encoding='utf-8')).get('outbox_sources', {})
    return {root / name: source for name, source in sources.items()}


def collector_outboxes(directory: Path, collector_root: Path) -> list[dict]:
    paths: dict[Path, list[str]] = {}
    for filename in sorted(directory.glob('*.json')):
        payload = json.loads(filename.read_text(encoding='utf-8-sig'))
        if not isinstance(payload, dict):
            continue
        queue = payload.get('persistent_queue') or {}
        if queue.get('enabled'):
            path = runtime_path(queue.get('path') or DEFAULT_OUTBOX, service_root=collector_root)
            paths.setdefault(path, []).append(filename.name)
        recovery = recovery_outbox(filename)
        if recovery.is_file():
            paths.setdefault(recovery, []).append(filename.name)

    root = resolve_data_root()
    sources = migrated_outbox_sources()
    for path in sources:
        paths.setdefault(path, [])
    for path in (root / 'runtime/queue').rglob('*.db'):
        paths.setdefault(path.resolve(), [])

    result = []
    for path, configs in sorted(paths.items()):
        if not path.is_file():
            continue
        try:
            with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as connection:
                detail = _outbox_snapshot(connection)
        except sqlite3.Error as exc:
            detail = dict(counts={}, last_error=str(exc), target=None, unreadable=True)
        result.append(dict(path=str(path), original_path=sources.get(path, str(path)),
                           configs=configs, **detail))
    return result


def collector_pending_outboxes(directory: Path, collector_root: Path) -> list[dict]:
    return [row for row in collector_outboxes(directory, collector_root)
            if row.get('unreadable') or any(count for status, count in row['counts'].items() if status != 'completed')]


def archive_outbox(row: dict, archive_root: Path) -> Path:
    """Called with the collector stopped. Publish the verified snapshot before retiring the active file."""
    path = Path(row['path'])
    now = datetime.now().astimezone()
    archive = archive_root / f"{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}-{path.stem}"
    archive.mkdir(parents=True)
    snapshot = archive / 'outbox.db'
    with closing(sqlite3.connect(path.as_uri() + '?mode=rw', uri=True)) as source:
        original = _outbox_snapshot(source)
        with closing(sqlite3.connect(snapshot)) as destination:
            source.backup(destination)
            if destination.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
                raise RuntimeError(f'Queue archive integrity check failed: {path}')
            if _outbox_snapshot(destination) != original:
                raise RuntimeError(f'Queue archive counts or metadata changed: {path}')
        if source.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]:
            raise RuntimeError(f'Queue is still open for writing: {path}')
    if any(path.with_name(path.name + suffix).exists() for suffix in ('-wal', '-shm', '-journal')):
        raise RuntimeError(f'Queue sidecar is still open: {path}')
    retained = path.with_name(f'{path.name}.{archive.name}.archived')
    manifest = dict(path=str(path), original_path=row['original_path'], configs=row['configs'],
                    archived_at=now.isoformat(), counts=original['counts'], target=original['target'],
                    target_status='confirmed' if original['target'] else 'unknown', retained_path=str(retained))
    (archive / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    path.rename(retained)
    return archive
