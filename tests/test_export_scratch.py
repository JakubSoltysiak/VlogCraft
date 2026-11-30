import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import export_scratch


class ExportScratchTests(unittest.TestCase):
    def test_denied_catalog_publication_removes_unregistered_scratch_and_allows_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work, output = root / 'work', root / 'delivery'
            output.mkdir()
            destination = output / 'final.mp4'
            destination.write_bytes(b'validated previous master')
            replace = os.replace

            def deny_entry(source, target):
                target = Path(target)
                if target.parent.name == 'export-ownership' and target.suffix == '.json':
                    raise PermissionError('injected export scratch catalog publication denial')
                return replace(source, target)

            with patch('os.replace', side_effect=deny_entry):
                with self.assertRaisesRegex(PermissionError, 'injected export scratch catalog publication denial'):
                    with export_scratch.create(work, destination):
                        self.fail('Export started without a catalog entry')
            self.assertEqual(list(output.iterdir()), [destination])
            self.assertEqual(list(export_scratch.catalog(work).iterdir()), [])
            self.assertEqual(export_scratch.clear(work, []), 0)
            with export_scratch.create(work, destination) as scratch:
                self.assertEqual(export_scratch.clear(work, []), 0)
                (scratch / 'delivery.partial.mp4').write_bytes(b'retry scratch')
            self.assertFalse(scratch.exists())
            self.assertEqual(list(export_scratch.catalog(work).iterdir()), [])
            self.assertEqual(destination.read_bytes(), b'validated previous master')

    def test_unregistered_cleanup_preserves_foreign_file_added_during_catalog_failure(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            foreign = []

            def deny_entry(source, target):
                scratch = root / ('.vlogcraft_' + Path(target).stem)
                path = scratch / 'linked-original.mp4'
                path.write_bytes(b'foreign source')
                foreign.append(path)
                raise PermissionError('injected catalog failure after foreign file appeared')

            with patch('os.replace', side_effect=deny_entry):
                with self.assertRaisesRegex(PermissionError, 'injected catalog failure'):
                    with export_scratch.create(root, root / 'final.mp4'):
                        self.fail('Export started without a catalog entry')
            self.assertEqual(len(foreign), 1)
            self.assertEqual(foreign[0].read_bytes(), b'foreign source')
            self.assertEqual(list(foreign[0].parent.iterdir()), foreign)
            self.assertEqual(list(export_scratch.catalog(root).iterdir()), [])

    def test_export_cleanup_excludes_active_job_and_foreign_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            destination=root/'final.mp4'
            with export_scratch.create(root,destination) as scratch:
                (scratch/'segment_00000.mov').write_bytes(b'media')
                self.assertGreater(export_scratch.usage(root),0)
                self.assertEqual(export_scratch.clear(root,[]),0)
            self.assertFalse(scratch.exists())
            self.assertEqual(export_scratch.usage(root),0)
            with export_scratch.create(root,destination) as scratch:
                (scratch/'user-image.png').write_bytes(b'source')
            self.assertEqual(export_scratch.clear(root,[]),0)
            self.assertEqual((scratch/'user-image.png').read_bytes(),b'source')

    def test_abrupt_owner_exit_is_reclaimable_only_when_unused(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            script=("import export_scratch,os,sys; context=export_scratch.create(sys.argv[1],sys.argv[2]);"
                    "work=context.__enter__(); (work/'segment_00000.mov').write_bytes(b'render');"
                    "print(work,flush=True); os._exit(0)")
            child=subprocess.run([sys.executable,'-c',script,str(root),str(root/'film.mp4')],
                                 capture_output=True,text=True,check=True,timeout=12)
            scratch=Path(child.stdout.strip())
            kept=scratch/'segment_00000.mov'
            self.assertEqual(export_scratch.clear(root,[kept]),0)
            with patch('export_scratch.media_worker_uses',return_value=True):
                self.assertEqual(export_scratch.clear(root,[]),0)
            self.assertEqual(kept.read_bytes(),b'render')
            self.assertEqual(export_scratch.clear(root,[]),1)
            self.assertFalse(scratch.exists())

    def test_cancelled_and_failed_jobs_clean_known_scratch(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with self.assertRaisesRegex(RuntimeError,'cancelled'):
                with export_scratch.create(root,root/'film.mp4') as scratch:
                    (scratch/'delivery.partial.mp4').write_bytes(b'partial')
                    raise RuntimeError('cancelled')
            self.assertFalse(scratch.exists())
