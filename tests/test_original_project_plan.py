from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from benchmarks.phase3a_mixed_join import encoder_options, publish_join, select_slots
from benchmarks.phase3a_original_project import ROOT, SCENE_IMPLEMENTATION_FILES, mapped_stores, readiness
from benchmarks.phase3a_segment_resume import Span, canonical, content_identity, read_record, write_record
from export_scratch import lease


class OriginalProjectPlanTests(unittest.TestCase):
    def test_receipt_bound_join_source_has_canonical_checkout_bytes(self):
        source = (ROOT / 'benchmarks/phase3a_mixed_join.py').read_bytes()
        self.assertEqual(source, source.replace(b'\r\n', b'\n'),
                         'Windows checkout changed the source identity used by existing join receipts')

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.pins = {'source': {'stat': [1,2,3,4,5], 'sha256': 'a'*64}}
        self.plan = {'fps': '60', 'pictures': 4, 'samples_per_channel': 3200, 'nominal_scratch_budget_bytes': 0,
                     'output': {'fps': 60, 'width': 2, 'height': 2, 'bitrate': 60, 'preset': 'slow', 'crf': 20},
                     'scenes': [self.scene(0,0,2),self.scene(1,2,4)]}
        self.settings = {'x265_parameters': 'hdr10=1:repeat-headers=1',
                         'tool_versions': ['ffmpeg qualification tool','ffprobe qualification tool']}

    def scene(self, scene, first, last):
        return {'scene': scene,'frames':[first,last],'route':'managed-static-still', 'segment_frame_budget':last-first,
                'segments':[Span(first,last,first,Fraction(60)).binding]}

    def materialize_receipt(self, scene, *, codec='code'):
        lane = self.folder/f'scene-{scene["scene"]:02d}'/'serial'
        lane.mkdir(parents=True)
        (lane.parent/'.lease').write_bytes(b'0')
        implementation = {name:sha256((ROOT/name).read_bytes()).hexdigest() for name in SCENE_IMPLEMENTATION_FILES}
        camera = scene['route']=='indexed-camera'
        session = {'raw_input_gate':True,'accumulate_camera':camera,'output':self.plan['output'], 'frame_rate':'60',
                   'segment_frame_budget':scene['segment_frame_budget'],'spans':scene['segments'],'pins':self.pins,
                   'implementation':implementation, 'project':str(getattr(self,'project','')), **self.settings}
        write_record(lane.parent/'session.json',session)
        for number,span in enumerate(scene['segments']):
            first,last = span['frame_range']
            count = last-first
            part = lane/f'video-{number:03d}.mp4'
            part.write_bytes(b'checkpoint fixture')
            binding = {'spec_sha256':sha256(canonical(session)).hexdigest(), 'workers':1, 'raw_input_gate':True,
                       'exact_master':False, **span}
            quality = {'passed':True,'frames':count,'pictures_below_floor':0,'per_frame_squared_error':[0]*count}
            proof = {'state':'passed','picture_count':count,'closed_idr':True,'exact_video_pts':True,
                     'static_hdr_matches':True,'encode_seconds':1,'verify_seconds':1,
                     'codec_configuration_sha256':codec,'packet_sha256':['hex']*count,'decoded_sha256':['hex']*count,
                     'raw_input_quality':quality, 'provider':'indexed-camera' if camera else 'prepared-still'}
            if camera:
                quality['encoder_input_hashes_checked'] = count
                proof.update(verified_source_pictures=count,
                             source_clock={'source_pts': list(range(count)), 'source_dts': list(range(count)),
                                           'source_time_base': '1/90000'})
            write_record(part.with_suffix('.json'),{'binding':binding,'artifact':sha256(part.read_bytes()).hexdigest(),
                                                  'encoder_options':encoder_options(self.plan['output'],self.settings),
                                                  'verification':proof})
        return lane

    def status(self, *, pins=None):
        return readiness(self.folder,self.plan,self.pins if pins is None else pins,lambda:False)

    def test_readiness_requires_every_authored_scene_receipt(self):
        self.materialize_receipt(self.plan['scenes'][0])
        result = self.status()
        self.assertFalse(result['ready_for_separate_assembly_qualification'])
        self.assertEqual(result['scenes'][1]['missing_or_invalid'],[[2,4]])
        lane = self.materialize_receipt(self.plan['scenes'][1])
        self.assertTrue(self.status()['ready_for_separate_assembly_qualification'])
        (lane/'video-000.mp4').write_bytes(b'truncated')
        self.assertEqual(self.status()['scenes'][1]['missing_or_invalid'],[[2,4]])

    def test_stale_source_or_incompatible_encoder_does_not_pass(self):
        self.materialize_receipt(self.plan['scenes'][0])
        self.materialize_receipt(self.plan['scenes'][1],codec='different')
        self.assertFalse(self.status()['compatible_codec_configuration'])
        result = self.status(pins={'source': {'stat': [1,2,3,4,5], 'sha256': 'b'*64}})
        self.assertFalse(result['all_project_checkpoints_verified'])
        self.assertIn('stale',result['scenes'][0]['error'])

    def test_plan_gaps_and_changed_audio_sample_bounds_reject_before_readiness(self):
        self.plan['scenes'][0]['segments'][0]['audio_sample_range'][1] += 1
        with self.assertRaisesRegex(ValueError,'audio sample binding'):
            self.status()
        self.plan['scenes'][0] = self.scene(0,0,1)
        with self.assertRaisesRegex(ValueError,'tile'):
            self.status()

    def test_existing_scene_is_read_in_place_and_an_active_lease_blocks_status(self):
        lane = self.materialize_receipt(self.plan['scenes'][0])
        existing = lane.parent
        outside = self.folder/'retained-cohort'
        existing.rename(outside)
        mapped = mapped_stores(self.plan,self.folder,[('0',str(outside))])
        report = readiness(self.folder,self.plan,self.pins,lambda:False,scene_stores=mapped)
        self.assertTrue(report['scenes'][0]['external_scene_store'])
        self.assertEqual(report['verified_pictures'],2)
        self.assertFalse(existing.exists())
        with lease(outside/'.lease') as owned:
            self.assertTrue(owned)
            report = readiness(self.folder,self.plan,self.pins,lambda:False,scene_stores=mapped)
        self.assertIn('active owner',report['scenes'][0]['error'])

    def mixed_stores(self):
        self.plan['scenes'][0]['route'] = 'indexed-camera'
        self.project = self.folder/'original.json'
        self.project.write_text('{"assets":[]}',encoding='utf8')
        self.pins = {str(self.project):content_identity(self.project,lambda:False)}
        self.plan['project_sha256'] = self.pins[str(self.project)]['sha256']
        return [self.materialize_receipt(scene) for scene in self.plan['scenes']]

    def join(self, **kwargs):
        with patch('benchmarks.phase3a_mixed_join.publication_settings',return_value=self.settings):
            return publish_join(self.project,self.folder,self.plan,self.pins,None,[0,4],{},**kwargs)

    def test_mixed_join_requires_a_bounded_aligned_range(self):
        self.plan['scenes'][0]['route'] = 'indexed-camera'
        selected,spans = select_slots(self.plan,[0,4])
        self.assertEqual([scene['route'] for scene,_ in selected],['indexed-camera','managed-static-still'])
        self.assertEqual([(span.first,span.last) for span in spans],[(0,2),(2,4)])
        with self.assertRaisesRegex(ValueError,'complete original checkpoint slots'):
            select_slots(self.plan,[1,4])
        with self.assertRaisesRegex(ValueError,'camera and still edit'):
            select_slots(self.plan,[2,4])

    def test_mixed_join_atomically_reuses_verified_checkpoints_from_both_scenes(self):
        lanes = self.mixed_stores()
        parts = [lane/'video-000.mp4' for lane in lanes]
        before = {path:content_identity(path,lambda:False) for part in parts
                  for path in (part,part.with_suffix('.json'))}
        calls = []

        def assemble(state, spans, results, lane, work, authoring, cancelled, report, progress, *, original_audio):
            self.assertTrue(original_audio)
            self.assertEqual([result[2] for result in results],[True,True])
            self.assertEqual([result[0].read_bytes() for result in results],[part.read_bytes() for part in parts])
            self.assertEqual([span.binding['delivery_sample_range'] for span in spans],[[0,1600],[1600,3200]])
            self.assertNotEqual(work,parts[0].parent)
            self.assertEqual(state,{'assets':[]})
            candidate = work/'candidate.mp4'
            candidate.write_bytes(b'joined artifact fixture')
            calls.append(candidate)
            return candidate

        with (patch('benchmarks.phase3a_mixed_join.server.validate_document',side_effect=lambda state:state),
              patch('benchmarks.phase3a_mixed_join.sequences.playback',side_effect=lambda state:state),
              patch('benchmarks.phase3a_mixed_join.author_options',return_value={}),
              patch('benchmarks.phase3a_mixed_join.assemble',side_effect=assemble)):
            report = self.join(cancelled=lambda:False)
            self.assertEqual(self.join(cancelled=lambda:False),report)
        self.assertEqual(len(calls),1)
        self.assertEqual(report['seam_presentation_ticks'],[[2000,4000]])
        self.assertEqual(report['segments'][0]['source_clock']['source_pts'],[0,1])
        self.assertEqual(report['segments'][1]['minimum_psnr_db'],'inf')
        self.assertEqual(report['saved_checkpoint_encode_and_verify_seconds'],4)
        self.assertEqual((self.folder/'joined-0-4'/'verified.mp4').read_bytes(),b'joined artifact fixture')
        self.assertTrue(all(content_identity(path,lambda:False)==value for path,value in before.items()))

    def test_mixed_join_rejects_receipt_below_floor_and_preserves_a_failed_attempt(self):
        _,photo = self.mixed_stores()
        receipt = photo/'video-000.json'
        original = read_record(receipt)
        write_record(receipt,{**original,'verification':{**original['verification'],'raw_input_quality':
                     {'passed':True,'frames':2,'pictures_below_floor':0,'per_frame_squared_error':[63,0]}}})
        with (patch('benchmarks.phase3a_mixed_join.server.validate_document',side_effect=lambda state:state),
              patch('benchmarks.phase3a_mixed_join.sequences.playback',side_effect=lambda state:state),
              patch('benchmarks.phase3a_mixed_join.assemble') as assemble):
            with self.assertRaisesRegex(ValueError,'per-picture PSNR'):
                self.join(cancelled=lambda:False)
            with self.assertRaisesRegex(RuntimeError,'cancelled'):
                self.join(cancelled=lambda:True)
            assemble.assert_not_called()
        lane = self.folder/'joined-0-4'
        self.assertFalse((lane/'verified.mp4').exists())
        self.assertEqual(read_record(lane/'run.json')['state'],'cancelled')
        self.assertEqual([read_record(path)['state'] for path in lane.glob('attempt-*.json')], ['rejected'])

    def test_mixed_join_rejects_missing_renderer_provenance_and_stale_runtime(self):
        camera,_ = self.mixed_stores()
        session_path = camera.parent/'session.json'
        original = read_record(session_path)
        truncated = {name:digest for name,digest in original['implementation'].items() if name!='hdr_render.py'}
        write_record(session_path,{**original,'implementation':truncated})
        with (patch('benchmarks.phase3a_mixed_join.server.validate_document',side_effect=lambda state:state),
              patch('benchmarks.phase3a_mixed_join.sequences.playback',side_effect=lambda state:state),
              patch('benchmarks.phase3a_mixed_join.assemble') as assemble):
            with self.assertRaisesRegex(ValueError,'Incomplete scene implementation manifest'):
                self.join(cancelled=lambda:False)
            write_record(session_path,{**original,'tool_versions':['wrong runtime']})
            with self.assertRaisesRegex(ValueError,'configuration or runtime differs'):
                self.join(cancelled=lambda:False)
            assemble.assert_not_called()
        self.assertFalse((self.folder/'joined-0-4'/'verified.mp4').exists())
