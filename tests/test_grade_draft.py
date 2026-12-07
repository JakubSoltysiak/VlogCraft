"""Authoring admission, ephemeral original-frame patches and durable grade values."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PIL import Image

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

