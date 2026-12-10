"""Cancellable, foreground-aware local ingest owned by one open project."""
from dataclasses import dataclass, field
from collections import deque
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid

from project_store import atomic_write, io_path
import worker_process


COPY_BYTES = 4 * 1024**2
MAX_FILES = 4000


class Cancelled(RuntimeError):
    pass


def ordinary_path(path):
    """Canonical spelling shared by the picker and extended Win32 I/O paths."""
    location = os.fspath(path)
    if os.name == 'nt':
        if location.upper().startswith('\\\\?\\UNC\\'):
            return '\\\\' + location[8:]
        if location.startswith('\\\\?\\') and len(location)>5 and location[5]==':':
            return location[4:]
    return location


def comparable_path(path):
    location = ordinary_path(path)
    if os.name == 'nt' and re.search(r'~[0-9]+(?=[.\\/]|$)', location):
        # Older projects can store a DOS alias in any parent segment, including
        # the user's temporary folder. Resolve it while the source is available.
        try:
            location = ordinary_path(io_path(location).resolve(strict=True))
        except OSError:
            pass
    return os.path.normcase(os.path.normpath(location))


def resolve_source(path):
    resolved = io_path(Path(path).expanduser()).resolve(strict=True)
    if os.name != 'nt':
        return resolved
    normal = Path(ordinary_path(resolved))
    if len(str(normal).encode('utf-16-le',errors='surrogatepass'))//2<248:
        try:
            if normal.samefile(resolved):
                return normal
        except OSError:
            pass
    return resolved


@dataclass
class Task:
    id: str
    title: str
    foreground: object
    stop: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    status: str = 'rendering'
    stage: str = 'queued'
    current: str = ''
    done: int = 0
    total: int = 0
    bytes_done: int = 0
    bytes_total: int = 0
    assets: list = field(default_factory=list)
    errors: list = field(default_factory=list)

    def public(self):
        complete = self.status != 'rendering'
        return {'id': self.id, 'status': self.status, 'title': self.title, 'stage': self.stage,
                'done': self.done, 'total': self.total, 'current': self.current,
                'bytesDone': self.bytes_done, 'bytesTotal': self.bytes_total,
                'assets': self.assets[:] if complete else [], 'errors': self.errors[:] if complete else []}

    def check(self):
        if self.stop.is_set():
            raise Cancelled('Media job cancelled')

    def yield_to_foreground(self):
        while self.foreground():
            previous = self.stage
            self.stage = 'waiting for preview'
            try:
                self.stop.wait(.07)
                self.check()
            finally:
                self.stage = previous
        self.check()

    def run(self, command, *, timeout, text=True, **kwargs):
        remaining = timeout
        kwargs.pop('capture_output', None)
        if text:
            kwargs.update(text=True, encoding='utf-8', errors='replace')
        while remaining > 0:
            self.yield_to_foreground()
            start = time.monotonic()
            with worker_process.popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kwargs) as process:
                try:
                    while remaining > time.monotonic() - start:
                        self.check()
                        try:
                            stdout, stderr = process.communicate(timeout=.12)
                            self.check()
                            return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
                        except subprocess.TimeoutExpired:
                            if self.foreground():
                                break
                finally:
                    if process.poll() is None:
                        process.terminate()
                    process.communicate()
            remaining -= time.monotonic() - start
        raise subprocess.TimeoutExpired(command, timeout)


class Jobs:
    def __init__(self, foreground, changed, accepting=lambda: True):
        self.foreground = foreground
        self.changed = changed
        self.accepting = accepting
        self.guard = threading.RLock()
        self.current = None
        self.recent = deque(maxlen=8)
        self.closed = False

    def start(self, title, action):
        with self.guard:
            if self.closed or not self.accepting():
                raise ValueError('This project is closing')
            if self.current and self.current.status == 'rendering':
                raise ValueError('A media job is already running')
            task = Task(uuid.uuid4().hex, title, self.foreground)
            self.current = task
            self.recent.append(task)
            self.changed('rendering')

            def work():
                terminal = 'done'
                try:
                    task.check()
                    action(task)
                    if task.errors and not task.assets:
                        terminal = 'error'
                except Cancelled:
                    terminal = 'cancelled'
                except Exception as error:
                    terminal = 'error'
                    task.errors.append(str(error))
                finally:
                    with self.guard:
                        task.status = terminal
                        self.changed(task.status)

            task.thread = threading.Thread(target=work, daemon=True, name='media-ingest')
            try:
                task.thread.start()
            except BaseException:
                task.status = 'error'
                self.changed(task.status)
                raise
            return task

    def find(self, token):
        with self.guard:
            task = next((task for task in self.recent if task.id == token), None)
            if task is None:
                raise ValueError('Media job has expired')
            return task

    def cancel(self, token):
        task = self.find(token)
        task.stop.set()
        return task.public()

    def close(self, *, seal=True):
        with self.guard:
            if seal:
                self.closed = True
            task = self.current
            if task:
                task.stop.set()
        if task:
            task.thread.join(6)
            if task.thread.is_alive():
                raise TimeoutError('The media job is still releasing its source')

    def cancel_current(self):
        with self.guard:
            if self.current and self.current.status == 'rendering':
                self.current.stop.set()


