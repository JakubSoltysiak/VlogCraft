"""Catalog and lease only scratch folders created by this editor."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import stat
import uuid

import psutil
from project_store import io_path

REPARSE=getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',0x400)
TOKEN=re.compile('[0-9a-f]{32}')
ARTIFACT=re.compile(
    r'(segment_\d{5,}(?:_video|_audio)?\.(?:mp4|mov|wav)|'
    r'hdr_graph_segment_\d{5,}\.txt|(?:hdr_)?graph_segment_\d{5,}_video\.txt|graph_segment_\d{5,}_audio\.txt|'
    r'canvas-text-[0-9a-f]{64}\.png|programme\.(?:ffgraph|wav)|'
    r'title_\d+\.txt|hdr-title-[0-9a-f]{64}\.png|alpha_\d+\.cmd|'
    r'(?:managed_[0-9a-f]{64}\.cube|lut_[0-9a-f]{64}_[1-9][0-9]*_gbra?pf32le\.raw)'
    r'(?:\.writing-[a-z0-9_]{8}\.tmp)?|vc-lut-write-[a-z0-9_]{8}\.tmp|'
    r'grade_[0-9a-f]{24}\.cube|segoeui\.ttf|arial\.ttf|georgia\.ttf|concat\.txt|pictures\.bin|'
    r'fragments\.mp4|authored\.mp4|delivery\.partial\.mp4|master\.partial\.mp4|preserved\.mp4|'
    r'checkpoint-(?:base|repaired|static|candidate|\d+)\.mp4|checkpoint\.yuv|checkpoint-audio\.m4a|'
    r'checkpoint-(?:pcm|decoded)\.wav|(?:hdr_graph_|graph_)(?:checkpoint-base|original-(?:audio-)?\d+)\.txt|'
    r'original-audio-\d+\.wav|(?:plan|sources)\.bin|encoder-0\.log|native\.log|raster-0\.sha256)')


def plain(path):
    info=path.lstat()
    return not path.is_symlink() and not getattr(info,'st_file_attributes',0)&REPARSE


@contextmanager
def lease(path):
    with path.open('a+b') as handle:
        if handle.tell()==0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        try:
            if os.name=='nt':
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            handle.seek(0)
            if os.name=='nt':
                msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1)
            else:
                fcntl.flock(handle,fcntl.LOCK_UN)


def catalog(work):
    root=io_path(work).resolve()/'export-ownership'
    root.mkdir(parents=True,exist_ok=True)
    if not plain(root):
        raise ValueError('The export scratch catalog must be a local VlogCraft folder')
    return root


def _identity(info):
    return [info.st_dev,info.st_ino]


def _read_entry(entry):
    token=entry.stem
    if not TOKEN.fullmatch(token) or not plain(entry):
        return None
    info=entry.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or info.st_size>16384:
        return None
    record=json.loads(entry.read_bytes())
    parent=Path(record['parent'])
    path=parent/('.vlogcraft_'+token)
    if (not parent.is_absolute() or path.resolve()!=path or not plain(path) or
        path.resolve().parent!=parent or not path.is_dir()):
        return None
    directory=path.stat()
    if _identity(directory)!=record['identity']:
        return None
    marker=path/'.vlogcraft-owner'
    pending=entry.suffix=='.tmp'
    owner=record.get('marker')
    if pending and (not isinstance(owner,list) or len(owner)!=2):
        return None
    try:
        info=marker.lstat()
    except FileNotFoundError:
        return (path,directory,None) if pending else None
    if (not plain(marker) or not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or
        (owner is not None and _identity(info)!=owner) or info.st_size!=len(token) or
        marker.read_text('ascii')!=token):
        return None
    return path,directory,info


def read_entry(entry):
    observed=_read_entry(entry)
    return observed[0] if observed else None


def _discard_unregistered(scratch, directory, marker, owner):
    if not plain(scratch) or not os.path.samestat(scratch.stat(), directory):
        return False
    if owner is not None and plain(marker):
        info=marker.stat()
        if info.st_nlink==1 and os.path.samestat(info,owner):
            marker.unlink()
    # An unregistered directory never belongs to the recursive cleaner.
    # Removing it only when empty preserves any files added by another actor.
    scratch.rmdir()
    return True


def _write_entry(entry, record):
    # A complete, synced draft is also a recovery record if the worker dies
    # before the rename. Its token ties it to the same lease as the final entry.
    staging=entry.with_suffix('.tmp')
    identity=None
    try:
        with staging.open('xb') as pending:
            identity=os.fstat(pending.fileno())
            pending.write(json.dumps(record).encode())
            pending.flush()
            os.fsync(pending.fileno())
        staging.replace(entry)
    finally:
        if identity is not None:
            try:
                info=staging.lstat()
                if plain(staging) and info.st_nlink==1 and os.path.samestat(info,identity):
                    staging.unlink()
            except FileNotFoundError:
                pass


@contextmanager
def create(work, destination):
    root=catalog(work)
    token=uuid.uuid4().hex
    parent=Path(destination).parent.resolve(strict=True)
    scratch=parent/('.vlogcraft_'+token)
    entry=root/(token+'.json')
    lock=root/(token+'.lock')
    marker=scratch/'.vlogcraft-owner'
    try:
        with lease(lock) as owned:
            if not owned:raise RuntimeError('Could not lease export scratch')
            scratch.mkdir()
            info=scratch.stat()
            owner=None
            registered=False
            try:
                with marker.open('x',encoding='ascii') as handle:
                    owner=marker.lstat() if os.name=='nt' else os.fstat(handle.fileno())
                    handle.write(token)
                record={'parent':str(parent),'identity':_identity(info),'marker':_identity(owner)}
                _write_entry(entry,record)
                registered=True
                yield scratch
            finally:
                # Use the same recorded identity for normal shutdown, including
                # cancellation. Files inserted or linked into scratch are retained.
                try:
                    if not registered:
                        _discard_unregistered(scratch,info,marker,owner)
                    elif read_entry(entry)==scratch and owned_files(scratch):
                        shutil.rmtree(io_path(scratch))
                except OSError:
                    # A file held by a process can be reviewed from Storage later.
                    pass
                finally:
                    if not scratch.exists():entry.unlink(missing_ok=True)
    finally:
        if not entry.exists():lock.unlink(missing_ok=True)


def owned_files(folder):
    return all(p.is_file() and plain(p) and p.stat().st_nlink==1 and
               (p.name=='.vlogcraft-owner' or ARTIFACT.fullmatch(p.name))
               for p in io_path(folder).iterdir())


def media_worker_uses(folder):
    for process in psutil.process_iter(['name']):
        if (process.info['name'] or '').lower() not in ('ffmpeg','ffmpeg.exe','ffprobe','ffprobe.exe','vlogcraftproject.exe'):
            continue
        try:
            cwd=Path(process.cwd()).resolve()
            command=process.cmdline()
            if cwd.is_relative_to(folder) or any(str(folder).casefold() in part.casefold() for part in command):
                return True
        except (psutil.NoSuchProcess,psutil.ZombieProcess):
            continue
        except psutil.AccessDenied:
            return True
    return False


def usage(work):
    total=0
    for entry in catalog(work).glob('*.json'):
        try:
            folder=read_entry(entry)
            if folder:total+=sum(p.stat().st_size for p in io_path(folder).iterdir() if p.is_file() and plain(p))
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return total


def clear(work, required):
    protected=[Path(path).resolve() for path in required]
    count=0
    for entry in catalog(work).iterdir():
        if entry.suffix not in ('.json','.tmp') or not TOKEN.fullmatch(entry.stem):
            continue
        try:
            lock=entry.with_suffix('.lock')
            if not plain(lock) or not lock.is_file() or lock.stat().st_nlink!=1:
                continue
            with lease(lock) as owned:
                if not owned:
                    continue
                observed=_read_entry(entry)
                if observed is None:
                    continue
                folder,directory,owner=observed
                if any(path.is_relative_to(folder) for path in protected) or media_worker_uses(folder):
                    continue
                if entry.suffix=='.tmp':
                    # The worker cannot render before publication. Even an
                    # export-shaped name here could belong to someone else.
                    marker=folder/'.vlogcraft-owner'
                    if (any(path!=marker for path in folder.iterdir()) or
                        not _discard_unregistered(folder,directory,marker,owner)):
                        continue
                elif owned_files(folder) and read_entry(entry)==folder:
                    shutil.rmtree(io_path(folder))
                else:
                    continue
                entry.unlink()
                count+=1
            lock.unlink(missing_ok=True)
        except (OSError,ValueError,KeyError,TypeError):
            continue
    return count
