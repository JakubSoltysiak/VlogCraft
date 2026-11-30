from contextlib import contextmanager
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import wave

from benchmarks.phase3a_quality_context import (
    capture_raster, direct_managed_arguments, encoder_arguments, retain_reaudit_inputs, run_trial,
    verify_original_pcm, verify_original_clock,
)
from benchmarks.phase3a_segment_resume import Span


class QualityContextTests(unittest.TestCase):
    def test_explicit_picture_repair_preserves_saved_encoder_profile(self):
        state = {'output': {'width': 3840, 'height': 2160}}
        span = Span(57814, 57821, 57814, Fraction(60))
        target = Path('result.mp4')
        managed = ['ffmpeg', '-an', '-i', 'original.mp4', '-/filter_complex', 'graph.txt',
                   '-map', '[finished]', '-an', '-frames:v', '7', '-c:v', 'libx265',
                   '-preset', 'slow', '-crf', '20', '-x265-params', 'hdr10=1:pools=2:frame-threads=2',
                   '-pix_fmt', 'yuv420p10le', str(target)]

        def arguments(repair=None):
            with patch('benchmarks.phase3a_quality_context.render_engine.segment_command',
                       return_value=managed.copy()):
                return encoder_arguments(state, span, Path('oracle.yuv'), target, Path('.'), repair)

        baseline = arguments()
        roi = arguments('roi-10')
        cap = arguments('qpmax-24')
        feed_index = baseline.index('-vf') + 1
        parameter_index = baseline.index('-x265-params') + 1
        self.assertNotIn('original.mp4', baseline)
        self.assertEqual(baseline[baseline.index('-i') + 1], 'oracle.yuv')
        self.assertEqual(baseline[baseline.index('-frames:v') + 1], '7')
        self.assertEqual(roi[feed_index], baseline[feed_index] + ',addroi=x=0:y=0:w=iw:h=ih:qoffset=-1/10:clear=1')
        self.assertEqual(cap[parameter_index], baseline[parameter_index] + ':qpmax=24')
        roi[feed_index] = baseline[feed_index]
        cap[parameter_index] = baseline[parameter_index]
        self.assertEqual(roi, baseline)
        self.assertEqual(cap, baseline)
        with self.assertRaisesRegex(ValueError, 'Unknown bounded picture repair'):
            arguments('crf-18')

    def test_direct_managed_graph_uses_original_seek_and_context(self):
        state = {}
        span = Span(12, 19, 12, Fraction(60))
        clock = {'independent_prefix_frames': 3, 'independent_seek': '7/60'}
        target, work = Path('result.mp4'), Path('.')
        with patch('benchmarks.phase3a_quality_context.hdr_render.command',
                   return_value=['ffmpeg', '-x265-params', 'hdr10=1', str(target)]) as graph:
            command = direct_managed_arguments(state, span, clock, target, work)
            graph.assert_called_once_with(state, *span.seconds, target, work,
                                          camera_context=9, camera_seek=Fraction(7, 60))
        self.assertIn('hdr10=1:log-level=0', command)
        self.assertIn('-xerror', command)

    def test_managed_raster_capture_checks_every_original_encoder_hash(self):
        first, second = bytes(range(12)), bytes(reversed(range(12)))
        expected = [sha256(picture).hexdigest() for picture in (first, second)]
        state = {'output': {'width': 2, 'height': 2}}
        span = Span(12, 14, 12, Fraction(60))
        clock = {'independent_prefix_frames': 3, 'independent_seek': '7/60'}

        @contextmanager
        def fake_stream(*_):
            yield BytesIO(first + second)

        with (TemporaryDirectory() as folder,
              patch('benchmarks.phase3a_quality_context.canonical_command') as graph,
              patch('benchmarks.phase3a_quality_context.raw_stream', fake_stream)):
            work = Path(folder)
            raw = work / 'valid.yuv'
            result = capture_raster(state, span, clock, expected, raw, work, lambda: False)
            self.assertEqual(raw.read_bytes(), first + second)
            self.assertEqual(result, sha256(first + second).hexdigest())
            graph.assert_called_once_with(state, 12, 14, span.rate, work,
                                          origin=9, seek=Fraction(7, 60), opaque_camera=True)
            with self.assertRaisesRegex(ValueError, 'differs at original picture 13'):
                capture_raster(state, span, clock, [expected[0], expected[0]],
                               work / 'mismatch.yuv', work, lambda: False)

    def test_original_clock_rejects_conflicting_repeated_decode_identity(self):
        clock = {'source_pts': [91, 91], 'source_dts': [12, 13]}
        with self.assertRaisesRegex(ValueError, 'incomplete or inconsistent'):
            verify_original_clock(Path('original.mp4'), clock, Span(0, 2, 0, Fraction(60)), lambda: False)

    def test_original_clock_requires_same_independently_repeated_selection(self):
        source = Path('original.mp4')
        span = Span(12, 15, 12, Fraction(60))
        clock = {'source_pts': [91, 91, 93], 'source_dts': [12, 12, 14],
                 'source_time_base': '1/1000', 'format_start': '0', 'first_request': '1/10',
                 'independent_seek': '1/20', 'independent_prefix_frames': 1, 'repeated_selections': 1}
        stop = lambda: False

        @contextmanager
        def fake_packets(path, stream):
            self.assertEqual((path, stream), (source, 'v:0'))
            yield [{b'pts': b'91', b'dts': b'12'}, {b'pts': b'93', b'dts': b'14'}]

        with (patch('benchmarks.phase3a_quality_context.packet_records', fake_packets),
              patch('benchmarks.phase3a_quality_context.source_ids', return_value=[90, 91, 91, 93]) as ids):
            self.assertEqual(verify_original_clock(source, clock, span, stop),
                             {'verified_source_pictures': 3, 'repeated_source_selections': 1})
            selected_source, *args = ids.call_args.args
            self.assertEqual(selected_source.path, source)
            self.assertEqual(args, [Fraction(1, 20), span.rate, 4, Fraction(1, 1000), Fraction(0), stop])
            self.assertEqual(ids.call_args.kwargs, {'terminal_pts': 93})
            ids.return_value = [90, 91, 93, 93]
            with self.assertRaisesRegex(ValueError, 'repeated source selection differs'):
                verify_original_clock(source, clock, span, stop)

    def test_original_pcm_reference_checks_absolute_sample_positions(self):
        data = bytes(range(20))
        digest = sha256(data).hexdigest()
        excerpt = {'original_sample_range': [1, 3], 'pcm_sha256': sha256(data[4:12]).hexdigest()}
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'original.wav'
            with wave.open(str(path), 'wb') as audio:
                audio.setparams((2, 2, 48000, 5, 'NONE', 'not compressed'))
                audio.writeframes(data)
            verify_original_pcm(path, digest, excerpt, lambda: False)
            with self.assertRaisesRegex(ValueError, 'qualified original PCM changed'):
                verify_original_pcm(path, '0' * 64, excerpt, lambda: False)
            excerpt['original_sample_range'] = [2, 4]
            with self.assertRaisesRegex(ValueError, 'independent original PCM positions'):
                verify_original_pcm(path, digest, excerpt, lambda: False)

    def test_retaining_large_reaudit_inputs_is_opt_in_for_explicit_repairs(self):
        with self.assertRaisesRegex(ValueError, 'requires an explicit repair'):
            run_trial(None, None, None, None, None, retain_repair_inputs=True)

    def test_existing_master_and_scratch_stay_intact_when_retaining_reaudit_inputs(self):
        with TemporaryDirectory() as folder:
            result = Path(folder)
            work = result / 'scratch'
            work.mkdir()
            raw, video = work / 'raw.yuv', work / 'corrected.mp4'
            master = result / 'existing.mp4'
            originals = {raw: b'raster', video: b'corrected', master: b'previous verified master'}
            for path, contents in originals.items():
                path.write_bytes(contents)
            master.chmod(stat.S_IREAD)
            identities = {path: (path.stat().st_ino, path.stat().st_mtime_ns) for path in originals}
            retain_reaudit_inputs(raw, video, work, result, lambda: False)
            target = result / 're-audit-inputs'
            self.assertTrue((target / 'managed-main10.yuv').samefile(raw))
            self.assertTrue((target / 'repaired-video.mp4').samefile(video))
            self.assertEqual({path: path.read_bytes() for path in originals}, originals)
            self.assertEqual({path: (path.stat().st_ino, path.stat().st_mtime_ns) for path in originals}, identities)
            with self.assertRaisesRegex(ValueError, 'already exists'):
                retain_reaudit_inputs(raw, video, work, result, lambda: False)
            with self.assertRaisesRegex(ValueError, 'trial-owned scratch inputs'):
                retain_reaudit_inputs(raw, master, work, result, lambda: False)
            self.assertTrue((target / 'repaired-video.mp4').samefile(video))
            master.chmod(stat.S_IREAD | stat.S_IWRITE)

    def test_cancelled_reaudit_inputs_never_publish_the_directory(self):
        with TemporaryDirectory() as folder:
            result = Path(folder)
            work = result / 'scratch'
            work.mkdir()
            raw, video = work / 'raw.yuv', work / 'corrected.mp4'
            raw.write_bytes(b'raster')
            video.write_bytes(b'corrected')
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                retain_reaudit_inputs(raw, video, work, result, lambda: True)
            self.assertFalse((result / 're-audit-inputs').exists())
            self.assertEqual(raw.read_bytes(), b'raster')
            self.assertEqual(video.read_bytes(), b'corrected')
