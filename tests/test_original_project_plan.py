from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest

from benchmarks.phase3a_original_project import ROOT, mapped_stores, readiness
from benchmarks.phase3a_segment_resume import Span, canonical, write_record
from export_scratch import lease


class OriginalProjectPlanTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)
        self.pins = {'source': {'stat': [1,2,3,4,5], 'sha256': 'a'*64}}
        self.plan = {'fps': '60', 'pictures': 4, 'samples_per_channel': 3200, 'nominal_scratch_budget_bytes': 0,
                     'output': {'fps': 60}, 'scenes': [self.scene(0,0,2),self.scene(1,2,4)]}

    def scene(self, scene, first, last):
        return {'scene': scene,'frames':[first,last],'route':'managed-static-still', 'segment_frame_budget':last-first,
                'segments':[Span(first,last,first,Fraction(60)).binding]}

    def materialize_receipt(self, scene, *, codec='code'):
        lane = self.folder/f'scene-{scene["scene"]:02d}'/'serial'
        lane.mkdir(parents=True)
        (lane.parent/'.lease').write_bytes(b'0')
        implementation = {name:sha256((ROOT/name).read_bytes()).hexdigest()
                          for name in ('benchmarks/phase3a_segment_resume.py','main10_quality.py')}
        session = {'raw_input_gate':True,'accumulate_camera':False,'output':self.plan['output'], 'frame_rate':'60',
                   'segment_frame_budget':scene['segment_frame_budget'],'spans':scene['segments'],'pins':self.pins,
                   'implementation':implementation}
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
                     'raw_input_quality':quality}
            write_record(part.with_suffix('.json'),{'binding':binding,'artifact':sha256(part.read_bytes()).hexdigest(),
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
