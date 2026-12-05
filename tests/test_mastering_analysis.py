from copy import deepcopy
from pathlib import Path
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import wave

import numpy as np

import mastering_analysis as analysis
import mastering_settings as settings
import server


CONTEXT = ('fixture-project', 0)
LOUDNESS_TOLERANCE = .5
PEAK_TOLERANCE = .05
LOUDNESS = {'targetLufs': -20, 'peakLimitDbtp': -2, 'maxGainDb': 12}
DUCK = {'depthDb': 9, 'thresholdDb': -34, 'attackMs': 60, 'holdMs': 80, 'releaseMs': 200}


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = server.default_state()
        self.state['output']['fps'] = 30
        self.music, self.voice = self.state['tracks'][2:]
        self.jobs = analysis.Jobs()
        self.addCleanup(self.jobs.close)

    def add_clip(self, name, track, *, duration=1, amplitude=.05, at=0, rate=48000, channels=1,
                 active_at=(), impulses=False):
        path = self.root / (name + '.wav')
        indices = np.arange(round(duration * rate))
        signal = amplitude * np.sin(indices * 2 * np.pi * 1000 / rate)
        if active_at:
            signal[(indices < round(active_at[0] * rate)) | (indices >= round(active_at[1] * rate))] = 0
        if impulses:
            signal[::rate//5] = .94
        if channels == 2:
            signal = np.column_stack((signal, np.zeros_like(signal)))
        with wave.open(str(path), 'wb') as out:
            out.setparams((channels, 2, rate, 0, 'NONE', 'not compressed'))
            out.writeframes((signal*32768).astype('<i2').tobytes())
        asset = {'id': name, 'kind': 'audio', 'path': str(path), 'name': path.name,
                 'size': path.stat().st_size, 'hasAudio': True, 'audioChannels': channels,
                 'audioChannelLayout': {1: 'mono', 2: 'stereo'}[channels], 'duration': duration,
                 'timeBase': '1/'+str(rate), 'audioSampleRate': str(rate)}
        self.state['assets'].append(asset)
        clip = server.default_clip(asset, at)
        track['clips'].append(clip)
        return clip

    def wait(self, ident):
        job = self.jobs.find(ident, CONTEXT)
        if job.thread:
            job.thread.join(timeout=20)
            self.assertFalse(job.thread.is_alive(), 'analysis did not finish')
        return job.snapshot()

    def measure(self, scope, target, *, mode='normalization', options=LOUDNESS):
        request = {'mode': mode, 'scope': scope, 'target': target, 'options': options}
        started = self.jobs.start(self.state, request, CONTEXT)
        status = self.wait(started['id'])
        self.assertEqual(status['status'], 'complete', status['message'])
        return started['id'], status['result']

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg needed')
    def test_static_normalization_reaches_target_preserves_edits_and_reuses_clips(self):
        clip = self.add_clip('source', self.music, at=.2, rate=44100)
        clip.update(volume=.6, fadeIn=.15, fadeOut=.12, pan=-.25, bass=2, compress=2)
        clip['keys'] = {'volume': [{'time': 0, 'value': .3, 'mode': 'linear'},
                                   {'time': 1, 'value': .6, 'mode': 'linear'}]}
        before = deepcopy(self.state)
        ident, measured = self.measure('clip', clip['id'])
        self.assertEqual(self.state, before)
        recipe = measured['recipe']
        self.assertAlmostEqual(recipe['lufs'], -29, delta=.2)
        self.assertAlmostEqual(recipe['achievedLufs'], LOUDNESS['targetLufs'], delta=LOUDNESS_TOLERANCE)
        data = {'scope': 'clip', 'target': clip['id'], 'effect': 'normalization', 'action': 'apply', 'id': ident}
        with patch.object(server, 'MASTERING_ANALYSIS', self.jobs):
            checked = server.check_mastering_edit(self.state, data, CONTEXT)
        clip['mastering'] = checked['mastering']
        validated = server.validate_state(self.state, before)
        checked_clip = validated['tracks'][2]['clips'][0]
        self.assertEqual(checked_clip['keys'], before['tracks'][2]['clips'][0]['keys'])
        self.assertEqual([checked_clip[k] for k in ('volume', 'fadeIn', 'fadeOut', 'pan', 'bass', 'compress')],
                         [clip[k] for k in ('volume', 'fadeIn', 'fadeOut', 'pan', 'bass', 'compress')])
        self.assertIsNone(analysis.freshness(self.state, 'clip', clip['id'], 'normalization', recipe))

        copied = {**deepcopy(clip), 'id': 'copied', 'position': 1.4}
        self.music['clips'].append(copied)
        started = self.jobs.start(self.state, {'scope': 'clip', 'target': copied['id'], 'mode': 'normalization',
                                               'options': LOUDNESS}, CONTEXT)
        self.assertEqual(started['message'], 'Cached analysis')
        self.assertEqual(started['result']['rangeFirst'], 67200)
        self.assertIsNone(analysis.freshness(self.state, 'clip', copied['id'], 'normalization', recipe))
        copied['start'] = .2
        self.assertIn('changed', analysis.freshness(self.state, 'clip', copied['id'], 'normalization', recipe))
        self.assertIsNone(self.jobs.find(ident, CONTEXT).analysis)
        with self.assertRaisesRegex(ValueError, 'expired'):
            self.jobs.find(ident, ('another-project', 0))
        clip['speed'] = 2
        with self.assertRaisesRegex(ValueError, 'changed after analysis'):
            self.jobs.receipt(self.state, data, CONTEXT)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg needed')
    def test_same_size_rewrite_with_restored_mtime_invalidates_applied_measurement(self):
        clip=self.add_clip('changed',self.music,amplitude=.25)
        self.assertTrue(server.probe(Path(self.state['assets'][0]['path']))['hasAudio'])
        _,result=self.measure('clip',clip['id'])
        path=Path(self.state['assets'][0]['path'])
        before=path.stat()
        with path.open('r+b') as out:
            out.seek(-256,os.SEEK_END)
            out.write(bytes(256))
        os.utime(path,ns=(before.st_atime_ns,before.st_mtime_ns))
        self.assertIn('changed',analysis.freshness(self.state,'clip',clip['id'],
                                                    'normalization',result['recipe']))

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg needed')
    def test_track_sums_overlap_and_loudness_reports_constraints(self):
        clip = self.add_clip('one', self.music, at=.6, channels=2)
        _, single = self.measure('track', self.music['id'])
        self.music['clips'].append({**clip, 'id': 'two'})
        _, overlap = self.measure('track', self.music['id'])
        self.assertAlmostEqual(overlap['lufs']-single['lufs'], 6.02, delta=.2)
        self.assertAlmostEqual(overlap['truePeakDbtp']-single['truePeakDbtp'], 6.02, delta=.2)
        self.assertEqual([overlap['rangeFirst'], overlap['rangeLast']], [28800, 76800])

        quiet = self.add_clip('quiet', self.voice, amplitude=.012)
        _, capped = self.measure('clip', quiet['id'], options={**LOUDNESS, 'maxGainDb': 6})
        self.assertEqual(capped['recipe']['constraint'], 'gain')
        self.assertEqual(capped['recipe']['gainDb'], 6)
        self.assertLess(capped['recipe']['achievedLufs'], LOUDNESS['targetLufs']-LOUDNESS_TOLERANCE)
        transient = self.add_clip('transient', self.voice, amplitude=.04, impulses=True, channels=2)
        _, peak = self.measure('clip', transient['id'])
        self.assertEqual(peak['recipe']['constraint'], 'peak')
        self.assertLessEqual(peak['recipe']['achievedTruePeakDbtp'], LOUDNESS['peakLimitDbtp']+PEAK_TOLERANCE)
        self.assertLess(peak['recipe']['gainDb'], 0)
        silence = self.add_clip('silent', self.voice, amplitude=0)
        _, silent = self.measure('clip', silence['id'])
        self.assertIsNone(silent['lufs'])
        self.assertNotIn('recipe', silent)
        short = self.add_clip('short', self.voice, duration=.2)
        _, rejected = self.measure('clip', short['id'])
        self.assertIn('400 ms', rejected['reason'])
        self.assertIsNotNone(rejected['truePeakDbtp'])

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg needed')
    def test_duck_clock_ignore_monitoring_and_detect_changed_source(self):
        music = self.add_clip('music', self.music, duration=2, at=.1)
        music.update(volume=.7, fadeIn=.1, fadeOut=.1)
        music['keys'] = {'volume': [{'time': 0, 'value': .6, 'mode': 'linear'}]}
        voice = self.add_clip('voice', self.voice, amplitude=.25, at=.2, active_at=(.2, .5))
        key = self.music['id']
        opts = {**DUCK, 'sourceId': self.voice['id']}
        ident, result = self.measure('track', key, mode='duck', options=opts)
        expected = [[19200, 0], [22080, -9], [37440, -9], [47040, 0]]
        self.assertEqual(result['recipe']['points'], expected)
        self.assertEqual(result['rangeLast'], 100800)  # Target extends past foreground.
        self.voice['muted'] = self.music['solo'] = True
        data = {'action': 'apply', 'scope': 'track', 'target': key, 'effect': 'duck', 'id': ident}
        before = deepcopy(music)
        with patch.object(server, 'MASTERING_ANALYSIS', self.jobs):
            checked = server.check_mastering_edit(self.state, data, CONTEXT)
        self.music['mastering'] = checked['mastering']
        self.assertEqual(music, before)
        self.assertIsNone(analysis.freshness(self.state, 'track', key, 'duck', result['recipe']))
        voice['position'] += 1
        self.assertIn('fixed', analysis.freshness(self.state, 'track', key, 'duck', result['recipe']))
        # File changes are observable even when the path and stored metadata are unchanged.
        voice['position'] -= 1
        path = Path(self.state['assets'][1]['path'])
        info = path.stat()
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns+2_000_000_000))
        self.assertIn('fixed', analysis.freshness(self.state, 'track', key, 'duck', result['recipe']))
        base = deepcopy(self.state)
        self.state['tracks'].remove(self.voice)
        validated = server.validate_state(self.state, base)
        self.assertEqual(validated['tracks'][2]['mastering'], self.music['mastering'])
        self.assertIn('removed', analysis.freshness(self.state, 'track', key, 'duck', result['recipe']))

    def test_schema_rejects_locks_layout_nesting_and_double_normalization(self):
        clip = self.add_clip('locked', self.music)
        clip['locked'] = True
        compressor = {'thresholdDb': -18, 'ratio': 2.5, 'attackMs': 15, 'releaseMs': 120,
                      'kneeDb': 6, 'makeupDb': 0}
        with self.assertRaisesRegex(ValueError, 'Unlock'):
            server.check_mastering_edit(self.state, {'action': 'apply', 'scope': 'clip', 'target': clip['id'],
                                                      'recipe': compressor, 'effect': 'compressor'}, CONTEXT)
        clip['locked'] = False
        state = deepcopy(self.state)
        clip['mastering'] = {'version': 1, 'compressor': compressor}
        self.assertTrue(settings.active(self.state))
        clip['mastering']['compressor']['enabled'] = False
        self.assertFalse(settings.active(self.state))
        clip['mastering']['compressor'].pop('enabled')
        self.state['assets'][0].update(audioChannels=6, audioChannelLayout='5.1')
        with self.assertRaisesRegex(ValueError, 'mono or stereo'):
            server.validate_state(self.state, self.state)
        self.state['assets'] = state['assets']
        timeline = deepcopy(self.state)
        timeline['tracks'][0]['clips'].append({'kind': 'sequence', 'children': [self.voice], 'end': 1})
        with self.assertRaisesRegex(ValueError, 'nested'):
            settings.validate_project(timeline, state)
        receipt = {**LOUDNESS, 'gainDb': 4, 'lufs': -24, 'achievedLufs': -20, 'truePeakDbtp': -23,
                   'achievedTruePeakDbtp': -19, 'rangeFirst': 0, 'rangeLast': 48000, 'inputKey': '1'*64}
        settings.set_recipe(clip, 'normalization', receipt)
        settings.set_recipe(self.music, 'normalization', receipt)
        with self.assertRaisesRegex(ValueError, 'Bypass clip normalization'):
            server.validate_state(self.state, self.state)

    def test_cancel_and_shutdown_drain_the_owned_process(self):
        clip = self.add_clip('cancel', self.music)
        prepared = threading.Event()
        children = []

        def wait_on_worker(job):
            command = [sys.executable, '-c', 'import time; time.sleep(60)']
            with job.owned_process(command) as (proc, _):
                children.append(proc)
                prepared.set()
                proc.stdout.read()

        data = {'mode': 'normalization', 'scope': 'clip', 'target': clip['id'], 'options': LOUDNESS}
        with patch.object(analysis, 'analyze', side_effect=wait_on_worker):
            job_id = self.jobs.start(self.state, data, CONTEXT)['id']
            self.assertTrue(prepared.wait(5))
            self.jobs.find(job_id, CONTEXT).cancel()
            self.assertEqual(self.wait(job_id)['status'], 'cancelled')
            self.assertIsNotNone(children[0].poll())
            prepared.clear()
            second = self.jobs.start(self.state, data, CONTEXT)['id']
            self.assertTrue(prepared.wait(5))
            self.jobs.close()
            self.assertEqual(self.wait(second)['status'], 'cancelled')
            self.assertIsNotNone(children[1].poll())
            with self.assertRaisesRegex(ValueError, 'closing'):
                self.jobs.start(self.state, data, CONTEXT)
