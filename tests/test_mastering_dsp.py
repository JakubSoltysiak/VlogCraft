from copy import deepcopy
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import MagicMock, patch
import wave

import numpy as np

import mastering_dsp as dsp
import server
import timing


class MasteringDspTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name)
        self.state = server.default_state()
        self.state['output']['fps'] = '30000/1001'
        self.rate = timing.rate(self.state['output']['fps'])

    def source(self, name, signal):
        path = self.work / f'{name}.wav'
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', signal,
                        '-c:a', 'pcm_f32le', str(path)], check=True, capture_output=True)
        asset = {'id': name, 'kind': 'audio', 'path': str(path), 'name': path.name,
                 **server.probe(path)}
        self.state['assets'].append(asset)
        return asset

    def clip(self, asset, track=2, *, at=0, **changes):
        clip = server.default_clip(asset, position=float(at/self.rate))
        clip.update(changes)
        self.state['tracks'][track]['clips'].append(clip)
        return clip

    def run_audio(self, first, last, *, floating=True, premix=None):
        result = subprocess.run(
            dsp.command(self.state, first, last, None, floating=floating, pipe=True,
                        graph_path=self.work/'programme.ffgraph',premix_cache=premix), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode('utf-8', 'replace'))
        return result.stdout

    def render_wav(self, name, first, last):
        path = self.work/name
        subprocess.run(dsp.command(self.state, first, last, path, graph_path=self.work/'programme.ffgraph'),
                       check=True, capture_output=True)
        return path

    def test_intersample_peak_linking_float_overload_and_decoded_delivery(self):
        asset = self.source('intersample',
                            'aevalsrc=1.2*sin(PI*n/2+PI/4)|.3*sin(PI*n/2+PI/4):s=48000:d=2.002')
        with self.assertRaisesRegex(ValueError, 'dBTP ceiling'):
            dsp.verify_peak(asset['path'], -1)
        raw_meter = dsp.verify_peak(asset['path'], 3)
        self.assertLess(raw_meter['samplePeakDbfs'], 0)
        self.assertGreater(raw_meter['truePeakDbtp'], 1)

        self.clip(asset)
        self.clip(asset, track=3)
        end = dsp.bounds(self.state)
        unprotected = np.frombuffer(self.run_audio(0, end), '<f4').reshape(-1, 2)
        self.assertGreater(np.abs(unprotected[:, 0]).max(), 1.65)

        self.state['output']['mastering'] = {'version': 1, 'limiter': {'ceilingDbtp': -1}}
        protected = np.frombuffer(self.run_audio(0, end), '<f4').reshape(-1, 2)
        self.assertEqual(len(protected), end)
        np.testing.assert_array_equal(protected[:, 0], protected[:, 1]*4)
        self.assertGreater(np.abs(protected[-128:]).max(), .3)
        canonical = self.render_wav('canonical.wav', 0, end)
        with wave.open(str(canonical), 'rb') as reader:
            self.assertEqual((reader.getnchannels(), reader.getframerate(), reader.getnframes()),
                             (2, 48000, end))
        pcm_meter = dsp.verify_peak(canonical, -1)
        self.assertLessEqual(pcm_meter['truePeakDbtp'], -1)
        delivery = self.work/'delivery.m4a'
        subprocess.run(['ffmpeg', '-v', 'error', '-i', str(canonical), '-c:a', 'aac',
                        '-b:a', '256k', str(delivery)], check=True, capture_output=True)
        delivery_meter = dsp.verify_peak(delivery, -1)
        self.assertLessEqual(delivery_meter['truePeakDbtp'], -1)

    def test_nonzero_crossfade_seek_and_adjacent_windows_are_byte_identical(self):
        music = self.source('music441', 'aevalsrc=.48*sin(2*PI*440*t):s=44100:d=12')
        voice = self.source('voice48', r'aevalsrc=if(between(t\,1\,2)\,.7\,.02)*sin(2*PI*260*t):s=48000:d=6')
        rate = self.rate
        music_clip = self.clip(music, at=15, start=.45, end=9.459, speed=1.25, fadeIn=.12,
                               keys={'volume': [{'time': .45, 'value': .7, 'mode': 'linear'},
                                                {'time': 3., 'value': .8, 'mode': 'hold'}]})
        music_clip['mastering'] = {'version': 1, 'compressor': {'thresholdDb': -25, 'ratio': 2.5,
                                   'attackMs': 13, 'releaseMs': 173, 'kneeDb': 8, 'makeupDb': 2}}
        cut = 15 + timing.frame_at((timing.rational(music_clip['end']) -
                                    timing.rational(music_clip['start'])) / timing.rational(music_clip['speed']), rate)
        self.clip(music, at=cut, start=1.2, end=4.4, fadeOut=.16,
                  transitionIn={'from': music_clip['id'], 'kind': 'equal-power', 'frames': 12})
        self.clip(voice, track=3, at=122, start=.3, end=4.25, pan=-.5)
        music_track = self.state['tracks'][2]
        music_track['volume'] = .7
        music_track['mastering'] = {'version': 1, 'duck': {'points': [
            [0, 0], [240000, 0], [245000, -11], [379000, -11], [411000, 0]]}}
        self.state['output']['mastering'] = {'version': 1, 'limiter': {'ceilingDbtp': -1}}
        dsp.admit(self.state)
        end = dsp.bounds(self.state)
        cut_sample = timing.sample_at(cut, rate)
        self.assertGreater(end, 8*48000)
        self.assertLess(cut_sample, 8*48000)
        for floating, bytes_per_sample in ((True, 8), (False, 4)):
            with patch.object(dsp,'_shared_duck_available',return_value=False):
                reference = self.run_audio(0, end, floating=floating)
            self.assertEqual(len(reference), end*bytes_per_sample)
            self.assertEqual(self.run_audio(0, end, floating=floating),reference)
            windows = (0, 22001, cut_sample, 8*48000, end)
            self.assertEqual(reference, b''.join(self.run_audio(first, last, floating=floating)
                             for first, last in zip(windows, windows[1:])))
            for first, last in ((cut_sample-1243, cut_sample+776), (384782, 385183), (end-711, end)):
                self.assertEqual(self.run_audio(first, last, floating=floating),
                                 reference[first*bytes_per_sample:last*bytes_per_sample])

    def test_compressor_attack_release_and_stereo_link(self):
        # A sustained level step makes gain reduction measurable independently of the filter.
        level = r'if(between(t\,0.5\,1.5)\,0.8\,0.04)'
        tone = f'{level}*sin(2*PI*1000*t)'
        source = self.source('level-step', f'aevalsrc={tone}|0.25*{tone}:s=48000:d=3')
        clip = self.clip(source)
        end = dsp.bounds(self.state)

        def stereo():
            return np.frombuffer(self.run_audio(0, end), '<f4').reshape(-1, 2)

        original = stereo()
        clip['mastering'] = {'version': 1, 'compressor': {'thresholdDb': -18, 'ratio': 2,
                             'attackMs': 30, 'releaseMs': 240, 'kneeDb': 0, 'makeupDb': 0}}
        processed = stereo()
        np.testing.assert_array_equal(processed[:, 0], processed[:, 1]*4)

        def gain(first_ms, last_ms):
            window = slice(first_ms*48, last_ms*48)
            return 10*np.log10(np.mean(processed[window, 0]**2)/np.mean(original[window, 0]**2))

        self.assertAlmostEqual(gain(300, 400), 0, delta=0.02)
        self.assertGreater(gain(500, 503), gain(1100, 1300)+2)
        self.assertLess(gain(1100, 1300), -5)
        self.assertLess(gain(1500, 1510), -3)
        self.assertAlmostEqual(gain(2700, 2800), 0, delta=0.02)

    def test_partitioned_mix_keeps_float_order_and_continuous_limiter_beyond_64_cuts(self):
        asset = self.source('texture', 'aevalsrc=.64*sin(2*PI*225*t*t)|.83*sin(2*PI*315*t*t):s=44100:d=3')
        bed = self.source('bed', 'aevalsrc=.3*sin(2*PI*83*t)|.4*sin(2*PI*71*t):s=48000:d=8')
        for i in range(65):
            self.clip(asset, at=i*3, start=(1+i%17)/30, end=(5+i%17)/30, fadeIn=.006, speed=1.25,
                      mastering={'version':1, 'compressor': {'thresholdDb':-25,'ratio':2.5,
                          'attackMs':10,'releaseMs':120,'kneeDb':5,'makeupDb':3}})
        self.clip(bed, track=3, at=1, volume=.7, fadeOut=.12)
        self.state['tracks'][3]['mastering'] = {'version':1, 'duck': {'points': [
            [i*9000, -6 if i%2 else 0] for i in range(43)]}}
        end = dsp.bounds(self.state)
        first = timing.sample_at(117, self.rate)+13
        for limiter in ({'ceilingDbtp': -5}, {'ceilingDbtp': -5, 'enabled': False}):
            self.state['output']['mastering'] = {'version':1, 'limiter':limiter}
            dsp.check_admission(self.state)
            with patch.object(dsp, 'PARTITION_INPUTS', 80):
                reference = self.run_audio(0, end, floating=True)
            self.assertEqual(len(reference), end*8)
            self.assertEqual(self.run_audio(0, end, floating=True), reference)
            self.assertEqual(self.run_audio(first, end, floating=True), reference[first*8:])

    def test_partition_cache_matches_canonical_samples_and_fences_same_size_rewrites(self):
        source=self.source('tone','aevalsrc=.5*sin(2*PI*221*t)|.25*sin(2*PI*431*t):s=44100:d=1')
        for i in range(5):
            self.clip(source,at=3*i,start=.03,end=.13,fadeOut=.02)
        self.state['output']['mastering']={'version':1,'limiter':{'ceilingDbtp':-3}}
        end=dsp.bounds(self.state)
        reference=self.run_audio(0,end)
        cache=dsp.PremixCache(self.work,max_bytes=1024**2)
        try:
            with patch.object(dsp,'PARTITION_INPUTS',2):
                self.assertEqual(self.run_audio(0,end,premix=cache),reference)
                self.assertEqual(cache.hits,0)
                self.assertEqual(self.run_audio(4013,end,premix=cache),reference[4013*8:])
                self.assertEqual(cache.hits,3)
                # The path, import data, byte count and modification date stay identical.
                path=Path(source['path']);stat=path.stat();data=path.read_bytes()
                start=data.index(b'data')+8
                path.write_bytes(data[:start]+bytes(len(data)-start))
                os.utime(path,ns=(stat.st_atime_ns,stat.st_mtime_ns))
                rewritten=self.run_audio(0,end,premix=cache)
                self.assertNotEqual(rewritten,reference)
                self.assertEqual(cache.hits,3)
                self.assertEqual(rewritten,self.run_audio(0,end))
                self.assertLessEqual(cache.bytes,cache.max_bytes)
        finally:
            cache.close()
        self.assertFalse(list(self.work.glob('vc-audio-*')))

    def test_partition_cache_files_disappear_on_abrupt_process_exit(self):
        protected=self.work/'vc-audio-external.f64'
        protected.write_bytes(b'Independent file in the same directory')
        program='''
from pathlib import Path
import sys
from mastering_dsp import PremixCache
root = Path(sys.argv[1])
part = root/'partition.f64'
part.write_bytes(bytes(4096))
cache = PremixCache(root)
cache.retain('partition', part, 4096, lambda: False)
assert cache.bytes == 4096
assert not part.exists()
print('ready', flush=True)
sys.stdin.read(1)
'''
        with subprocess.Popen([sys.executable,'-c',program,str(self.work)],stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE) as worker:
            try:
                self.assertEqual(worker.stdout.readline().strip(),b'ready')
                cached=[item for item in self.work.iterdir() if item!=protected]
                self.assertEqual([item.stat().st_size for item in cached],[4096] if os.name=='nt' else [])
                self.assertFalse(any(item.is_dir() for item in cached))
            finally:
                worker.kill()
                worker.communicate(timeout=10)
        self.assertEqual(list(self.work.iterdir()),[protected])
        self.assertEqual(protected.read_bytes(),b'Independent file in the same directory')

    def test_frozen_ducking_multiplies_manual_gain_and_does_not_change_other_audio(self):
        music = self.source('constant', 'aevalsrc=.5|.25:s=48000:d=2.002')
        other = self.source('other', 'aevalsrc=.1|-.15:s=48000:d=2.002')
        clip = self.clip(music, volume=.5)
        self.clip(other, track=3)
        last = dsp.bounds(self.state)
        baseline = np.frombuffer(self.run_audio(0, last), '<f4').reshape(-1, 2)
        recipe = self.state['tracks'][2]['mastering'] = {'version': 1, 'duck': {'points': [
            [0, 0], [10000, 0], [12000, -12], [45000, -12], [48000, 0]]}}
        processed = np.frombuffer(self.run_audio(0, last), '<f4').reshape(-1, 2)
        self.assertEqual(clip['volume'], .5)
        np.testing.assert_array_equal(processed[:10001], baseline[:10001])
        np.testing.assert_array_equal(processed[48000:], baseline[48000:])
        np.testing.assert_allclose(processed[11000], [.1 + .25*10**(-6/20), -.15 + .125*10**(-6/20)],
                                   atol=1e-7)
        np.testing.assert_allclose(processed[12000:45001],
                                   np.broadcast_to([.1 + .25*10**(-12/20), -.15 + .125*10**(-12/20)],
                                                   (33001, 2)), atol=1e-7)
        recipe['duck']['enabled'] = False
        self.assertEqual(self.run_audio(0, last), baseline.tobytes())

    def test_admission_rejects_stale_channel_metadata_nesting_and_graph_fan_in(self):
        surround = self.source('surround', 'anullsrc=r=48000:cl=5.1:d=1.001')
        surround.update(audioChannels=2, audioLayout='stereo')
        self.clip(surround)
        with self.assertRaisesRegex(ValueError, 'mono and stereo'):
            dsp.admit(self.state)
        self.state['tracks'][2]['clips'].clear()

        mono = self.source('mono', 'sine=r=48000:d=1.001')
        self.assertEqual(dsp.source_channels(mono['path']), 1)
        clip = self.clip(mono)
        end = dsp.bounds(self.state)
        samples = np.frombuffer(self.run_audio(0, end), '<f4').reshape(-1, 2)
        np.testing.assert_array_equal(samples[:, 0], samples[:, 1])
        self.assertGreater(np.abs(samples).max(), .07)
        self.state['tracks'][2]['clips'] = [{**clip, 'id': f'clip{i}'} for i in range(dsp.MAX_INPUTS+1)]
        with self.assertRaisesRegex(ValueError, 'simultaneous audible clips'):
            dsp.admit(self.state)

        child_track = deepcopy(self.state['tracks'][2])
        self.state['tracks'][2]['clips'] = [clip]
        self.state['tracks'][0]['clips'] = [{'kind': 'sequence', 'start': 0, 'end': 1,
                                            'position': 0, 'children': [child_track]}]
        with self.assertRaisesRegex(ValueError, 'flat timeline'):
            dsp.admit(self.state)

    def test_measurement_distinguishes_silence_from_invalid_output(self):
        silence = self.source('silence', 'anullsrc=r=48000:cl=stereo:d=0.020')
        reading = dsp.verify_peak(silence['path'], -1)
        self.assertIsNone(reading['samplePeakDbfs'])
        self.assertIsNone(reading['truePeakDbtp'])
        self.assertEqual(reading['lufs'], -70)
        with self.assertRaisesRegex(RuntimeError, 'cancelled'):
            dsp.verify_peak(silence['path'], -1, cancelled=lambda: True)
        with self.assertRaisesRegex(ValueError, 'complete results'):
            dsp.parse_measurement('no meter summary')
        tail = self.source('tail', r'aevalsrc=if(eq(n\,959)\,1\,0):s=48000:d=0.020')
        with self.assertRaisesRegex(ValueError, '0.0 dBTP'):
            dsp.verify_peak(tail['path'], -1)

    def test_dense_duck_segments_keep_exact_frozen_gain_at_seeks_and_on_both_channels(self):
        source = self.source('texture', 'aevalsrc=.5|-.25:s=48000:d=2.002')
        self.clip(source)
        end = dsp.bounds(self.state)
        points = [[i*1200, (0, -6.25, -6.25, -9.5)[i%4]] for i in range(80)]
        points.append([end, 0])
        self.state['tracks'][2]['mastering'] = {'version': 1, 'duck': {'points': points}}
        actual = np.frombuffer(self.run_audio(0, end), '<f4').reshape(-1, 2)
        samples, db = zip(*points)
        gains = np.power(10., np.interp(np.arange(end), samples, db)/20)
        expected = (gains[:, None] * np.array([.5, -.25])).astype('<f4')
        np.testing.assert_array_equal(actual, expected)
        first, last = 51321, 87915
        self.assertEqual(self.run_audio(first, last), actual[first:last].tobytes())

    def test_shared_gain_falls_back_when_the_runtime_changes_the_sample_budget(self):
        with patch.object(dsp,'_shared_duck_support',{}), \
             patch.object(dsp.shutil,'which',return_value='ffmpeg'), \
             patch.object(dsp,'_capture',return_value=(0,b'short',b'')) as probe:
            self.assertFalse(dsp._shared_duck_available(lambda: False))
            self.assertFalse(dsp._shared_duck_available(lambda: False))
            probe.assert_called_once()

    def test_isolated_measurement_preserves_a_trailing_gap(self):
        mono = self.source('foreground', 'sine=r=48000:d=0.2')
        self.clip(mono)
        endpoint = dsp.bounds(self.state)
        extended = endpoint + 5200
        command = dsp.command(self.state, 0, extended, None, floating=True, pipe=True,
                              timeline_end=extended)
        samples = subprocess.check_output(command, stderr=subprocess.PIPE)
        self.assertEqual(len(samples), extended*8)
        self.assertEqual(samples[:endpoint*8], self.run_audio(0, endpoint))
        self.assertEqual(samples[endpoint*8:], bytes(5200*8))
        with self.assertRaisesRegex(ValueError, 'cannot truncate'):
            dsp.command(self.state, 0, endpoint-1, None, pipe=True, timeline_end=endpoint-1)

    def test_cancellation_terminates_an_in_flight_source_probe(self):
        source = self.work/'slow-source.wav'
        source.touch()
        cancelled = Event()
        worker = MagicMock()
        worker.__enter__.return_value = worker
        worker.poll.return_value = None

        def wait(**options):
            cancelled.set()
            raise subprocess.TimeoutExpired('ffprobe', options['timeout'])

        worker.communicate.side_effect = wait
        with patch.object(dsp.worker_process, 'popen', return_value=worker):
            with self.assertRaisesRegex(RuntimeError, 'source inspection cancelled'):
                dsp.source_channels(source, cancelled=cancelled.is_set)
        worker.kill.assert_called_once()
