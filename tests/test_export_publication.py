"""Kill an actual export owner on either side of the final filesystem operation."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import export_jobs
from project_store import io_path
import server


CHILD = """
import os, sys, time
from pathlib import Path
import server, export_jobs
work = Path(sys.argv[1])
dest = work / 'film.mp4'
state = server.default_state()
status = dict(status='rendering', frames=5, percent=99, path=None)
record = export_jobs.start(work, state, dest, {'overwrite': True}, status)
server.WORK = work
server.JOBS['export'] = dict(status, _receipt=record, _started=time.monotonic(), _last_receipt=0)
def render(snapshot, destination, temp, **options):
    part = temp / 'delivery.partial.mp4'
    part.write_bytes(b'checked-master')
    options['publish'](part, destination)
server.engine.render = render
replace = os.replace
def crash(part, target):
    if Path(target) == dest:
        if sys.argv[2] == 'before':
            os._exit(41)
        replace(part, target)
        os._exit(42)
    replace(part, target)
os.replace = crash
server.run_export(state, str(dest), overwrite=True)
raise AssertionError(server.JOBS['export'])
"""


class PublicationTests(unittest.TestCase):
    def interrupt(self, boundary):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        work = Path(area.name)
        target = work / 'film.mp4'
        # Identical prior bytes must never be mistaken for our newly published file.
        target.write_bytes(b'checked-master')
        previous_id = target.stat().st_ino
        outcome = subprocess.run([sys.executable, '-c', CHILD, str(work), boundary],
                                 capture_output=True, timeout=30,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        self.assertEqual(outcome.returncode, 41 if boundary == 'before' else 42, outcome.stderr)
        self.assertEqual(target.stat().st_ino == previous_id, boundary == 'before')
        return work, target

    def test_owner_exit_before_rename_preserves_identical_previous_master(self):
        work, target = self.interrupt('before')
        self.assertEqual(export_jobs.reconcile(work)['status'], 'interrupted')
        self.assertEqual(target.read_bytes(), b'checked-master')

    def test_owner_exit_after_rename_recovers_published_master(self):
        work, target = self.interrupt('after')
        recovered = export_jobs.reconcile(work)
        self.assertEqual((recovered['status'], recovered['path'], recovered['percent']),
                         ('done', str(target), 100))
        self.assertEqual(recovered, export_jobs.reconcile(work))

    def test_changed_master_with_same_length_and_mtime_is_never_certified(self):
        work, target = self.interrupt('after')
        original = target.stat()
        target.write_bytes(b'changed-master')
        os.utime(target, ns=(original.st_atime_ns, original.st_mtime_ns))
        self.assertEqual(export_jobs.reconcile(work)['status'], 'interrupted')
        self.assertEqual(target.read_bytes(), b'changed-master')

    def test_corrupt_intent_or_changed_project_cannot_recover_success(self):
        for name in ('publication.json', 'project.json'):
            with self.subTest(name=name):
                work, target = self.interrupt('after')
                next((work / 'export-jobs').glob('*/' + name)).write_bytes(b'{}')
                self.assertEqual(export_jobs.reconcile(work)['status'], 'interrupted')
                self.assertEqual(target.read_bytes(), b'checked-master')

    def test_cancel_during_hash_or_superseded_callback_preserves_previous_master(self):
        real_prepare = export_jobs.prepare_publication
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            dest, part = work/'film.mp4', work/'delivery.partial.mp4'
            dest.write_bytes(b'previous')
            part.write_bytes(b'complete')
            record = export_jobs.start(work, {}, dest, {}, {'status':'rendering'})
            job = {'_receipt':record, 'status':'rendering'}
            cancelled = threading.Event()
            def cancel_after_prepare(*args):
                signature = real_prepare(*args)
                cancelled.set()
                return signature
            with (patch.object(server, 'WORK', work), patch.dict(server.JOBS, export=job),
                  patch.dict(server.CANCEL, export=cancelled)):
                with patch.object(export_jobs, 'prepare_publication', side_effect=cancel_after_prepare):
                    with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                        server.publish_job_export(record['job_id'], part, dest, [], True)
                self.assertEqual(dest.read_bytes(), b'previous')
                cancelled.clear()
                with self.assertRaisesRegex(RuntimeError, 'owns publication'):
                    server.publish_job_export('stale', part, dest, [], True)
                server.publish_job_export(record['job_id'], part, dest, [], True)
                self.assertEqual(dest.read_bytes(), b'complete')
                self.assertTrue(job['_published'])

    def test_failed_intent_write_or_denied_rename_preserves_previous_master(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            dest, part = work/'film.mp4', work/'delivery.partial.mp4'
            dest.write_bytes(b'previous')
            part.write_bytes(b'complete')
            record = export_jobs.start(work, {}, dest, {}, {'status':'rendering'})
            job = {'_receipt':record, 'status':'rendering'}
            with (patch.object(server, 'WORK', work), patch.dict(server.JOBS, export=job),
                  patch.dict(server.CANCEL, export=threading.Event())):
                for fault in (patch.object(export_jobs, 'atomic_write', side_effect=OSError(28, 'disk full')),
                              patch.object(server, 'publish_export', side_effect=PermissionError('sharing violation'))):
                    with fault, self.assertRaises(OSError):
                        server.publish_job_export(record['job_id'], part, dest, [], True)
                    self.assertFalse(job.get('_published'))
                    self.assertEqual(dest.read_bytes(), b'previous')
                    self.assertEqual(part.read_bytes(), b'complete')

    def test_open_reader_and_long_destination_preserve_either_complete_generation(self):
        with tempfile.TemporaryDirectory(dir=io_path(tempfile.gettempdir())) as directory:
            root = Path(directory)
            for _ in range(6):
                root = root / ('long-output-directory-' * 2)
            root.mkdir(parents=True)
            target, part = root/'film.mp4', root/'verified.partial'
            target.write_bytes(b'old')
            part.write_bytes(b'new')
            record = export_jobs.start(root, {}, target, {}, {'status':'rendering'})
            job = {'_receipt':record, 'status':'rendering'}
            with (patch.object(server, 'WORK', root), patch.dict(server.JOBS, export=job),
                  patch.dict(server.CANCEL, export=threading.Event())):
                with target.open('rb') as previous:
                    if os.name == 'nt':
                        with self.assertRaises(PermissionError):
                            server.publish_job_export(record['job_id'], part, target, [], True)
                        self.assertEqual(target.read_bytes(), b'old')
                    else:
                        server.publish_job_export(record['job_id'], part, target, [], True)
                    self.assertEqual(previous.read(), b'old')
                if os.name == 'nt':
                    server.publish_job_export(record['job_id'], part, target, [], True)
                self.assertEqual(target.read_bytes(), b'new')
