"""Durable local export receipts. Recovery updates status metadata only."""
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import stat
import time
import uuid

import psutil

from export_scratch import TOKEN, lease, plain
from project_store import atomic_write, io_path


def _utc():
    return datetime.now(timezone.utc).isoformat()


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf8')


def _catalog(work):
    root = io_path(Path(work) / 'export-jobs')
    try:
        if not plain(root) or not root.is_dir():
            raise ValueError('The export job catalog must be a local VlogCraft folder')
    except FileNotFoundError:
        return None
    return root


def start(work, snapshot, destination, options, status):
    from hdr_layers import project_text_fonts

    font_pins = project_text_fonts(snapshot)
    snapshot.pop('_textFonts', None)
    if font_pins:
        snapshot['_textFonts'] = font_pins
    root = io_path(Path(work) / 'export-jobs')
    root.mkdir(parents=True, exist_ok=True)
    root = _catalog(work)
    job_id = uuid.uuid4().hex
    folder = root / job_id
    folder.mkdir()
    owner = psutil.Process(os.getpid())
    started = _utc()
    frozen = _json_bytes(snapshot)
    if options.get('checkpoint_export') is True:
        status = dict(status, jobId=job_id)
    record = {
        'schema_version': 1,
        'job_id': job_id,
        'owner': {'pid': owner.pid, 'created': owner.create_time()},
        'started_utc': started,
        'start_order_ns': time.perf_counter_ns(),
        'updated_utc': started,
        'snapshot_sha256': hashlib.sha256(frozen).hexdigest(),
        'destination': str(destination),
        'options': options,
        'status': status,
    }
    atomic_write(folder / 'project.json', frozen)
    atomic_write(folder / 'status.json', _json_bytes(record))
    return record


def write(work, record, status):
    updated = dict(record, status=status, updated_utc=_utc())
    atomic_write(Path(work) / 'export-jobs' / record['job_id'] / 'status.json', _json_bytes(updated))


