"""Resolve writable paths independently of the process working directory."""
import os
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUTBOX = 'runtime/queue/collector_outbox.db'


def resolve_data_root(package_root: Path = PACKAGE_ROOT) -> Path:
    override = os.getenv('SD_SMA_DATA_ROOT', '').strip()
    return (package_root / os.path.expandvars(override)).resolve() if override else package_root.resolve()


def runtime_path(value, *, folder='', root=None, package_root=PACKAGE_ROOT, service_root=None) -> Path:
    root = root or resolve_data_root(package_root)
    raw = str(value).replace('${DATA_ROOT}', str(root)).replace('${PACKAGE_ROOT}', str(package_root))
    path = Path(os.path.expandvars(raw)).expanduser()
    if path.is_absolute():
        path = path.resolve()
    else:
        path = (root / folder / path).resolve()
        if not path.is_relative_to(root):
            raise ValueError(f'Runtime path escapes the data directory: {value}')
    if root != package_root and path.is_relative_to(package_root) and not path.is_relative_to(root):
        if service_root and path.is_relative_to(service_root):
            return root / folder / path.relative_to(service_root)
        return root / path.relative_to(package_root)
    return path


def sqlite_name(value, *, service_root=None) -> str:
    return ':memory:' if value == ':memory:' else str(runtime_path(value, folder='database/sqlite',
                                                                  service_root=service_root))


def recovery_outbox(config_file: Path) -> Path:
    return resolve_data_root() / 'runtime' / 'queue' / 'recovery' / (config_file.stem + '.db')
