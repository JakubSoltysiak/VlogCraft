"""Prevent project and per-delivery policies from dropping a visible creative grade."""
from contextlib import closing
from copy import deepcopy
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

import checkpoint_export
import hdr10plus_export
import managed_grade_routes
import mixed_export
import native_plan
import native_project_plan
import preview_dependencies
import render_engine
import sequences
import server
import timing
from test_hdr_color import CONTRACT


class ManagedCurveRoutes(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.state = server.default_state()
        asset = dict(id='patches', kind='video', name='Patch chart', path=str(self.folder/'generated.mkv'),
                     width=128, height=72, sampleAspectRatio='1:1', duration=1, hasAudio=False, rotation=0,
                     codec='hevc', pixelFormat='yuv420p10le', colorPrimaries='bt2020',
                     colorTransfer='smpte2084', colorRange='tv', colorSpace='bt2020nc')
        self.state['assets'] = [asset]
        self.clip = server.default_clip(asset)
        self.grade = {'version': 1, 'enabled': True, 'luminanceCurveNits': [32, 180, 320]}
        self.clip['managedGrade'] = deepcopy(self.grade)
        self.state['tracks'][1]['clips'] = [self.clip]
        self.state['output'].update(width=128, height=72, fps=24, encoder='libx265', color=deepcopy(CONTRACT))

    def test_api_refusals_precede_destination_and_worker(self):
        destination = self.folder/'existing.mp4'
        destination.write_bytes(b'owner file')
        self.enterContext(patch.multiple(server, STATE=self.state, WORK=self.folder, require_export_slot=lambda: None))
        worker = self.enterContext(patch('server.export_jobs.start'))
        encoder = self.enterContext(patch('server.encoders.available'))
        http = self.enterContext(ThreadingHTTPServer(('127.0.0.1', 0), server.Handler))
        self.addCleanup(http.shutdown)
        Thread(target=http.serve_forever, daemon=True).start()
        routes = [('review/video', {}), ('export', {'delivery':'hdr10plus-copy'}),
                  ('export', {'delivery':'samsung-hdr10plus'}), ('export', {'delivery':'youtube-hdr'}),
                  ('export', {'delivery':'hdr10plus-master','checkpointExport':True}),
                  ('export', {'delivery':'hdr10plus-master','settings':{'color':None}}),
                  ('export', {'delivery':'hdr10plus-master','settings':{'encoder':'hevc_amf'}}),
                  ('export', {'settings':{'color':None}})]
        for field in ('comparisonMaster','experimentalFirstExport','experimentalMixedExport','experimentalMixedFirstExport'):
            routes.append(('export',{'delivery':'hdr10plus-master',field:True}))
        original = deepcopy(self.state)
        for endpoint, body in routes:
            with self.subTest(endpoint=endpoint, body=body):
                with closing(HTTPConnection('127.0.0.1',http.server_port,timeout=5)) as conn:
                    conn.request('POST','/api/'+endpoint,json.dumps({'path':str(destination),'overwrite':True,**body}),
                                 {'Content-Type':'application/json'})
                    reply = conn.getresponse()
                    self.assertEqual(reply.status,400)
                    self.assertRegex(json.load(reply)['error'], 'managed|settings')
        self.assertEqual(self.state,original)
        self.assertEqual(destination.read_bytes(),b'owner file')
        worker.assert_not_called()
        encoder.assert_not_called()

    def test_renderer_and_shortcut_boundaries(self):
        self.assertTrue(managed_grade_routes.check_delivery(self.state,{},False))
        self.assertTrue(managed_grade_routes.check_delivery(self.state,{'delivery':'hdr10plus-master'},False))
        self.assertIsNone(mixed_export.camera_clip(self.state,{'patches':self.state['assets'][0]},0,1,timing.rate(24),[]))
        for route in [lambda: native_plan.compile_plan(self.state),lambda: native_project_plan.compile_project(self.state,self.folder),
                      lambda: mixed_export.compile_mixed(self.state,self.folder),lambda: checkpoint_export.preflight(self.state),
                      lambda: hdr10plus_export.timeline_source(self.state)]:
            with self.assertRaisesRegex(ValueError, 'managed luminance curve'):
                route()
        del self.state['output']['color']
        for route in [lambda: managed_grade_routes.check_delivery(self.state,{'settings':{'color':CONTRACT}},False),
                      lambda: render_engine.segment_command(self.state,0,1,'output.mp4',self.folder),
                      lambda: preview_dependencies.project(self.state,0,1,128)]:
            with self.assertRaisesRegex(ValueError,'managed luminance curve'):
                route()
        self.assertEqual(self.clip['managedGrade'],self.grade)

    def test_nested_cache_and_frozen_identity(self):
        def key():
            return preview_dependencies.project(self.state,0,1,128)[0]
        active = key()
        later = {**deepcopy(self.clip), 'id':'after-range', 'position':2}
        self.state['tracks'][1]['clips'].append(later)
        later['managedGrade']['luminanceCurveNits'][0] = 45
        self.assertEqual(active, key(), 'editing another range should reuse this preview')
        self.state['tracks'][1]['clips'].pop()
        self.clip['managedGrade']['luminanceCurveNits'][0] += .000001
        self.assertNotEqual(active,key())
        self.clip['managedGrade']['enabled'] = False
        inactive = key()
        self.clip['managedGrade'] = {**self.grade,'luminanceCurveNits':[18,100,400]}
        self.assertEqual(inactive,key())
        del self.clip['managedGrade']
        self.assertEqual(inactive,key())
        track = self.state['tracks'][1]
        child = {**track,'id':'child','clips':[self.clip]}
        track['clips'] = [{'kind':'sequence','id':'nest','position':0,'start':0,'end':1,'children':[child]}]
        self.clip['managedGrade'] = deepcopy(self.grade)
        flat_clip = sequences.playback(self.state)['tracks'][1]['clips'][0]
        self.assertEqual(flat_clip['managedGrade'],self.grade)
        with self.assertRaisesRegex(native_plan.Unsupported,'managed luminance curve'):
            native_plan.compile_plan(self.state)
        track['hidden'] = True
        self.assertEqual(list(managed_grade_routes.active_clips(self.state['tracks'])),[])
