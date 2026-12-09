"""Keep edits saveable when simultaneous mastering inputs reach the resource bound."""
from copy import deepcopy
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import patch

import hdr10plus_master
import mastering_dsp
import native_playback
import preview_cache
import preview_dependencies
import project_store
import render_engine
import server
import timing


RATE = timing.rate('30000/1001')
LIMITER = {'version': 1, 'limiter': {'ceilingDbtp': -3}}


class MasteringAdmission(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.project = root/'admission.vlogcraft'
        self.private_path = root/'private original.wav'
        state = server.default_state()
        state['output']['fps'] = str(RATE)
        audio = {'id': 'voice', 'kind': 'audio', 'name': self.private_path.name, 'path': str(self.private_path),
                 'duration': 190, 'hasAudio': True, 'audioChannels': 1, 'audioChannelLayout': 'mono'}
        state['assets'] = [audio]
        beds, edits, extra = state['tracks'][2], state['tracks'][3], server.make_track('audio', 3)
        beds['clips'] = [server.default_clip(audio), server.default_clip(audio)]
        edits['clips'] = [dict(server.default_clip(audio, tick*3), end=3) for tick in range(62)]
        state['tracks'].append(extra)
        self.extra = [dict(server.default_clip(audio, 185), end=4) for _ in range(62)]
        self.profile = state
        self.cache = preview_cache.PreviewCache(root/'preview')
        self.addCleanup(self.cache.close)
        self.controller = native_playback.Controller(None, root, root)
        self.addCleanup(self.controller.close)
        self.enterContext(patch.multiple(server, PROJECT=self.project, STATE=state, WORK=root, RECOVERED=False,
                                         DESKTOP_RECOVERY=None, NATIVE_PLAYBACK=self.controller,
                                         PROGRAM_PREVIEW=self.cache, require_export_slot=lambda: None))
        self.http = self.enterContext(ThreadingHTTPServer(('127.0.0.1', 0), server.Handler))
        self.addCleanup(self.http.shutdown)
        Thread(target=self.http.serve_forever, daemon=True).start()

    def req(self, method, path, body=None):
        connection = HTTPConnection('127.0.0.1', self.http.server_port, timeout=5)
        try:
            connection.request(method, '/api/'+path, None if body is None else json.dumps(body),
                               {'Content-Type': 'application/json'})
            reply = connection.getresponse()
            return reply.status, json.loads(reply.read())
        finally:
            connection.close()

    def save(self, state):
        status, saved = self.req('POST', 'state', state)
        self.assertEqual(status, 200, saved)
        return saved

    def assert_count(self, error, count=65, scope='timeline'):
        self.assertEqual(error['code'], 'mastering_admission')
        self.assertEqual(error['scope'], scope)
        self.assertEqual(error['contributors'], count)
        self.assertEqual(error['limit'], 64)
        self.assertIn(f'{count} simultaneous audible clips', error['error'])
        self.assertIn('overlap', error['error'])
        self.assertNotIn(str(self.private_path.parent), error['error'])

    def test_enable_edit_save_history_reload_and_bypass(self):
        authored = self.save(self.profile)
        change = {'action': 'apply', 'scope': 'master', 'target': 'output', 'effect': 'limiter',
                  'recipe': LIMITER['limiter']}
        with patch.object(mastering_dsp, 'source_channels', return_value=1) as inspect:
            self.assertEqual(self.req('POST', 'audio/mastering/validate', change), (200, {'mastering': LIMITER}))
            inspect.assert_called_once()
        authored['output']['mastering'] = LIMITER
        admitted = self.save(authored)
        self.assertNotIn('masteringAdmission', admitted)

        edit = deepcopy(admitted)
        edit['tracks'][-1]['clips'].extend(self.extra)
        with patch.object(mastering_dsp, 'source_channels', side_effect=AssertionError('unexpected source probe')):
            refused = self.save(edit)
            self.assert_count(refused['masteringAdmission'])
            self.assertEqual(refused['output']['mastering'], LIMITER)
            self.assertNotIn('masteringAdmission', self.save(admitted))  # Undo restores the previous edit.
            self.assert_count(self.save(refused)['masteringAdmission'])  # Redo restores the dense overlap.

            edit = deepcopy(refused)
            edit['tracks'][-1]['muted'] = True
            self.assertNotIn('masteringAdmission', self.save(edit))
            edit['tracks'][-1]['muted'] = False
            self.assert_count(self.save(edit)['masteringAdmission'])
            status, bypass = self.req('POST', 'audio/mastering/validate', {**change, 'action': 'bypass'})
            self.assertEqual(status, 200)
            self.assertEqual(bypass['mastering']['limiter'], {'ceilingDbtp': -3, 'enabled': False})

            edit['output']['mastering'] = bypass['mastering']
            self.assertNotIn('masteringAdmission', self.save(edit))
            for action in ('enable', 'apply'):
                status, error = self.req('POST', 'audio/mastering/validate', {**change, 'action': action})
                self.assertEqual(status, 400)
                self.assert_count(error)
            self.assertEqual(server.STATE['output']['mastering'], bypass['mastering'])
            self.save(refused)
            reopened, recovered = project_store.load(self.project, server.validate_document)
            self.assertFalse(recovered)
            self.assertNotIn('masteringAdmission', reopened)
            with patch.object(server, 'STATE', reopened):
                self.assert_count(self.req('GET', 'state')[1]['masteringAdmission'])

    def test_preview_and_export_refuse_before_picture_work_and_keep_early_prefix(self):
        self.profile['output']['mastering'] = LIMITER
        self.profile['tracks'][-1]['clips'].extend(self.extra)
        state = self.save(self.profile)
        self.controller.snapshot = state
        late = timing.frame_at(187, RATE)
        with patch.object(self.controller, 'start') as native_start, \
                patch.object(preview_dependencies, 'project') as project, \
                patch.object(server, 'choose_save_path') as pick, \
                patch.object(mastering_dsp, 'source_channels', side_effect=AssertionError('unexpected source probe')):
            for method, path, body in [
                ('POST', 'preview', {'frame': late}),
                ('POST', 'native/start', {'microseconds': 187_000_000}),
                ('GET', f'native/audio?generation={self.controller.generation}&frame={late}', None),
                ('POST', 'export', {}),
                ('POST', 'review/video', {}),
            ]:
                with self.subTest(path=path):
                    status, error = self.req(method, path, body)
                    self.assertEqual(status, 400)
                    self.assert_count(error)
            native_start.assert_not_called()
            project.assert_not_called()
            pick.assert_not_called()
            self.assertFalse(self.controller.audio_processes)
        mastering_dsp.check_admission(state, timing.sample_at(240, RATE))
        with patch.object(self.controller, 'start', return_value={'generation': 1}) as start:
            self.assertEqual(self.req('POST', 'native/start', {'microseconds': 0}), (200, {'generation': 1}))
            start.assert_called_once()
        # A requested subrange can exceed the bound before the sequence ends.
        master = deepcopy(state)
        master['tracks'][2]['clips'][0]['end'] = 189.9
        with self.assertRaises(mastering_dsp.AdmissionError) as refused:
            mastering_dsp.check_admission(master, timing.sample_at(timing.frame_at(187, RATE), RATE))
        self.assert_count(refused.exception.response(), scope='range')

    def test_missing_original_is_reported_by_both_audio_routes_without_its_folder(self):
        self.profile['output']['mastering'] = LIMITER
        self.controller.snapshot = self.save(self.profile)
        status, native = self.req('GET', f'native/audio?generation={self.controller.generation}&frame=0')
        self.assertEqual(status, 400)
        self.assertEqual(native['code'], 'mastering_admission')
        self.assertIn('Relink the original', native['error'])
        self.assertNotIn(str(self.private_path.parent), native['error'])
        with patch.object(render_engine, 'segment_command') as picture:
            status, job = self.req('POST', 'preview', {'frame': 0, 'proxies': False})
            self.assertEqual(status, 200)
            for _ in range(100):
                _, job = self.req('GET', 'preview/status?id='+job['id'])
                if job['status'] == 'error':
                    break
                time.sleep(.01)
            self.assertEqual(job['status'], 'error')
            self.assertEqual(job['code'], native['code'])
            self.assertEqual(job['error'], native['error'])
            picture.assert_not_called()

    def test_checkpoint_admits_only_the_prefix_needed_by_the_requested_delivery(self):
        self.profile['output']['mastering'] = LIMITER
        self.profile['tracks'][-1]['clips'].extend(self.extra)
        self.save(self.profile)
        full = {'delivery': 'hdr10plus-master', 'checkpointExport': True}
        total, late = (timing.frame_at(at, RATE) for at in (190, 187))
        with patch.object(hdr10plus_master, 'preflight', return_value=total), \
                patch.object(server.encoders, 'available', return_value={'libx265': 'HEVC'}), \
                patch.object(server, 'choose_save_path', return_value=None) as picker:
            code, refusal = self.req('POST', 'export', full)
            self.assertEqual(code, 400)
            self.assert_count(refusal)
            code, refusal = self.req('POST', 'export', {**full, 'frameRange': [late-30, late]})
            self.assertEqual(code, 400)
            self.assert_count(refusal, scope='range')
            picker.assert_not_called()
            self.assertEqual(self.req('POST', 'export', {**full, 'frameRange': [30, 240]}),
                             (200, {'cancelled': True}))
            picker.assert_called_once()

    def test_save_admits_more_than_64_cumulative_contributors(self):
        self.profile['output']['mastering'] = LIMITER
        self.profile['tracks'][-1]['clips'].append(self.extra[0])
        self.assertNotIn('masteringAdmission', self.save(self.profile))

    def test_composited_audio_scheduler_is_served_to_the_editor(self):
        connection = HTTPConnection('127.0.0.1', self.http.server_port, timeout=5)
        try:
            connection.request('GET', '/')
            page = connection.getresponse().read()
            self.assertLess(page.index(b'src="programme_audio.js"'),page.index(b'src="rendered_preview.js"'))
            # Check the shipped page through the same HTTP allowlist as WebView.
            # A script existing on disk isn't enough to make it available offline.
            from html.parser import HTMLParser
            from urllib.parse import urljoin, urlsplit
            urls = []
            class Scripts(HTMLParser):
                def handle_starttag(self, tag, attrs):
                    src = dict(attrs).get('src')
                    if tag == 'script' and src:
                        urls.append(src)
            Scripts().feed(page.decode('utf8'))
            self.assertIn('programme_audio.js', urls)
            for src in urls:
                with self.subTest(script=src):
                    target = urlsplit(urljoin('http://127.0.0.1/', src))
                    self.assertEqual(target.netloc, '127.0.0.1')
                    connection.request('GET', target.path)
                    response = connection.getresponse()
                    content = response.read()
                    self.assertEqual(response.status, 200)
                    self.assertGreater(len(content), 0)
                    if src == 'programme_audio.js':
                        self.assertIn(b'class ProgrammeAudioTransport', content)
        finally:
            connection.close()