def _signature(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _file_proof(path, *, staged=False, cancelled=lambda: False):
    """Hash a single stable file. A staged file is flushed before recording intent."""
    path = io_path(path)
    initial = path.lstat()
    signature = _signature(initial)
    if not plain(path) or not stat.S_ISREG(initial.st_mode):
        raise ValueError('Publication requires a regular file')
    with path.open('r+b' if staged else 'rb') as handle:
        if staged:
            os.fsync(handle.fileno())
        opened = _signature(os.fstat(handle.fileno()))
        if opened[2:] != signature[2:] or (os.name != 'nt' and opened != signature):
            raise ValueError('Export file changed before verification')
        digest = hashlib.sha256()
        while True:
            if cancelled():
                raise RuntimeError('Export cancelled')
            block = handle.read(1024 * 1024)
            if not block:
                break
            digest.update(block)
        if _signature(os.fstat(handle.fileno())) != opened or _signature(path.lstat()) != signature:
            raise ValueError('Export file changed during verification')
        # Windows pathname stat and CRT descriptor stat can represent volume
        # and file IDs differently. Compare the open handle with a second
        # handle through the same pathname before committing its path identity.
        if os.name == 'nt':
            with path.open('rb') as current:
                if _signature(os.fstat(current.fileno())) != opened:
                    raise ValueError('Export file changed while checking its pathname')
            if _signature(path.lstat()) != signature:
                raise ValueError('Export file changed after verification')
    return {'file': signature, 'sha256': digest.hexdigest()}


def prepare_publication(work, record, part, destination, cancelled):
    if Path(record['destination']) != destination:
        raise ValueError('Export destination differs from the frozen job')
    proof = _file_proof(part, staged=True, cancelled=cancelled)
    intent = dict(schema_version=1, job_id=record['job_id'], destination=str(destination),
                  snapshot_sha256=record['snapshot_sha256'], **proof)
    atomic_write(Path(work) / 'export-jobs' / record['job_id'] / 'publication.json', _json_bytes(intent))
    return proof['file']


def still_staged(part, signature):
    part = io_path(part)
    return plain(part) and _signature(part.lstat()) == signature


def _recovered_publication(folder, record):
    """Recognize only this owner's renamed file. Never touch the output during recovery."""
    try:
        intent = _read_record(folder / 'publication.json', record['job_id'])
        if not intent or any(intent[field] != record[field] for field in ('destination', 'snapshot_sha256')):
            return False
        path = io_path(record['destination'])
        signature = _signature(path.lstat())
        if not signature[1] or signature != intent['file'] or not plain(path):
            return False
        if _file_proof(folder / 'project.json')['sha256'] != record['snapshot_sha256']:
            return False
        proof = _file_proof(path)
        return proof['file'] == signature and proof['sha256'] == intent['sha256']
    except (OSError, ValueError, TypeError, KeyError):
        return False


def _owner_exited(owner):
    pid, created = owner['pid'], owner['created']
    if type(pid) is not int or pid < 1 or type(created) not in (int, float) or not created > 0:
        raise ValueError('Invalid export owner identity')
    try:
        process = psutil.Process(pid)
        return process.create_time() != created or process.status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True
    except psutil.Error:
        return None


def _read_record(path, job_id):
    if not plain(path) or not path.is_file() or path.stat().st_size > 65536:
        return None
    record = json.loads(path.read_bytes())
    if record['schema_version'] != 1 or record['job_id'] != job_id:
        return None
    return record


def reconcile(work):
    """Record proven owner exits and return the most recent job status, if any."""
    root = _catalog(work)
    if root is None:
        return None
    lock = root / '.reconcile.lock'
    try:
        if not plain(lock) or not lock.is_file() or lock.stat().st_nlink != 1:
            raise ValueError('The export reconciliation lock must be a regular file')
    except FileNotFoundError:
        pass
    latest = None
    with lease(lock) as owned:
        if not owned:
            return None
        for folder in root.iterdir():
            try:
                if not TOKEN.fullmatch(folder.name) or not plain(folder) or not folder.is_dir():
                    continue
                path = folder / 'status.json'
                record = _read_record(path, folder.name)
                if record is None:
                    continue
                started = datetime.fromisoformat(record['started_utc'])
                if started.tzinfo is None:
                    continue
                status = record['status']
                rewrite = False
                if status['status'] == 'rendering' and _owner_exited(record['owner']) is True:
                    # The owner could publish its terminal state immediately before exit.
                    final = _read_record(path, folder.name)
                    if final is None or final['owner'] != record['owner']:
                        continue
                    record = final
                    status = record['status']
                    if status['status'] == 'rendering':
                        if _recovered_publication(folder, record):
                            status = dict(status, status='done', path=record['destination'], error=None,
                                          percent=100, recoveredPublication=True,
                                          message='Verified the completed export after the editor restarted.')
                        else:
                            status = dict(status, status='interrupted', path=None, error=None,
                                          message='The previous export was interrupted. Last recorded progress is shown below.')
                        rewrite = True
                options = record.get('options')
                if (isinstance(options, dict) and options.get('checkpoint_export') is True and
                        status.get('resumable') is True and 'jobId' not in status):
                    # Older admission wrote the ID in a second status update.
                    # A stop between writes still leaves a usable frozen job.
                    status = dict(status, jobId=record['job_id'])
                if rewrite:
                    try:
                        write(work, record, status)
                    except OSError:
                        logging.exception('Saving an interrupted export receipt')
                # Windows wall time can repeat across two rapid job admissions.
                # perf_counter is monotonic across processes in the same boot.
                order=(started, int(record.get('start_order_ns',0)), folder.name)
                if latest is None or order > latest[0]:
                    latest = (order, status)
            except FileNotFoundError:
                continue
            except (OSError, ValueError, KeyError, TypeError):
                logging.exception('Reading or reconciling a local export receipt')
    return latest[1] if latest else None