def source_paths(paths, folder, supported, task):
    if folder is not None:
        paths = [folder]
    if (not isinstance(paths, (tuple, list)) or len(paths) > MAX_FILES or
            any(not isinstance(item, str) or len(item) > 32767 or not Path(item).is_absolute() for item in paths)):
        raise ValueError('Choose persistent local files. For a USB phone, first copy its items using Explorer.')

    def discovery_error(error):
        raise ValueError('The media folder became unavailable while scanning') from error

    found = []
    for location in dict.fromkeys(paths):
        task.yield_to_foreground()
        root = io_path(location)
        if not root.is_dir():
            if folder:
                raise ValueError('The selected media folder is unavailable')
            found.append(location)
            continue
        for parent, directories, files in os.walk(root, onerror=discovery_error):
            task.yield_to_foreground()
            directories[:] = sorted(item for item in directories if not (
                (Path(parent) / item).is_symlink() or getattr(Path(parent) / item, 'is_junction', lambda: False)()
            ))
            for name in sorted(files):
                path = Path(parent) / name
                if path.suffix.casefold() in supported and not path.is_symlink():
                    found.append(str(path))
                    if len(found) > MAX_FILES:
                        raise ValueError('Choose a folder with at most 4000 supported files')
    if len(found)>MAX_FILES:
        raise ValueError('Choose at most 4000 supported files')
    return list(dict.fromkeys(found))


def stamp(file):
    return file.st_dev, file.st_ino, file.st_size, file.st_mtime_ns


def new_names(folder, source):
    name = source.name
    if len(name) > 200:
        name = source.stem[:160] + source.suffix
    final = folder / name
    if final.exists():
        final = folder / f'{source.stem[:145]} ({uuid.uuid4().hex[:12]}){source.suffix}'
    return final


def copy_original(source, destination, journal, task, publish):
    source, folder = io_path(source), io_path(destination)
    if not folder.is_dir():
        raise ValueError('The selected copy destination is unavailable')
    if not source.is_file():
        raise ValueError('The original is unavailable')
    if source.parent == folder:
        raise ValueError('Choose a different destination for the local copy')
    token = uuid.uuid4().hex
    stage = folder / f'.vlogcraft-{token}.part'
    final = new_names(folder, source)
    receipt = io_path(journal) / f'{token}.json'
    atomic_write(receipt, json.dumps({'staged': str(stage)}).encode('utf-8'))
    try:
        task.bytes_done = 0
        with source.open('rb') as original:
            before = stamp(os.fstat(original.fileno()))
            task.bytes_total = before[2]
            if task.bytes_total > shutil.disk_usage(folder).free - COPY_BYTES:
                raise ValueError('There is not enough free space in the selected destination')
            with stage.open('xb') as copy:
                while True:
                    task.yield_to_foreground()
                    chunk = original.read(COPY_BYTES)
                    if not chunk:
                        break
                    if copy.write(chunk) != len(chunk):
                        raise OSError('Incomplete local media copy')
                    task.bytes_done += len(chunk)
                copy.flush()
                os.fsync(copy.fileno())
            if (stamp(os.fstat(original.fileno())) != before or stamp(source.stat()) != before or
                    task.bytes_done != task.bytes_total):
                raise ValueError('The original changed or disconnected during the copy')
        task.check()
        # A Windows rename or POSIX hardlink publishes without replacing a pre-existing file.
        if os.name == 'nt':
            stage.rename(final)
        else:
            os.link(stage, final)
        try:
            return publish(final)
        except BaseException:
            final.unlink(missing_ok=True)
            raise
    finally:
        stage.unlink(missing_ok=True)
        receipt.unlink(missing_ok=True)


def recover(journal):
    """Interrupted copies are kept outside the project inventory until published."""
    for receipt in io_path(journal).glob('*.json'):
        try:
            if len(receipt.stem) != 32:
                continue
            row = json.loads(receipt.read_bytes())
            stage = io_path(row['staged'])
            if stage.name != f'.vlogcraft-{receipt.stem}.part':
                continue
            # A completed rename may outlive the app. Preserve that file so the
            # editor can link it explicitly when the user resumes their transfer.
            stage.unlink(missing_ok=True)
            receipt.unlink(missing_ok=True)
        except (ValueError, KeyError, TypeError, OSError):
            continue
