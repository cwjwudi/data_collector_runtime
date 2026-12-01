"""Copy a stopped installation, keeping the legacy directories as a rollback copy."""
from __future__ import annotations

import filecmp
import json
import os
import shutil
import tempfile
from pathlib import Path

from sd_sma_common.runtime_paths import DEFAULT_OUTBOX, runtime_path

DATA_FOLDERS = ('config', 'logs', 'backups', 'runtime', 'secrets', 'state', 'ImportBox', 'database')
SERVICES = {'collector': 'SD_SMA_DATA_COLLECTOR', 'query_web': 'SD_SMA_DATA_COLLECTOR_QUERY_WEB',
            'db_admin': 'SD_SMA_DB_ADMIN', 'report_copy': 'SD_SMA_REPORT_COPY'}


def migrate_runtime(program: Path, data: Path, old_program: Path, old_data: Path) -> None:
    marker = data / 'state/runtime-path-migration.json'
    if marker.exists() or not (old_data.is_dir() or (old_program != program and old_program.is_dir())):
        return
    data.mkdir(parents=True, exist_ok=True)
    temporary_root = data / 'runtime/temp'
    temporary_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='path-migration-', dir=temporary_root) as temporary:
        staging = Path(temporary)
        plan = migration_files(program, data, old_program, old_data)
        for target, source in plan.items():
            stage_file = staging / target.relative_to(data)
            stage_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, stage_file)
            if not filecmp.cmp(source, stage_file, shallow=False):
                raise OSError(f'Cannot verify migrated file: {source}')
            if target.suffix.lower() == '.json' and target.is_relative_to(data / 'config'):
                original = json.loads(stage_file.read_text(encoding='utf-8-sig'))
                updated = update_paths(original, target, program, data, old_program, old_data)
                if updated != original:
                    stage_file.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            if target == data / 'database/mariadb/my.ini':
                rewrite_database_ini(stage_file, program, data, source.parent)
            if target.exists() and not filecmp.cmp(stage_file, target, shallow=False):
                raise RuntimeError(f'Migration conflict: {source} -> {target}')
        for target in plan:
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                os.rename(staging / target.relative_to(data), target)
        marker.parent.mkdir(parents=True, exist_ok=True)
        outbox_sources = {target.relative_to(data).as_posix(): str(source) for target, source in plan.items()
                          if target.is_relative_to(data / 'runtime/queue') and target.suffix.lower() == '.db'}
        staged_marker = staging / 'migration.json'
        staged_marker.write_text(json.dumps({'old_program': str(old_program), 'old_data': str(old_data),
                                             'outbox_sources': outbox_sources}, indent=2), encoding='utf-8')
        os.rename(staged_marker, marker)


def migration_files(program: Path, data: Path, old_program: Path, old_data: Path) -> dict[Path, Path]:
    plan = {}

    def add(source: Path, target: Path):
        if source.is_symlink() or getattr(source, 'is_junction', lambda: False)():
            raise RuntimeError(f'Migration source is a link: {source}')
        if source.is_dir():
            for child in source.iterdir():
                add(child, target / child.name)
        elif source.is_file():
            if target in plan and not filecmp.cmp(plan[target], source, shallow=False):
                raise RuntimeError(f'Migration sources conflict: {plan[target]} and {source}')
            plan[target] = source

    if old_data != data:
        for name in DATA_FOLDERS:
            source = old_data / name
            if name == 'database' and (source / 'my.ini').is_file():
                for child in source.iterdir():
                    destination = data / ('database/sqlite' if child.name == 'sqlite' else 'database/mariadb')
                    add(child, destination if child.name == 'sqlite' else destination / child.name)
            else:
                add(source, data / name)
    if old_program != program or old_data.is_dir():
        # Installed defaults are templates. Only the effective user configurations are migrated.
        for name in ('logs', 'backups', 'runtime', 'secrets', 'state', 'ImportBox'):
            add(old_program / name, data / name)
        for folder, name in SERVICES.items():
            service = old_program / '_Prj' / name
            for relative in ('runtime', 'logs', 'backups'):
                add(service / relative, data / relative)
            add(service / 'config', data / 'config' / folder)
            configs = list((old_data / 'config' / folder).glob('*.json'))
            configs += list((service / 'config').glob('*.json'))
            if folder == 'collector':
                configs += list((old_program / 'config' / folder).glob('*.json'))
            for config in configs:
                raw = json.loads(config.read_text(encoding='utf-8-sig'))
                queue = raw.get('persistent_queue') or {}
                database = raw.get('database') or {}
                values = []
                if folder == 'collector' and queue.get('enabled'):
                    values.append((queue.get('path') or DEFAULT_OUTBOX, ''))
                if database.get('type') == 'sqlite' and database.get('name') not in ('', None, ':memory:'):
                    values.append((database['name'], 'database/sqlite'))
                for value, namespace in values:
                    source = Path(os.path.expandvars(value))
                    source = (service / source).resolve()
                    if not source.is_relative_to(old_program):
                        continue
                    target = runtime_path(source, folder=namespace, root=data,
                                          package_root=old_program, service_root=service)
                    for suffix in ('', '-wal', '-shm', '-journal'):
                        add(Path(str(source) + suffix), Path(str(target) + suffix))
    return plan


def update_paths(value, target: Path, program: Path, data: Path, old_program: Path, old_data: Path):
    service_name = target.relative_to(data / 'config').parts[0]
    service = old_program / '_Prj' / SERVICES[service_name] if service_name in SERVICES else None

    def replace(item, field=''):
        if isinstance(item, dict):
            return {key: replace(child, key) for key, child in item.items()}
        if isinstance(item, list):
            return [replace(child, field) for child in item]
        if not isinstance(item, str):
            return item
        path = Path(item)
        if not path.is_absolute():
            return item
        if old_data != data and path.is_relative_to(old_data):
            return str(data / path.relative_to(old_data))
        if path.is_relative_to(old_program):
            if field == 'name' or field == 'sqlite_path':
                return str(runtime_path(path, folder='database/sqlite', root=data,
                                        package_root=old_program, service_root=service))
            if field in ('path', 'output_dir', 'log_dir', 'backup_dir') or field.endswith(('_CONFIG_DIR', '_LOG_DIR', '_BACKUP_DIR')):
                return str(runtime_path(path, root=data, package_root=old_program, service_root=service))
            return str(program / path.relative_to(old_program))
        return item

    return replace(value)


def rewrite_database_ini(path: Path, program: Path, data: Path, old_instance: Path) -> None:
    options = {'basedir': program / '_Database', 'datadir': data / 'database/mariadb',
               'tmpdir': data / 'runtime/temp'}
    original = path.read_text(encoding='utf-8-sig').splitlines()
    updated = []
    for line in original:
        field, _, value = line.partition('=')
        name = field.strip().lower()
        if name == 'datadir' and Path(value.strip().strip('"')).resolve() != old_instance:
            raise RuntimeError(f'Legacy my.ini references a different data directory: {old_instance}')
        if name in options:
            line = f'{name}="{options.pop(name).as_posix()}"'
        updated.append(line)
    for name, value in options.items():
        updated.insert(updated.index('[mariadbd]') + 1, f'{name}="{value.as_posix()}"')
    path.write_text('\n'.join(updated) + '\n', encoding='utf-8')
