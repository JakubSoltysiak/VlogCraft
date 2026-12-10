import tempfile
import threading
import wave
import unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image

import preview_cache
import server
import timing


class ResponsivePreviewTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache=preview_cache.PreviewCache(Path(folder.name)/'p')
        self.addCleanup(self.cache.close)
        self.state=server.default_state()
        self.state['output'].update(width=1920,height=1080,fps='30000/1001')
        clip=server.default_title()
        clip['end']=18
        self.state['tracks'][0]['clips']=[clip]

    def test_picture_is_exact_selected_size_and_has_no_pcm_dependency(self):
        with patch('mastering_dsp.check_admission',side_effect=AssertionError('picture must not wait on PCM')):
            job=self.cache.prepare(self.state,27,1280,mode='picture',foreground=True,owner=('a',1))
            for _ in range(150):
                actual=self.cache.status(job['id'],wait=True)
                if actual['status'] not in ('queued','rendering'):break
            self.assertEqual(actual['status'],'ready',actual)
            self.assertEqual((actual['firstFrame'],actual['lastFrame']),(27,28))
            self.assertNotIn('audioUrl',actual)
            with Image.open(self.cache.path(job['id'])) as picture:self.assertEqual(picture.size,(1280,720))
            self.assertTrue(self.cache.prepare(self.state,27,1280,mode='picture')['cacheHit'])

    def test_contiguous_ranges_and_independent_owners(self):
        entered=threading.Event()
        release=threading.Event()
        with patch.object(self.cache,'_render',side_effect=lambda *a:(entered.set(),release.wait(8))):
            try:
                first=self.cache.prepare(self.state,11,640,mode='start',foreground=True,owner=('a',1))
                self.assertTrue(entered.wait(2))
                same=self.cache.prepare(self.state,11,640,mode='start',foreground=True,owner=('b',1))
                self.assertEqual(same['id'],first['id'])
                self.cache.cancel(first['id'],('a',1))
                self.assertEqual(self.cache.status(first['id'])['status'],'rendering')
                other=self.cache.prepare(self.state,99,640,mode='picture',foreground=True,owner=('a',2))
                self.assertEqual(self.cache.status(first['id'])['status'],'rendering')
                self.cache.cancel(other['id'],('a',2))
                next_=self.cache.prepare(self.state,first['lastFrame'],640,mode='continue',owner=('b',2))
                self.assertEqual((first['firstFrame'],first['lastFrame'],next_['firstFrame'],next_['lastFrame']),(11,41,41,161))
                r=timing.rate(first['fps'])
                self.assertEqual(timing.sample_at(first['lastFrame'],r),timing.sample_at(next_['firstFrame'],r))
                self.cache.cancel(first['id'],('b',1))
                self.assertEqual(self.cache.status(first['id'])['status'],'cancelled')
            finally:release.set()

    def test_progressive_mastered_ranges_join_original_continuous_pcm_and_warm_seek(self):
        from test_mastering_delivery import fixture,execute
        from original_timeline_audio import render_pcm
        import render_engine
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);state=fixture(root);rate=timing.rate(state['output']['fps'])
            end=timing.frame_at(render_engine.sequence_duration(state),rate)
            ref=root/'reference.wav'
            render_pcm(state,7,end,ref,root,execute,lambda:False)
            with wave.open(str(ref)) as w:expected=w.readframes(w.getnframes())
            actual=bytearray();frame=7;windows=[]
            while frame<end:
                status=self.cache.prepare(state,frame,640,mode='start' if not windows else 'continue')
                for _ in range(600):
                    status=self.cache.status(status['id'],wait=True)
                    if status['status'] not in ('queued','rendering'):break
                self.assertEqual(status['status'],'ready',status)
                self.assertEqual(status['firstSample'],timing.sample_at(frame,rate))
                with wave.open(str(self.cache.path(status['id'],pcm=True))) as w:
                    self.assertEqual(w.getnframes(),status['lastSample']-status['firstSample'])
                    actual.extend(w.readframes(w.getnframes()))
                windows.append(status['id']);frame=status['lastFrame']
            self.assertGreaterEqual(len(windows),3)
            self.assertEqual(bytes(actual),expected)
            warm=self.cache.prepare(state,8,640,mode='start')
            self.assertTrue(warm['cacheHit']);self.assertEqual(warm['id'],windows[0])
