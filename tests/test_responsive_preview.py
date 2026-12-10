import tempfile
import threading
import wave
import hashlib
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

    def test_picture_lru_eviction_regenerates_identical_png_without_mutating_sources(self):
        self.cache.max_files=1
        def finish(frame):
            job=self.cache.prepare(self.state,frame,640,mode='picture')
            for _ in range(150):
                result=self.cache.status(job['id'],wait=True)
                if result['status'] not in ('queued','rendering'):break
            self.assertEqual(result['status'],'ready',result)
            path=self.cache.path(job['id'])
            return path,hashlib.sha256(path.read_bytes()).digest(),job['cacheHit']
        path,expected,hit=finish(8)
        self.assertFalse(hit)
        other,_,_=finish(9)
        self.assertNotEqual(path,other);self.assertFalse(path.exists())
        regenerated,digest,hit=finish(8)
        self.assertEqual((regenerated,digest,hit),(path,expected,False))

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
            self.assertGreater(self.cache.programme_preview.hits,0)
            self.assertLess(self.cache.programme_preview.renders,len(windows))
            warm=self.cache.prepare(state,8,640,mode='start')
            self.assertTrue(warm['cacheHit']);self.assertEqual(warm['id'],windows[0])

    def test_only_matching_audio_dependencies_can_reuse_read_ahead(self):
        import preview_dependencies as dep
        from test_mastering_delivery import fixture
        with tempfile.TemporaryDirectory() as d:
            p=Path(d);s=fixture(p)
            def identity(width=640):return dep.project(s,1,7,width)[1]['_programmeKey']
            key=identity()
            self.assertEqual(key,identity(960))
            c=next(c for t in s['tracks'] for c in t['clips'] if c['kind']=='audio')
            c['volume']+=.02
            gain=identity();self.assertNotEqual(key,gain)
            s['output']['mastering']['limiter']['ceilingDbtp']=-6
            limit=identity();self.assertNotEqual(gain,limit)
            with (p/'original.wav').open('ab') as f:f.write(b'test')
            self.assertNotEqual(limit,identity())
