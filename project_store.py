"""Publish validated project revisions only after their bytes reach disk."""
import json
import os
import tempfile
from pathlib import Path


class UnsafeRecoveryError(ValueError):
    """The primary is readable but has settings this editor cannot safely replace."""


def io_path(path):
    """Spell internal file operations explicitly on Windows, including UNC shares."""
    path = os.path.abspath(path)
    if os.name == 'nt' and not path.startswith('\\\\?\\'):
        path = '\\\\?\\UNC\\' + path[2:] if path.startswith('\\\\') else '\\\\?\\' + path
    return Path(path)


def backup_path(path):
    return path.with_name(path.name + '.bak')


def atomic_write(path, data):
    path = io_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.' + path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            if handle.write(data) != len(data):
                raise OSError('Incomplete write while staging a project or receipt')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def load(path, validate):
    path = io_path(path)
    errors = []
    for candidate in (path, backup_path(path)):
        if not candidate.exists():
            continue
        try:
            state = validate(json.loads(candidate.read_bytes()))
            return state, candidate != path
        except UnsafeRecoveryError as exc:
            raise UnsafeRecoveryError(f'{exc} The project was preserved. Open a separate copy of a known-good backup to recover.') from exc
        except (ValueError, KeyError, TypeError, OSError) as exc:
            errors.append(f'{candidate}: {exc}')
    if errors:
        raise ValueError('Unable to recover project. ' + ' | '.join(errors))
    return None, False


def save(path, state, validate):
    path = io_path(path)
    data = json.dumps(state, ensure_ascii=False, allow_nan=False, indent=2).encode('utf8')
    if path.exists():
        previous = path.read_bytes()
        try:
            previous_state=json.loads(previous)
            validate(previous_state)
        except UnsafeRecoveryError:
            raise
        except (ValueError, KeyError, TypeError):
            # Preserve the last valid backup when repairing a damaged primary.
            pass
        else:
            if state.get('version')==4 and previous_state.get('version',0)<4:
                migration=path.with_name(path.name+'.v3.bak')
                if not migration.exists():atomic_write(migration,previous)
            atomic_write(backup_path(path), previous)
    atomic_write(path, data)
