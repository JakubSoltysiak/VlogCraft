"""Authoring admission, ephemeral original-frame patches and durable grade values."""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

import color_management
import grading
import project_store
import server
import timing


class GradeDraftTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        source=self.root/'field.png'
        Image.new('RGB',(128,72),(68,119,164)).save(source)
        self.state=server.default_state()
        self.state['output'].update(width=128,height=72,fps='30000/1001')
        asset=dict(server.probe(source),id='field',kind='image',path=str(source),name=source.name)
        clip=server.default_clip(asset)
        clip.update(id='shot',position=.1,end=.5)
        self.state['assets']=[asset]
        self.state['tracks'][1]['clips']=[clip]
        rows=[f'{b} {g} {r}' for b in (0,1) for g in (0,1) for r in (0,1)]
        ident,asset=grading.import_cube('LUT_3D_SIZE 2\n'+'\n'.join(rows),'Generated swap')
        self.state['luts']={ident:asset}
        self.grade=dict(grade='warm',lutStrength=.5,lutId=ident,look={'blue':[0,.3,.2,.77,1]})
        self.patch=dict(projectId=server.GRADE_PROJECT_ID,revision=0,epoch=0,grade=self.grade,clipId='shot',frame=4)

    def test_ephemeral_frame_and_atomic_targets(self):
        original=deepcopy(self.state)
        snap=deepcopy(self.state)
        server.check_grade_targets(snap,self.patch,True)
        with patch.object(server,'WORK',self.root):
            before=server.reference_frame(deepcopy(original),4)
            after=server.reference_frame(snap,4)
        self.assertNotEqual(before['image'],after['image'])
        self.assertEqual(self.state,original)
        valid=dict(self.patch,clipIds=['shot'])
        server.check_grade_targets(self.state,valid,False)
        for args in (dict(valid,clipIds=['shot','missing']),dict(valid,clipIds=['shot','shot']),
                     dict(valid,grade=dict(self.grade,mask='ellipse')),
                     dict(valid,grade=dict(self.grade,lutId='missing',lutStrength=0))):
            with self.assertRaises(ValueError):server.check_grade_targets(self.state,args,False)
        self.assertEqual(self.state,original)
        for prop,value in [('locked',True),('hidden',True)]:
            snap=deepcopy(original)
            snap['tracks'][1][prop]=value
            with self.assertRaises(ValueError):server.check_grade_targets(snap,self.patch,True)
        with self.assertRaisesRegex(ValueError,'outside'):server.check_grade_targets(original,dict(self.patch,frame=0),True)
        with self.assertRaisesRegex(ValueError,'different project'):
            server.check_grade_context(dict(valid,projectId='closed'),required=True,check_revision=True)

    def test_project_compatibility_and_explicit_clear(self):
        for mode in ('hdr10','sdr'):
            state=deepcopy(self.state)
            state['output']['color']={'output':mode}
            clip=state['tracks'][1]['clips'][0]
            clip.update(self.grade)
            saved=deepcopy(state)
            with self.assertRaisesRegex(ValueError,'legacy SDR'):server.check_grade_targets(state,self.patch,True)
            with self.assertRaisesRegex(ValueError,'legacy SDR'):
                server.check_grade_targets(state,dict(self.patch,clipIds=['shot'],grade=dict(self.grade,lutStrength=0)),False)
            server.check_grade_targets(state,dict(self.patch,clipIds=['shot'],grade={'grade':'neutral'}),False)
            self.assertEqual(state,saved)

        state=deepcopy(self.state)
        state['tracks'][1]['clips'][0].update(self.grade)
        path=self.root/'grade.vlogcraft'
        project_store.save(path,timing.encode(state),server.validate_document)
        restored=server.validate_document(json.loads(path.read_bytes()))
        clip=restored['tracks'][1]['clips'][0]
        for field,value in self.grade.items():self.assertEqual(clip[field],value)
        # A damaged primary must recover the full grade and its portable table from the backup.
        project_store.save(path,timing.encode(self.state),server.validate_document)
        path.write_bytes(b'{')
        recovered,used_backup=project_store.load(path,server.validate_document)
        self.assertTrue(used_backup)
        self.assertEqual(restored,recovered)
        for malformed in ([], {'':{}}, {self.grade['lutId']:{'size':2,'data':''}}):
            rejected=deepcopy(state)
            rejected['luts']=malformed
            with self.assertRaisesRegex(ValueError,'LUT'):server.validate_document(timing.encode(rejected))
        for bad in (True,-.01,1.01,'1'):
            snapshot=deepcopy(state)
            snapshot['tracks'][1]['clips'][0]['lutStrength']=bad
            with self.assertRaisesRegex(ValueError,'strength'):server.validate_state(snapshot,snapshot)
        # Full strength is implicit in a legacy clip and stays implicit after a save.
        clip['lutStrength']=1
        self.assertNotIn('lutStrength',server.validate_state(restored,restored)['tracks'][1]['clips'][0])


class ManagedGradeDraftTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        source=self.root/'field.mp4'
        subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','color=gray:s=128x72:r=30:d=0.2',
                        '-color_primaries','bt709','-color_trc','bt709','-colorspace','bt709','-color_range','tv',
                        '-c:v','libx264',str(source)],check=True)
        self.state=server.default_state()
        self.state['output'].update(width=128,height=72,color=dict(version=1,workingSpace=color_management.WORKING,
                                    output='sdr',sdrWhiteNits=160))
        asset=dict(server.probe(source),id='field',kind='video',path=str(source),name=source.name)
        self.state['assets']=[asset]
        self.clip=server.default_clip(asset)
        self.clip.update(id='field',hdrExposure=.25,contrast=1.2,inputColor={'profile':'rec709','range':'limited'})
        self.state['tracks'][1]['clips']=[self.clip]
        self.curve={'version':1,'enabled':True,'luminanceCurveNits':[35,142,315]}
        self.patch=dict(projectId=server.GRADE_PROJECT_ID,revision=0,epoch=0,grade={'managedGrade':self.curve},clipId='field',frame=1)

    def test_video_draft_patches_only_the_frozen_target(self):
        original=deepcopy(self.state)
        draft=deepcopy(self.state)
        server.check_grade_targets(draft,self.patch,True)
        self.assertEqual(self.state,original)
        self.assertEqual(draft['tracks'][1]['clips'][0],dict(self.clip,managedGrade=self.curve))
        with patch.object(server,'WORK',self.root):
            self.assertNotEqual(server.reference_frame(original,1)['image'],server.reference_frame(draft,1)['image'])

    def test_atomic_validation_keeps_the_legacy_clear_and_bypass_remedies(self):
        checks=dict(self.patch,clipIds=['field'])
        original=deepcopy(self.state)
        server.check_grade_targets(self.state,checks,False)
        self.assertEqual(original,self.state)
        for invalid in (None, dict(self.curve,version=999),dict(self.curve,luminanceCurveNits=[60,50,315])):
            with self.assertRaisesRegex(ValueError,'[Mm]anaged luminance curve'):
                server.check_grade_targets(self.state,dict(checks,grade={'managedGrade':invalid}),False)
        with self.assertRaisesRegex(ValueError,'separately'):
            server.check_grade_targets(self.state,dict(checks,grade=dict(checks['grade'],grade='warm')),False)
        self.clip['grade']='warm'
        with self.assertRaisesRegex(ValueError,'legacy SDR'):
            server.check_grade_targets(self.state,checks,False)
        server.check_grade_targets(self.state,dict(checks,grade={'grade':'neutral'}),False)
        self.clip.update(grade='neutral',managedGrade=self.curve)
        self.state['output'].pop('color')
        with self.assertRaisesRegex(ValueError,'Managed SDR or HDR10'):
            server.check_grade_targets(self.state,checks,False)
        server.check_grade_targets(self.state,dict(checks,grade={'managedGrade':dict(self.curve,enabled=False)}),False)

    def test_legacy_output_keeps_the_curve_and_unknown_versions_protect_the_primary(self):
        self.clip['managedGrade']=self.curve
        self.state['output'].pop('color')
        document=timing.encode(self.state)
        path=self.root/'managed.vlogcraft'
        project_store.save(path,document,server.validate_document)
        project_store.save(path,document,server.validate_document)
        checked,_=project_store.load(path,server.validate_document)
        self.assertEqual(checked['tracks'][1]['clips'][0]['managedGrade'],self.curve)
        path.write_bytes(b'{')
        recovered,used_backup=project_store.load(path,server.validate_document)
        self.assertTrue(used_backup)
        self.assertEqual(recovered,checked)
        self.clip['managedGrade']=dict(self.curve,version=999)
        future=json.dumps(timing.encode(self.state)).encode()
        path.write_bytes(future)
        with self.assertRaisesRegex(ValueError,'Unsupported managed luminance curve version'):
            project_store.load(path,server.validate_document)
        with self.assertRaisesRegex(ValueError,'Unsupported managed luminance curve version'):
            project_store.save(path,document,server.validate_document)
        self.assertEqual(path.read_bytes(),future)

    def test_wrong_clip_types_are_rejected_on_authoring_and_save(self):
        title=dict(server.default_title(),id='title')
        audio=dict(self.clip,id='audio',kind='audio')
        self.state['tracks'][0]['clips']=[title]
        self.state['tracks'][3]['clips']=[audio]
        for clip in [title,audio]:
            with self.assertRaisesRegex(ValueError,'only.*(video|media)'):
                server.check_grade_targets(self.state,dict(self.patch,clipIds=[clip['id']]),False)
            clip['managedGrade']=self.curve
            with self.assertRaisesRegex(ValueError,'only to video'):
                server.validate_document(timing.encode(self.state))
            del clip['managedGrade']

