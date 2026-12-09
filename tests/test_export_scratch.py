import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import export_scratch


class ExportScratchTests(unittest.TestCase):
    def test_dense_mastering_files_reclaimed_without_accepting_arbitrary_pcm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            for unknown in (False,True):
                with export_scratch.create(root,root/'output.mp4') as folder:
                    for name in ('graph_segment_00000.txt','programme-track-1.ffgraph','programme-track-1-premix.f64',
                                 'programme-track-5-part.f64','programme-premix.f64','programme-part.f64'):
                        (folder/name).write_bytes(b'generated')
                    if unknown:
                        (folder/'foreign-premix.f64').write_bytes(b'original')
                self.assertEqual(folder.exists(),unknown)
                if unknown:
                    self.assertEqual(export_scratch.clear(root,[]),0)
                    self.assertEqual((folder/'foreign-premix.f64').read_bytes(),b'original')

    def test_long_worker_staging_leases_and_cross_volume_copy(self):
        from contextlib import ExitStack
        from project_store import io_path
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            dest=root/('Long movie destination ' * 3).strip()/('Delivery shots ' * 5).strip()/'master.mp4'
            io_path(dest.parent).mkdir(parents=True)
            io_path(dest).write_bytes(b'previous movie')
            with ExitStack() as owned:
                with patch.object(export_scratch,'_deep_worker_folder',side_effect=lambda p: p==dest.parent):
                    worker,publish=export_scratch.render_directories(owned,root/'work',dest)
                self.assertNotEqual(worker,publish)
                self.assertEqual(len(list(export_scratch.catalog(root/'work').glob('*.json'))),2)
                self.assertEqual(export_scratch.clear(root/'work',[]),0)
                part=worker/'master.partial.mp4'
                part.write_bytes(b'validated movie'*100000)
                self.assertEqual(export_scratch.stage_for_publication(part,publish,lambda:False),part)
                with patch.object(export_scratch,'_same_volume',return_value=False):
                    calls=iter((False,True))
                    with self.assertRaisesRegex(RuntimeError,'cancelled'):
                        export_scratch.stage_for_publication(part,publish,lambda:next(calls))
                    stage=publish/'delivery.partial.mp4'
                    self.assertTrue(stage.is_file())
                    with self.assertRaises(FileExistsError):
                        export_scratch.stage_for_publication(part,publish,lambda:False)
                    stage.unlink()
                    self.assertEqual(export_scratch.stage_for_publication(part,publish,lambda:False).read_bytes(),part.read_bytes())
                    self.assertEqual(io_path(dest).read_bytes(),b'previous movie')
            self.assertFalse(worker.exists())
            self.assertFalse(publish.exists())
            self.assertEqual(list(export_scratch.catalog(root/'work').iterdir()),[])

    def crash_before_registration(self, root, *, incomplete=False):
        work, output = root / 'work', root / 'delivery'
        output.mkdir()
        destination = output / 'final.mp4'
        destination.write_bytes(b'validated previous master')
        script = """
import os
from pathlib import Path
import sys
import export_scratch

work, destination = map(Path, sys.argv[1:3])
replace = os.replace
def crash_before_publish(source, target):
    if Path(target).suffix == '.json':
        if export_scratch.clear(work, []) != 0:
            os._exit(75)
        os._exit(73)
    return replace(source, target)

def crash_before_write(record):
    os._exit(73)

if sys.argv[3] == 'incomplete':
    export_scratch.json.dumps = crash_before_write
os.replace = crash_before_publish
with export_scratch.create(work, destination):
    os._exit(74)
"""
        mode = 'incomplete' if incomplete else 'before-publish'
        child = subprocess.run([sys.executable, '-c', script, str(work), str(destination), mode],
                               capture_output=True, text=True, timeout=12)
        self.assertEqual(child.returncode, 73, child.stderr)
        scratch, = output.glob('.vlogcraft_*')
        return work, destination, scratch

    def test_abrupt_exit_before_registration_reclaims_pending_scratch_after_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            work, destination, scratch = self.crash_before_registration(Path(folder))
            root = export_scratch.catalog(work)
            self.assertEqual(sorted(path.suffix for path in root.iterdir()), ['.lock', '.tmp'])
            self.assertEqual(export_scratch.clear(work, [scratch]), 0)
            with patch('export_scratch.media_worker_uses', return_value=True):
                self.assertEqual(export_scratch.clear(work, []), 0)
            self.assertEqual(export_scratch.clear(work, []), 1)
            self.assertFalse(scratch.exists())
            self.assertEqual(list(root.iterdir()), [])
            with export_scratch.create(work, destination) as retry:
                (retry / 'delivery.partial.mp4').write_bytes(b'retry scratch')
            self.assertFalse(retry.exists())
            self.assertEqual(destination.read_bytes(), b'validated previous master')

    def test_incomplete_ownership_record_preserves_unproven_scratch(self):
        with tempfile.TemporaryDirectory() as folder:
            work, destination, scratch = self.crash_before_registration(Path(folder), incomplete=True)
            pending, = export_scratch.catalog(work).glob('*.tmp')
            self.assertEqual(pending.stat().st_size, 0)
            self.assertEqual(export_scratch.clear(work, []), 0)
            self.assertTrue((scratch / '.vlogcraft-owner').is_file())
            self.assertEqual(destination.read_bytes(), b'validated previous master')

    def test_pending_recovery_retries_after_marker_removed_and_rmdir_denied(self):
        with tempfile.TemporaryDirectory() as folder:
            work, destination, scratch = self.crash_before_registration(Path(folder))
            with patch.object(Path, 'rmdir', side_effect=PermissionError('injected rmdir denial')):
                self.assertEqual(export_scratch.clear(work, []), 0)
            self.assertEqual(list(scratch.iterdir()), [])
            self.assertEqual(export_scratch.clear(work, []), 1)
            self.assertEqual(list(export_scratch.catalog(work).iterdir()), [])
            self.assertEqual(destination.read_bytes(), b'validated previous master')

    def test_pending_recovery_preserves_foreign_content_and_hardlinks(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work, destination, scratch = self.crash_before_registration(root)
            original = root / 'camera.mov'
            original.write_bytes(b'original camera footage')
            apparent_export = scratch / 'segment_00000.mov'
            apparent_export.write_bytes(b'foreign file with an export-shaped name')
            self.assertEqual(export_scratch.clear(work, []), 0)
            self.assertEqual(apparent_export.read_bytes(), b'foreign file with an export-shaped name')
            apparent_export.unlink()

            os.link(original, apparent_export)
            marker = scratch / '.vlogcraft-owner'
            linked_marker = root / 'linked-marker'
            os.link(marker, linked_marker)
            self.assertEqual(export_scratch.clear(work, []), 0)
            self.assertTrue(apparent_export.samefile(original))
            self.assertEqual(original.read_bytes(), b'original camera footage')
            apparent_export.unlink()
            self.assertEqual(export_scratch.clear(work, []), 0)
            self.assertTrue(marker.samefile(linked_marker))
            linked_marker.unlink()
            self.assertEqual(export_scratch.clear(work, []), 1)
            self.assertEqual(destination.read_bytes(), b'validated previous master')

    def test_pending_recovery_requires_original_directory_and_marker_identities(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work, destination, scratch = self.crash_before_registration(root)
            moved = scratch.rename(root / 'moved-scratch')
            marker_bytes = (moved / '.vlogcraft-owner').read_bytes()
            scratch.mkdir()
            (scratch / '.vlogcraft-owner').write_bytes(marker_bytes)
            self.assertEqual(export_scratch.clear(work, []), 0)
            (scratch / '.vlogcraft-owner').unlink()
            self.assertEqual(export_scratch.clear(work, []), 0)
            self.assertTrue(scratch.is_dir())
            scratch.rmdir()
            moved.rename(scratch)

            marker = scratch / '.vlogcraft-owner'
            original = marker.rename(root / 'original-marker')
            marker.write_bytes(marker_bytes)
            self.assertEqual(export_scratch.clear(work, []), 0)
            self.assertEqual(marker.read_bytes(), marker_bytes)
            marker.unlink()
            original.rename(marker)
            self.assertEqual(export_scratch.clear(work, []), 1)
            self.assertEqual(destination.read_bytes(), b'validated previous master')

    def test_catalog_sync_out_of_space_preserves_master_and_allows_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            destination = root / 'final.mp4'
            destination.write_bytes(b'validated previous master')
            with patch('os.fsync', side_effect=OSError(errno.ENOSPC, 'injected full catalog volume')):
                with self.assertRaises(OSError) as caught:
                    with export_scratch.create(root, destination):
                        self.fail('Export started without syncing its catalog entry')
            self.assertEqual(caught.exception.errno, errno.ENOSPC)
            self.assertEqual(list(root.glob('.vlogcraft_*')), [])
            self.assertEqual(list(export_scratch.catalog(root).iterdir()), [])
            with export_scratch.create(root, destination) as retry:
                (retry / 'delivery.partial.mp4').write_bytes(b'retry scratch')
            self.assertFalse(retry.exists())
            self.assertEqual(destination.read_bytes(), b'validated previous master')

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
            # Catalog entries left by earlier builds have only the directory ID.
            entry, = export_scratch.catalog(root).glob('*.json')
            record = json.loads(entry.read_bytes())
            record.pop('marker')
            entry.write_text(json.dumps(record), encoding='utf-8')
            self.assertEqual(export_scratch.clear(root,[]),1)
            self.assertFalse(scratch.exists())

    def test_managed_caption_and_mastering_scratch_has_bounded_ownership(self):
        names = ('hdr_graph_segment_00000.txt', 'canvas-text-' + 'a' * 64 + '.png',
                 'programme.ffgraph', 'programme.wav', 'segment_00000.mov')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with export_scratch.create(root, root/'film.mp4') as scratch:
                for name in names:
                    (scratch/name).write_bytes(b'generated')
            self.assertFalse(scratch.exists())
            with export_scratch.create(root, root/'film.mp4') as scratch:
                foreign = scratch/'programme-original.wav'
                foreign.write_bytes(b'owner file')
            self.assertEqual(export_scratch.clear(root, []), 0)
            self.assertEqual(foreign.read_bytes(), b'owner file')

    def test_managed_lut_scratch_is_reclaimed_without_accepting_arbitrary_tables(self):
        token = 'ab' * 32
        names = [f'managed_{token}.cube', f'lut_{token}_3840_gbrpf32le.raw',
                 f'lut_{token}_640_gbrapf32le.raw']
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                with export_scratch.create(root, root/'film.mp4') as scratch:
                    for name in names:
                        (scratch/name).write_bytes(b'generated')
                        (scratch/(name + '.writing-ab_1c2d3.tmp')).write_bytes(b'incomplete')
                    (scratch/'vc-lut-write-q6_7k2ba.tmp').write_bytes(b'incomplete')
                    raise RuntimeError('cancelled')
            self.assertFalse(scratch.exists())
            for name in ('vc-lut-write-family.cube', 'managed_landscape.cube', f'lut_{token}_3840_camera.raw',
                         f'managed_{token}.cube.original.tmp'):
                with self.subTest(name=name), export_scratch.create(root, root/'film.mp4') as scratch:
                    foreign = scratch/name
                    foreign.write_bytes(b'original')
                self.assertEqual(export_scratch.clear(root, []), 0)
                self.assertEqual(foreign.read_bytes(), b'original')

    def test_long_managed_lut_name_in_registered_scratch(self):
        from project_store import io_path

        with tempfile.TemporaryDirectory(dir=io_path(tempfile.gettempdir())) as folder:
            root = Path(tempfile.gettempdir()) / Path(folder).name
            destination = root / ('d' * 120) / 'film.mp4'
            destination.parent.mkdir()
            with export_scratch.create(root, destination) as scratch:
                atlas = scratch / ('lut_' + 'a' * 64 + '_3840_gbrapf32le.raw')
                self.assertGreater(len(str(atlas)), 260)
                io_path(atlas).write_bytes(b'generated')
                self.assertTrue(export_scratch.owned_files(scratch))
            self.assertFalse(scratch.exists())

    def test_cancelled_and_failed_jobs_clean_known_scratch(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            with self.assertRaisesRegex(RuntimeError,'cancelled'):
                with export_scratch.create(root,root/'film.mp4') as scratch:
                    (scratch/'delivery.partial.mp4').write_bytes(b'partial')
                    raise RuntimeError('cancelled')
            self.assertFalse(scratch.exists())
