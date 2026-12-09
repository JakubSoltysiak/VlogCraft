from pathlib import Path
import os
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.request import Request, urlopen

import preview_cache
import server


class PreviewCacheFaultTests(unittest.TestCase):
    PAYLOAD = b'completed preview range for the fault fixture'

    def setUp(self):
        # Give TemporaryDirectory an extended root so it can also clean deep
        # contents on hosts where the process has no long-path opt-in.
        parent = tempfile.gettempdir()
        if os.name == 'nt' and not parent.startswith('\\\\?\\'):
            parent = '\\\\?\\UNC\\' + parent[2:] if parent.startswith('\\\\') else '\\\\?\\' + parent
        scratch = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(scratch.cleanup)
        name = scratch.name
        if os.name == 'nt':
            name = '\\\\' + name[8:] if name.upper().startswith('\\\\?\\UNC\\') else name[4:]
        self.root = Path(name)
        self.state = server.default_state()
        self.state['output'].update(width=320, height=180, fps=24)
        clip = server.default_title()
        clip['end'] = .5
        self.state['tracks'][0]['clips'] = [clip]

    def start_cache(self, folder, **kwargs):
        cache = preview_cache.PreviewCache(folder, **kwargs)
        self.addCleanup(cache.close)
        return cache

    def render(self, state, start, end, destination, work, *args):
        destination.write_bytes(self.PAYLOAD)

    def terminal(self, cache, job):
        limit = time.monotonic() + 5
        while time.monotonic() < limit:
            state = cache.status(job['id'])
            if state['status'] in ('ready', 'error', 'cancelled'):
                return state
            time.sleep(.005)
        self.fail(f"Preview job did not finish: {job['id']}")

    @unittest.skipUnless(os.name == 'nt', 'Windows path syntax')
    def test_long_target_is_published_and_restored_and_linked_derivative_survives(self):
        # A legacy MAX_PATH host can create the directory and original 226-char
        # render output, but the final 64-hex movie and sidecar both reach 268.
        root = self.root / ('c' * (199 - len(str(self.root)) - 1))
        filesystem = Path('\\\\?\\' + str(root))
        if len(str(self.root)) >= 198:
            self.skipTest('The system temporary root is too deep for the exact 268-character fixture')
        self.assertEqual(len(str(root / ('1' * 64 + '.mp4'))), 268)
        cache = self.start_cache(root, max_files=1)
        with mock.patch('render_engine.render_range', side_effect=self.render):
            job = cache.prepare(self.state, 0, 640)
            result = self.terminal(cache, job)
        self.assertEqual(result['status'], 'ready', result)
        path = cache.path(job['id'])
        self.assertEqual(path.read_bytes(), self.PAYLOAD)
        cache.close()
        cache = self.start_cache(root, max_files=1)
        with mock.patch('render_engine.render_range', side_effect=AssertionError('must use committed file')):
            restored = cache.prepare(self.state, 0, 640)
            self.assertTrue(restored['cacheHit'], restored)
            self.assertEqual(restored['status'], 'ready')
        self.assertEqual(cache.metrics()['diskHits'], 1)
        with mock.patch.object(server, 'PROGRAM_PREVIEW', cache):
            with server.ThreadingHTTPServer(('127.0.0.1', 0), server.Handler) as http:
                thread = threading.Thread(target=http.serve_forever, kwargs={'poll_interval': .01})
                thread.start()
                try:
                    request = Request(f"http://127.0.0.1:{http.server_port}{restored['url']}",
                                      headers={'Range': 'bytes=2-8'})
                    with urlopen(request, timeout=2) as response:
                        self.assertEqual(response.status, 206)
                        self.assertEqual(response.read(), self.PAYLOAD[2:9])
                finally:
                    http.shutdown()
                    thread.join()

        # Saved project paths do not carry the extended-path prefix.
        linked_path = root / path.name
        self.state['assets'].append({'id': 'a' * 32, 'path': str(linked_path), 'kind': 'video'})
        self.state['tracks'][0]['clips'][0]['text'] = 'another preview'
        with mock.patch('render_engine.render_range', side_effect=self.render):
            other = cache.prepare(self.state, 0, 640)
            self.assertEqual(self.terminal(cache, other)['status'], 'ready')
        self.assertEqual((filesystem / linked_path.name).read_bytes(), self.PAYLOAD)
        self.assertEqual(len(list(filesystem.glob('*.mp4'))), 2)

    @unittest.skipUnless(os.name == 'nt', 'Windows path syntax')
    def test_deep_cache_root_uses_short_child_process_staging(self):
        root = self.root / ('c' * 170) / ('d' * 100)
        self.assertGreater(len(str(root)), 260)
        cache = self.start_cache(root)

        def verify_render_dir(state, start, end, destination, work, *args):
            self.assertLess(len(str(work)), 260)
            self.assertFalse(work.is_relative_to(root))
            self.render(state, start, end, destination, work, *args)

        with mock.patch('render_engine.render_range', side_effect=verify_render_dir):
            job = cache.prepare(self.state, 0, 640)
            result = self.terminal(cache, job)
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual(cache.path(job['id']).read_bytes(), self.PAYLOAD)

    @unittest.skipUnless(os.name == 'nt', 'Windows path syntax')
    def test_namespace_conversion_keeps_local_and_unc_paths_absolute(self):
        for ordinary, extended in (
            (r'C:\Projects\Cache', r'\\?\C:\Projects\Cache'),
            (r'\\example\share\Projects\Cache', r'\\?\UNC\example\share\Projects\Cache'),
        ):
            with self.subTest(path=ordinary):
                self.assertEqual(str(preview_cache._cache_path(ordinary)), extended)
                self.assertEqual(str(preview_cache._cache_path(extended)), extended)

    def test_cache_folder_write_failure_is_retryable(self):
        root = self.root / 'cache'
        root.write_bytes(b'blocks cache directory creation')
        cache = self.start_cache(root)
        with self.assertRaisesRegex(ValueError, 'Cannot write preview cache'):
            cache.prepare(self.state, 0, 640)
        self.assertEqual(root.read_bytes(), b'blocks cache directory creation')
        root.unlink()
        with mock.patch('render_engine.render_range', side_effect=self.render):
            retry = cache.prepare(self.state, 0, 640)
            self.assertEqual(self.terminal(cache, retry)['status'], 'ready')

    def test_denied_metadata_publication_cleans_output_and_allows_retry(self):
        root = self.root / 'cache'
        cache = self.start_cache(root)
        with mock.patch('render_engine.render_range', side_effect=self.render):
            with mock.patch('project_store.atomic_write', side_effect=PermissionError('injected metadata write denial')):
                first = cache.prepare(self.state, 0, 640)
                failed = self.terminal(cache, first)
                self.assertEqual(failed['status'], 'error')
                self.assertIn('injected metadata write denial', failed['error'])
                with self.assertRaisesRegex(ValueError, 'is not ready'):
                    cache.path(first['id'])
            self.assertEqual(list(root.iterdir()), [])
            retry = cache.prepare(self.state, 0, 640)
            self.assertFalse(retry['cacheHit'])
            self.assertEqual(retry['id'], first['id'])
            self.assertEqual(self.terminal(cache, retry)['status'], 'ready')
        self.assertEqual(cache.path(retry['id']).read_bytes(), self.PAYLOAD)

    def test_denied_movie_publication_cleans_manifest_and_allows_retry(self):
        root = self.root / 'cache'
        cache = self.start_cache(root)
        replace = os.replace

        def denied_movie(source, destination):
            if Path(destination).suffix == '.mp4':
                raise PermissionError('injected movie rename denial')
            replace(source, destination)

        with mock.patch('render_engine.render_range', side_effect=self.render):
            with mock.patch('os.replace', side_effect=denied_movie):
                first = cache.prepare(self.state, 0, 640)
                failed = self.terminal(cache, first)
                self.assertEqual(failed['status'], 'error')
                self.assertIn('injected movie rename denial', failed['error'])
            self.assertEqual(list(root.iterdir()), [])
            retry = cache.prepare(self.state, 0, 640)
            self.assertFalse(retry['cacheHit'])
            self.assertEqual(retry['id'], first['id'])
            self.assertEqual(self.terminal(cache, retry)['status'], 'ready')
        self.assertEqual(cache.path(retry['id']).read_bytes(), self.PAYLOAD)

    def test_interrupted_range_cleans_temporary_files_and_allows_retry(self):
        root = self.root / 'cache'
        cache = self.start_cache(root)

        def interrupted(*args):
            self.render(*args)
            raise OSError('injected interruption after work file write')

        with mock.patch('render_engine.render_range', side_effect=interrupted):
            first = cache.prepare(self.state, 0, 640)
            failed = self.terminal(cache, first)
            self.assertEqual(failed['status'], 'error')
            self.assertIn('injected interruption after work file write', failed['error'])
        self.assertEqual(list(root.iterdir()), [])
        cache.close()
        cache = self.start_cache(root)
        with mock.patch('render_engine.render_range', side_effect=self.render):
            retry = cache.prepare(self.state, 0, 640)
            self.assertFalse(retry['cacheHit'])
            self.assertEqual(retry['id'], first['id'])
            self.assertEqual(self.terminal(cache, retry)['status'], 'ready')
        self.assertEqual(cache.path(retry['id']).read_bytes(), self.PAYLOAD)

    def test_interrupted_publication_sidecar_is_removed_before_rebuild(self):
        root = self.root / 'cache'
        root.mkdir()
        key, _ = preview_cache.preview_dependencies.project(self.state, 0, 12, 640)
        orphan = root / (key + '.json')
        orphan.write_bytes(b'left after metadata publish and before movie rename')
        cache = self.start_cache(root)

        def render_after_cleanup(*args):
            self.assertFalse(orphan.exists())
            self.render(*args)

        with mock.patch('render_engine.render_range', side_effect=render_after_cleanup):
            retry = cache.prepare(self.state, 0, 640)
            self.assertEqual(retry['id'], key)
            self.assertFalse(retry['cacheHit'])
            result = self.terminal(cache, retry)
        self.assertEqual(result['status'], 'ready', result)
        self.assertEqual(cache.path(key).read_bytes(), self.PAYLOAD)

    def test_mastered_cache_pair_detects_corruption_and_cleans_failed_publication(self):
        root = self.root / 'mastered'
        self.state['output']['mastering'] = {'version': 1, 'limiter': {'ceilingDbtp': -1}}
        cache = self.start_cache(root)
        replace = os.replace

        def render(state, start, end, destination, work, *args, programme_pcm=None, **options):
            self.render(state, start, end, destination, work, *args)
            programme_pcm.write_bytes(b'PCM audio')

        def denied_movie(source, destination):
            if Path(destination).suffix == '.mp4':
                raise PermissionError('injected movie rename denial')
            replace(source, destination)

        with mock.patch('render_engine.render_range', side_effect=render):
            with mock.patch('os.replace', side_effect=denied_movie):
                failed = self.terminal(cache, cache.prepare(self.state, 0, 640))
                self.assertEqual(failed['status'], 'error')
                self.assertEqual(list(root.iterdir()), [])
            ready = self.terminal(cache, cache.prepare(self.state, 0, 640))
            self.assertEqual(ready['status'], 'ready', ready)
            self.assertEqual((ready['firstSample'], ready['lastSample']), (0, 24000))
            pcm = cache.path(ready['id'], pcm=True)
            cache.close()
            pcm.write_bytes(b'PCM error')
            cache = self.start_cache(root)
            replacement = cache.prepare(self.state, 0, 640)
            self.assertFalse(replacement['cacheHit'])
            self.assertEqual(self.terminal(cache, replacement)['status'], 'ready')
            self.assertEqual(cache.path(replacement['id'], pcm=True).read_bytes(), b'PCM audio')
            cache.close()
            cache = self.start_cache(root)
            self.assertTrue(cache.prepare(self.state, 0, 640)['cacheHit'])
