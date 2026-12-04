import copy
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch
import wave

import checkpoint_export as export
import export_jobs
import server


class CheckpointExportTests(unittest.TestCase):
    def test_overlap_completes_native_attestation_before_auditing_any_picture(self):
        slot = export.Slot(100, 103, 101, 103)
        state = {'output': {'width': 2, 'height': 2}}
        recipe = {'camera_route': 'indexed-camera'}
        clock = {'source_pts': [1, 2]}
        pictures = [bytes(12), b'\x01' * 12]
        admission = {'enabled': True}
        for matched in (True, False):
            with self.subTest(matched=matched), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                started = Event()

                @contextmanager
                def managed_feed(command, work, cancelled):
                    started.set()
                    yield BytesIO(b''.join(pictures))

                def native_base(state, slot, command, work, runtime, cancelled, start_raster):
                    start_raster(clock)
                    self.assertTrue(started.wait(5))
                    last = pictures[1] if matched else pictures[0]
                    (work/'raster-0.sha256').write_text(
                        ''.join(f'0,{sha256(picture).hexdigest()}\n' for picture in (pictures[0], last)), 'ascii')
                    return clock, {}

                with (patch.object(export, 'raster_overlap_admission', return_value=admission.copy()),
                      patch.object(export, 'indexed_base', side_effect=native_base),
                      patch.object(export, 'raster_command', return_value=['reference']) as command,
                      patch.object(export, 'raw_stream', side_effect=managed_feed),
                      patch.object(export.render_engine, 'segment_command', return_value=['-x265-params', 'pools=2']),
                      patch.object(export, 'audit_attempt', side_effect=RuntimeError('audit entered')) as audit):
                    message = 'audit entered' if matched else 'indexed raster differs from the original at picture 102'
                    with self.assertRaisesRegex((RuntimeError, ValueError), message):
                        export.build_slot(state, slot, root, recipe, root/'staged.mp4', root, root/'master.mp4',
                                          root, lambda: False, Mock(), lambda: None, None, raster_overlap=True)
                self.assertIs(command.call_args.args[-1], clock)
                if matched:
                    audit.assert_called_once()
                    self.assertEqual(audit.call_args.args[4], sha256(b''.join(pictures)).hexdigest())
                else:
                    audit.assert_not_called()
                self.assertFalse((root/'staged.mp4').exists())

    def test_overlap_drains_and_removes_incomplete_raster_on_native_failure(self):
        slot = export.Slot(0, 3, 0, 3)
        begun, drained = Event(), Event()
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            raster = work/'checkpoint.yuv'

            def partial_raster(state, slot, raster, work, clock, cancelled):
                with raster.open('xb') as stream:
                    stream.write(b'partial')
                    begun.set()
                    deadline = export.perf_counter()+5
                    while not cancelled() and export.perf_counter() < deadline:
                        drained.wait(.01)
                    self.assertTrue(cancelled())
                drained.set()
                raise ValueError('cancelled independent raster')

            def fail_native(state, slot, command, work, runtime, cancelled, start_raster):
                start_raster({'source_pts': [1, 2, 3]})
                self.assertTrue(begun.wait(5))
                raise export.NativeFailure('native worker failed')

            admission = {'enabled': True}
            with (patch.object(export, 'indexed_base', side_effect=fail_native),
                  patch.object(export, 'capture_raster', side_effect=partial_raster)):
                result = export.indexed_checkpoint({}, slot, [], work, work, raster, lambda: False, admission)
            self.assertEqual(result, (None, None, None, 'native worker failed'))
            self.assertEqual(admission['outcome'], 'native fallback')
            self.assertTrue(drained.is_set())
            self.assertFalse(raster.exists())

    def test_failed_independent_raster_stops_native_and_raises_original_error(self):
        slot = export.Slot(0, 3, 0, 3)
        native_started, native_drained = Event(), Event()
        failure = OSError('independent raster write failed')
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)

            def fail_raster(*_):
                self.assertTrue(native_started.wait(5))
                raise failure

            def native_base(state, slot, command, work, runtime, cancelled, start_raster):
                start_raster({'source_pts': [1, 2, 3]})
                native_started.set()
                deadline = export.perf_counter()+5
                while not cancelled() and export.perf_counter() < deadline:
                    native_drained.wait(.01)
                self.assertTrue(cancelled())
                native_drained.set()
                raise export.NativeFailure('native process drained after cancellation')

            with (patch.object(export, 'capture_raster', side_effect=fail_raster),
                  patch.object(export, 'indexed_base', side_effect=native_base)):
                with self.assertRaises(OSError) as error:
                    export.indexed_checkpoint({}, slot, [], work, work, work/'checkpoint.yuv',
                                              lambda: False, {'enabled': True})
            self.assertIs(error.exception, failure)
            self.assertTrue(native_drained.is_set())

    def test_video_recipe_survives_soundtrack_only_changes(self):
        state = {'output': dict.fromkeys(export.ENCODE_FIELDS, 60), 'assets': [
            {'id': 'v', 'path': 'camera.mp4', 'kind': 'video', 'hasAudio': True},
            {'id': 'a', 'path': 'music.wav', 'kind': 'audio', 'hasAudio': True},
        ], 'tracks': [
            {'id': 'picture', 'type': 'video', 'clips': [
                {'id': 'clip', 'kind': 'video', 'assetId': 'v', 'position': 0, 'start': 0, 'end': 10, 'volume': 1},
            ]},
            {'id': 'sound', 'type': 'audio', 'clips': [
                {'id': 'music', 'kind': 'audio', 'assetId': 'a', 'position': 0, 'start': 0, 'end': 9},
            ]},
        ]}
        pins = {'camera.mp4': 'a'*64, 'music.wav': 'b'*64}
        video = export.picture_project(state)
        slots = export.slots_for(video, 600)
        tracks = export.slot_tracks(video, slots[0], [])
        recipe = export.slot_recipe(video, slots[0], tracks, pins, {}, {}, None, 120, 'managed')
        pcm = export.identity(export.pcm_recipe(state, 0, 600, pins, export.audio_graph_scenes(state, 0, 600)))
        after = copy.deepcopy(state)
        after['tracks'][0]['clips'][0].update(volume=.4, keys={'volume': [{'value': .5}]})
        after['tracks'][1]['clips'][0]['position'] = 1
        picture = export.picture_project(after)
        self.assertEqual(export.slots_for(picture, 600), slots)
        tracks = export.slot_tracks(picture, slots[0], [])
        self.assertEqual(export.slot_recipe(picture, slots[0], tracks, pins, {}, {}, None, 120, 'managed'), recipe)
        self.assertNotEqual(export.identity(export.pcm_recipe(after, 0, 600, pins,
                                                            export.audio_graph_scenes(after, 0, 600))), pcm)
        self.assertNotEqual(export.slot_recipe(picture, slots[0], tracks, pins, {}, {}, None, 600, 'managed'), recipe)
        self.assertNotEqual(export.slot_recipe(picture, slots[0], tracks, pins, {}, {}, None, 120, 'prepared-camera'),
                            recipe)
        self.assertEqual(export.slot_recipe(picture, slots[0], tracks, pins, {}, {}, None, 120, 'managed', 2), recipe)
        self.assertNotIn('x265_pool', recipe)
        self.assertEqual(export.slot_recipe(picture, slots[0], tracks, pins, {}, {}, None, 120, 'managed', 8),
                         {**recipe, 'x265_pool': 8})

    @unittest.skipUnless(shutil.which('ffmpeg'), 'FFmpeg is required for the short PCM fixture')
    def test_selected_scene_pcm_binds_fade_history_from_an_earlier_audio_transition(self):
        cancel = lambda: False
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            source = work/'source.wav'
            with wave.open(str(source), 'wb') as audio:
                audio.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
                audio.writeframes(b'\x00\x40\x00\x40' * (4*48000))
            state = {'output': {'width': 16, 'height': 16, 'fps': 60},
                     'assets': [{'id': 'a', 'path': str(source), 'kind': 'audio', 'duration': 4, 'hasAudio': True}],
                     'tracks': [
                {'id': 'picture', 'type': 'video', 'clips': [
                    {'id': 'title', 'kind': 'title', 'position': 1.4, 'start': 0, 'end': 2},
                ]},
                {'id': 'sound', 'type': 'audio', 'clips': [
                    {'id': 'out', 'kind': 'audio', 'assetId': 'a', 'position': 0, 'start': .5,
                     'end': 1.5, 'speed': 1, 'volume': 1},
                    {'id': 'in', 'kind': 'audio', 'assetId': 'a', 'position': 1, 'start': .5,
                     'end': 3, 'speed': 1, 'volume': 1, 'fadeIn': 1.5,
                     'transitionIn': {'from': 'out', 'frames': 12, 'kind': 'linear'}},
                ]},
            ]}
            first, last = 93, 99
            pins = {str(source): export.hash_file(source, cancel)}

            def measure(project, name):
                scenes = list(export.audio_graph_scenes(project, first, last))
                recipe = export.pcm_recipe(project, first, last, pins, scenes)
                result = export.render_pcm(project, first, last, work/name, work,
                                           lambda command, cwd: export.run(command, cwd, cancel, timeout=30), cancel)
                return recipe, result

            before, pcm_before = measure(state, 'before.wav')
            state['tracks'][1]['clips'][1]['transitionIn']['frames'] = 24
            after, pcm_after = measure(state, 'after.wav')
            self.assertEqual(before['scenes'][0]['range'], after['scenes'][0]['range'])
            self.assertEqual(before['scenes'][0]['range'][0], 84)
            self.assertNotEqual(export.identity(before), export.identity(after))
            self.assertEqual(pcm_before['original_sample_range'], pcm_after['original_sample_range'])
            self.assertNotEqual(pcm_before['pcm_sha256'], pcm_after['pcm_sha256'])

    def test_closed_original_grid_and_terminal_partial(self):
        # The original failure cohort starts at 50134. The last two contexts
        # retain their original bounds and the output author starts at zero.
        with patch.object(export.render_engine, 'frame_spans', return_value=[(0, 50134), (50134, 57821)]):
            self.assertEqual(export.slots_for({}, 57821, [57694, 57821]),
                             [export.Slot(50134, 57821, 57694, 57814), export.Slot(50134, 57821, 57814, 57821)])
            self.assertEqual(export.slots_for({}, 57821, [57816, 57821]),
                             [export.Slot(50134, 57821, 57816, 57821)])

    def test_repair_proof_requires_distinct_reconstruction_complete_floor_and_compatible_header(self):
        recipe = {'policy': export.POLICY, 'output': {'width': 4, 'height': 4}}
        slot = export.Slot(100, 103, 101, 103)
        proof = self.repaired_proof(recipe)
        self.assertTrue(export.valid_proof(proof, recipe, slot))
        for field, value in (('roi', 'addroi=qoffset=-1/20'), ('decoded_sha256', ['b'*64]),
                             ('codec_sha256', 'd'*64), ('roi_effective', False),
                             ('decoded_sha256', proof['attempts'][0]['decoded_sha256'])):
            with self.subTest(field=field, value=value):
                invalid = copy.deepcopy(proof)
                invalid['attempts'][-1][field] = value
                self.assertFalse(export.valid_proof(invalid, recipe, slot))
        proof['attempts'][-1]['quality']['per_frame_squared_error'][1] = 100000
        self.assertFalse(export.valid_proof(proof, recipe, slot))

    def test_wide_pool_repair_requires_verified_configuration_on_both_attempts(self):
        recipe = {'policy': export.POLICY, 'output': {'width': 4, 'height': 4}, 'x265_pool': 8}
        slot = export.Slot(100, 103, 101, 103)
        proof = self.repaired_proof(recipe)
        for attempt in reversed(proof['attempts']):
            self.assertFalse(export.valid_proof(proof, recipe, slot))
            attempt['verified_x265_pool'] = 8
        self.assertTrue(export.valid_proof(proof, recipe, slot))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg is required for the short fixture')
    def test_managed_checkpoint_verifies_wide_pool_and_keeps_quality_repair_conditional(self):
        from test_hdr_color import project

        state = project([])
        state['output'].update(fps=60, crf=20, preset='slow', bitrate=60)
        slot = export.Slot(0, 3, 0, 3)
        recipe = export.slot_recipe(state, slot, [], {}, {}, {}, None, 120, 'managed', 8)
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            staged = work/'staged.mp4'
            proof = export.build_slot(state, slot, work, recipe, staged, work, work/'delivery.mp4', None,
                                      lambda: False, lambda *_: None, lambda: None, None)
            self.assertEqual(proof['provider'], 'managed')
            self.assertEqual([(a['roi'], a['verified_x265_pool']) for a in proof['attempts']], [(None, 8)])
            self.assertTrue(export.valid_proof(proof, recipe, slot))
            self.assertTrue(staged.is_file())

    def test_resume_uses_frozen_execution_options_and_defaults_legacy_jobs(self):
        state = server.default_state()
        state['tracks'][0]['clips'].append(server.default_title(0))
        handler = server.Handler.__new__(server.Handler)
        handler.path = '/api/export/resume'
        handler.check_origin = lambda: True
        handler.json_response = Mock()
        with tempfile.TemporaryDirectory() as temporary:
            profile = Path(temporary)
            destination = profile/'delivery.mp4'
            options = {'checkpoint_export': True, 'frame_range': [0, 3], 'grid': 120}
            for pool, overlap, extra in ((8, True, {'x265_pool': 8, 'raster_overlap': True}), (2, False, {})):
                with self.subTest(pool=pool, overlap=overlap):
                    record = export_jobs.start(profile, state, destination, {**options, **extra}, {'status': 'cancelled'})
                    handler.read_json = lambda: {'jobId': record['job_id'], 'checkpointX265Pool': 10-pool,
                                                 'checkpointRasterOverlap': not overlap}
                    with (patch.object(server, 'WORK', profile), patch.object(server, 'validate_document', return_value=state),
                          patch.dict(os.environ, VLOGCRAFT_CHECKPOINT_RASTER_OVERLAP='1'),
                          patch.object(server, 'start_checkpoint_job', return_value='resumed') as start):
                        handler.do_POST()
                    start.assert_called_once_with(state, destination.resolve(), False, [0, 3], 120, 'indexed', pool, overlap)
                    handler.json_response.assert_called_with({'started': True, 'jobId': 'resumed'})

    def test_checkpoint_job_freezes_opt_in_and_keeps_default_record_compatible(self):
        state = server.default_state()
        slot = export.Slot(0, 3, 0, 3)
        with (tempfile.TemporaryDirectory() as temporary,
            patch.object(server, 'WORK', Path(temporary)), patch.object(server, 'require_export_slot'),
            patch.object(server, 'EXPORT_THREAD', None), patch.dict(server.JOBS), patch.dict(server.CANCEL, export=Event()),
            patch.object(export, 'preflight', return_value=3), patch.object(export, 'slots_for', return_value=[slot]),
            patch.object(server.threading, 'Thread') as launch,
            patch.object(export_jobs, 'write', side_effect=PermissionError('status replacement denied')) as rewrite,
        ):
            destination = Path(temporary)/'master.mp4'
            for overlap in (False, True):
                job_id = server.start_checkpoint_job(state, destination, False, None, 120, x265_pool=8,
                                                     raster_overlap=overlap)
                record = json.loads((Path(temporary)/'export-jobs'/job_id/'status.json').read_bytes())
                self.assertEqual(record['status']['jobId'], job_id)
                self.assertEqual(server.JOBS['export']['jobId'], job_id)
                self.assertEqual(record['started_utc'], record['updated_utc'])
                self.assertEqual(record['options']['x265_pool'], 8)
                self.assertEqual(record['options'].get('raster_overlap'), True if overlap else None)
                self.assertEqual(launch.call_args.kwargs['args'][-1], overlap)
            with self.assertRaisesRegex(ValueError, 'overlap checkpoint rasterization'):
                server.start_checkpoint_job(state, destination, False, None, 120, raster_overlap=1)
            rewrite.assert_not_called()

    def test_overlap_request_reuses_checkpoint_created_by_sequential_job(self):
        slot = export.Slot(100, 103, 101, 103)
        output = {**dict.fromkeys(export.ENCODE_FIELDS, 60), 'width':4, 'height':4}
        state = {'output':output, 'tracks':[], 'assets':[]}
        inputs = state, state, [slot], [[]], {}, [], []

        def encode(state, slot, folder, recipe, staged, profile, destination, runtime, cancelled, progress,
                   verify_dependencies, required_codec, raster_overlap):
            self.assertFalse(raster_overlap)
            proof = self.repaired_proof(recipe)
            staged.write_bytes(b'verified checkpoint')
            proof['attempts'][-1].update(sha256=export.hash_file(staged,cancelled), bytes=staged.stat().st_size)
            export.commit_checkpoint(folder, staged, proof, cancelled)
            return proof

        def assemble(state, slots, staged, proofs, work, *args):
            candidate = work/'checkpoint-candidate.mp4'
            candidate.write_bytes(staged[0].read_bytes())
            return candidate, {'verified_pictures':slot.count, 'aac':{'audio_endpoint_samples':slot.count*800}}

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tool = root/'media-tool.exe'
            tool.write_bytes(b'pinned tool')
            options = {'cancelled':lambda:False, 'progress':Mock(), 'publish':os.replace, 'own_analysis':Mock()}
            with (patch.object(export, 'plan_inputs', return_value=inputs), patch.object(export, 'module_pins', return_value={}),
                  patch.object(export, 'pcm_recipe', return_value={}), patch.object(export.shutil, 'which', return_value=str(tool)),
                  patch.object(export, 'build_slot', side_effect=encode) as build,
                  patch.object(export, 'assemble', side_effect=assemble)):
                baseline = export.export(state, root/'serial.mp4', root, None, **options)
                candidate = export.export(state, root/'overlap.mp4', root, None, raster_overlap=True, **options)
            build.assert_called_once()
            self.assertEqual((baseline['reusedCheckpoints'], candidate['reusedCheckpoints']), (0, 1))
            self.assertTrue(candidate['checkpointRasterOverlap'])
            self.assertEqual((candidate['rasterOverlapCheckpoints'], candidate['rasterOverlapSequentialCheckpoints']), (0, 0))
            reports = [export.read_record(path) for path in (export.store_root(root)/'outputs').glob('*.json')]
            self.assertEqual(len(reports), 2)
            self.assertEqual(reports[0]['identity'], reports[1]['identity'])
            self.assertEqual(reports[0]['output_sha256'], reports[1]['output_sha256'])

    @staticmethod
    def repaired_proof(recipe):
        base = {'picture_count': 2, 'closed_idr': True, 'exact_video_pts': True, 'static_hdr_matches': True,
                'codec_sha256': 'c'*64, 'packet_sha256': ['SHA256:'+'1'*64]*2,
                'decoded_sha256': ['b'*64]*2,
                'quality': export.quality_report([100000, 1], 4, 4, [(0, 2)]),
                'roi': None, 'sha256': 'f'*64, 'state': 'rejected'}
        repaired = dict(base, roi=export.ROI, roi_effective=True, config_matches_base=True,
                        sha256='d'*64, decoded_sha256=['d'*64]*2, state='passed',
                        quality=export.quality_report([100, 1], 4, 4, [(0, 2)]))
        return {'recipe': recipe, 'provider': 'managed', 'attempts': [base, repaired],
                'canonical_raster_sha256': '0'*64, 'canonical_picture_sha256': ['0'*64]*2}

    def test_changed_artifact_with_unchanged_size_and_timestamp_is_not_reused(self):
        recipe = {'policy': export.POLICY, 'output': {'width': 4, 'height': 4}}
        slot = export.Slot(100, 103, 101, 103)
        proof = self.repaired_proof(recipe)
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            source = folder/'source.mp4'
            source.write_bytes(b'original')
            digest = export.hash_file(source, lambda: False)
            artifact = folder/f'{digest}.mp4'
            source.rename(artifact)
            proof['attempts'][-1].update(sha256=digest, bytes=8)
            export.write_record(folder/'receipt.json', proof)
            target = folder/'staged.mp4'
            self.assertEqual(export.stage_existing(folder, recipe, slot, target, lambda: False), proof)
            self.assertEqual(target.read_bytes(), b'original')
            target.unlink()
            stat = artifact.stat()
            artifact.write_bytes(b'changed!')
            os.utime(artifact, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            self.assertIsNone(export.stage_existing(folder, recipe, slot, target, lambda: False))
            self.assertFalse(target.exists())
            self.assertTrue((folder/'receipt.json').is_file())

    def test_resume_reads_only_the_authenticated_frozen_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            profile = Path(temporary)
            saved = {'name': 'Original project', 'tracks': []}
            receipt = export_jobs.start(profile, saved, profile/'output.mp4',
                                        {'checkpoint_export': True}, {'status': 'cancelled'})
            job = receipt['job_id']
            self.assertEqual(export.open_resume(profile, job), (receipt, saved))
            snapshot = profile/'export-jobs'/job/'project.json'
            snapshot.write_text('{"name":"Different project"}')
            with self.assertRaisesRegex(ValueError, 'snapshot is invalid'):
                export.open_resume(profile, job)

    @unittest.skipUnless(os.name == 'nt', 'Tests extended-length paths on Windows')
    def test_long_local_checkpoint_store_commits_and_reopens_in_fresh_process(self):
        from project_store import io_path

        temp_parent = Path(tempfile.gettempdir())
        with tempfile.TemporaryDirectory(dir=io_path(temp_parent)) as temporary:
            root = temp_parent/Path(temporary).name
            profile = root/('isolated-checkpoint-profile-' * 5)
            while len(str(profile)) < 225:
                profile /= 'workstation-export-profile'
            io_path(profile).mkdir(parents=True)
            destination = root/'documented-output.mp4'
            record = export_jobs.start(profile, {'name': 'checkpoint-export'}, destination,
                                       {'checkpoint_export': True}, {'status': 'cancelled'})
            self.assertEqual(record['destination'], str(destination))
            self.assertGreater(len(str(profile/'export-jobs'/record['job_id']/'status.json')), 260)
            owner = export.store_root(profile)
            owner.mkdir()
            (owner/'slots').mkdir()
            (owner/'outputs').mkdir()
            slot = export.Slot(100, 103, 101, 103)
            recipe = {'policy': export.POLICY, 'output': {'width': 4, 'height': 4}}
            proof = self.repaired_proof(recipe)
            key = export.identity(recipe)
            folder = profile/'export-checkpoints'/'slots'/key
            io_path(folder).mkdir()
            with export.create(profile, destination) as scratch:
                target = scratch/'checkpoint-base.mp4'
                target.write_bytes(b'checked-artifact')
                digest = export.hash_file(target, lambda: False)
                proof['attempts'][-1].update(sha256=digest, bytes=target.stat().st_size)
                artifact = export.commit_checkpoint(folder, target, proof, lambda: False)
                self.assertGreater(len(str(folder/f'{digest}.mp4')), 260)
                self.assertEqual(artifact.read_bytes(), b'checked-artifact')
            self.assertFalse(scratch.exists())
            output_receipt = profile/'export-checkpoints'/'outputs'/f"{export.identity(str(destination))}-{digest}.json"
            export.write_record(output_receipt, {'sha256': digest})
            child = r"""
import sys
from pathlib import Path
import checkpoint_export as export
profile, output_receipt, job, key, staged = sys.argv[1:]
prior, snapshot = export.open_resume(profile, job)
assert prior['destination'] == str(Path(staged).with_name('documented-output.mp4'))
assert snapshot['name'] == 'checkpoint-export'
folder = Path(profile) / 'export-checkpoints' / 'slots' / key
proof = export.read_record(folder / 'receipt.json')
slot = export.Slot(100, 103, 101, 103)
assert export.stage_existing(folder, proof['recipe'], slot, Path(staged), lambda: False) == proof
assert export.read_record(Path(output_receipt))['sha256'] == proof['attempts'][-1]['sha256']
"""
            staged = root/'staged.mp4'
            result = subprocess.run([sys.executable, '-c', child, str(profile), str(output_receipt),
                                     record['job_id'], key, str(staged)], capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(staged.read_bytes(), b'checked-artifact')

    @unittest.skipUnless(os.name == 'nt', 'Tests explicit Windows path spellings')
    def test_extended_path_forms_preserve_drive_and_unc_names(self):
        from project_store import io_path

        for original, expected in ((r'C:\archive\project', r'\\?\C:\archive\project'),
                                   (r'\\host\share\project', r'\\?\UNC\host\share\project')):
            with self.subTest(original=original):
                self.assertEqual(str(io_path(original)), expected)
                self.assertEqual(io_path(io_path(original)), io_path(original))


if __name__ == '__main__':
    unittest.main()
