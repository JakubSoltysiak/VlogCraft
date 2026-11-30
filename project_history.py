"""Local history of projects explicitly opened or created in the desktop editor."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import time

from project_store import atomic_write


def project_key(path):
    canonical = os.path.normcase(str(Path(path).resolve()))
    return hashlib.sha256(os.fsencode(canonical)).hexdigest()


@contextmanager
def history_lock(folder):
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'recent-projects.lock').open('a+b') as lock:
        lock.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield


class ProjectHistory:
    def __init__(self, folder):
        self.file = Path(folder) / 'recent-projects.json'

    def _read(self):
        if not self.file.exists():
            return {}
        rows = json.loads(self.file.read_bytes())
        if not isinstance(rows, dict):
            raise ValueError('The recent project history could not be read.')
        return rows

    def visit(self, path, *, replacing=None):
        path = Path(path).resolve(strict=True)
        key = project_key(path)
        with history_lock(self.file.parent):
            rows = self._read()
            previous = rows.get(key, {})
            if replacing is not None:
                located = rows.pop(replacing, {})
                previous = {**previous, 'pinned': previous.get('pinned') or located.get('pinned')}
            rows[key] = {'path':str(path), 'lastOpened':time.time_ns()//1_000_000,
                         'pinned':bool(previous.get('pinned'))}
            atomic_write(self.file, json.dumps(rows, ensure_ascii=False).encode('utf8'))

    def list(self, current):
        with history_lock(self.file.parent):
            rows = self._read()
        entries = []
        for key,row in sorted(rows.items(), key=lambda item:item[1]['lastOpened'], reverse=True):
            path = Path(row['path'])
            entries.append(dict(row, id=key, name=path.stem, missing=not path.is_file()))
        path = Path(current).resolve()
        return {'current':{'id':project_key(path), 'name':path.stem, 'path':str(path)}, 'entries':entries}

    def entry(self, key):
        with history_lock(self.file.parent):
            row = self._read().get(key)
        if row is None:
            raise ValueError('This project is no longer in Recent Projects.')
        return Path(row['path'])

    def edit(self, action, key=None):
        with history_lock(self.file.parent):
            rows = self._read()
            if action=='clear':
                rows.clear()
            elif key not in rows:
                raise ValueError('This project is no longer in Recent Projects.')
            elif action=='remove':
                del rows[key]
            elif action in ('pin','unpin'):
                rows[key]['pinned'] = action=='pin'
            else:
                raise ValueError('Unknown recent project action.')
            atomic_write(self.file, json.dumps(rows, ensure_ascii=False).encode('utf8'))

