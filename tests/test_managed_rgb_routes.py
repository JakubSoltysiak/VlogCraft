"""Managed LUT dependency, persistence and delivery boundaries."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import checkpoint_export
import grading
import hdr10plus_export
import managed_grade
import managed_grade_routes
import mixed_export
import native_plan
import native_project_plan
import preview_dependencies
import project_store
import server
import timing
from test_hdr_color import project


class ManagedRgbRoutes(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        asset = dict(id='flat',name='Flat',path=str(self.root/'flat.mkv'),kind='video',duration=1,
                     width=128,height=72,sampleAspectRatio='1:1',rotation=0,hasAudio=False,
                     colorPrimaries='bt2020',colorTransfer='smpte2084',colorSpace='bt2020nc',colorRange='tv')
        self.state = project([asset],128,72)
        self.clip = self.state['tracks'][0]['clips'][0]
        self.ident, entry = grading.import_cube('LUT_3D_SIZE 2\n'+'\n'.join(['0.9 0.1 0.8']*8),'Creative.cube')
        self.state['luts'] = {self.ident:entry}
        self.grade = dict(version=2,enabled=True,luminanceCurveNits=[18,100,400],
                          rgbCurves={'red':[15,80,300]},lut=dict(id=self.ident,enabled=True,strength=.5,
                                                              interpretation='linear-rec2020-1000-v1'))
        self.clip['managedGrade'] = self.grade

    def preview(self):
        return preview_dependencies.project(self.state,0,1,128)

    def test_dependency_changes_and_freeze(self):
        key, frozen = self.preview()
        self.assertEqual(frozen['luts'],self.state['luts'])
        self.assertEqual(managed_grade_routes.implementation(self.state['tracks']),managed_grade.RGB_IMPLEMENTATION)
        self.grade['lut']['strength'] = .9
        self.assertNotEqual(key,self.preview()[0])
        self.assertEqual(frozen['tracks'][0]['clips'][0]['managedGrade']['lut']['strength'],.5)
        self.grade['lut']['strength'] = .5
        with patch.object(managed_grade,'RGB_IMPLEMENTATION','future-implementation'):
            self.assertNotEqual(key,self.preview()[0])
        ident, entry = grading.import_cube('LUT_3D_SIZE 2\n'+'\n'.join(['0.8 0.1 0.8']*8),'Creative.cube')
        self.state['luts'][ident] = entry
        self.grade['lut']['id'] = ident
        new_key,new_snapshot = self.preview()
        self.assertNotEqual(key,new_key)
        self.assertEqual(list(new_snapshot['luts']),[ident])
        self.assertEqual(list(frozen['luts']),[self.ident])

    def test_nested_children_save_reopen_and_backup(self):
        track = self.state['tracks'][0]
        track['clips'] = [dict(kind='sequence',id='nest',start=0,end=.5,position=0,
                               children=[{**track,'id':'child','clips':[self.clip]}])]
        path = self.root/'nested.vlogcraft'
        doc = timing.encode(self.state)
        project_store.save(path,doc,server.validate_document)
        project_store.save(path,doc,server.validate_document)
        for backup in (False,True):
            if backup:
                path.write_bytes(b'{')
            state,recovered = project_store.load(path,server.validate_document)
            self.assertEqual(recovered,backup)
            child = state['tracks'][0]['clips'][0]['children'][0]['clips'][0]
            self.assertEqual(child['managedGrade'],self.grade)
            self.assertEqual(preview_dependencies.project(state,0,1,128)[1]['luts'],self.state['luts'])
            self.assertTrue(managed_grade_routes.check_delivery(state,{},False))

    def test_zero_and_bypass_still_require_a_valid_lut(self):
        self.grade['rgbCurves'] = {}
        for enabled, lut_on, strength in [(False,True,1),(True,False,1),(True,True,0)]:
            with self.subTest(enabled=enabled,lut_on=lut_on,strength=strength):
                self.grade.update(enabled=enabled)
                self.grade['lut'].update(enabled=lut_on,strength=strength)
                self.assertFalse(managed_grade.active(self.clip))
                self.assertEqual(list(self.preview()[1]['luts']),[self.ident])
                with patch.dict(self.state['luts'],clear=True):
                    for check in (self.preview,lambda:server.validate_document(timing.encode(self.state)),
                                  lambda:managed_grade_routes.check_delivery(self.state,{},False),
                                  lambda:server.check_grade_targets(self.state,{'clipIds':[self.clip['id']],
                                                     'grade':{'managedGrade':self.grade}},False)):
                        with self.assertRaisesRegex(ValueError,'[Ll][Uu][Tt]'):
                            check()

    def test_unknown_contract_does_not_replace_primary(self):
        path = self.root/'grade.vlogcraft'
        doc = timing.encode(self.state)
        project_store.save(path,doc,server.validate_document)
        project_store.save(path,doc,server.validate_document)
        broken=deepcopy(doc)
        broken['tracks'][0]['clips'][0]['managedGrade']['lut']['interpretation']='camera-log'
        encoded=json.dumps(broken).encode()
        path.write_bytes(encoded)
        with self.assertRaises(project_store.UnsafeRecoveryError):
            project_store.load(path,server.validate_document)
        with self.assertRaises(project_store.UnsafeRecoveryError):
            project_store.save(path,doc,server.validate_document)
        self.assertEqual(path.read_bytes(),encoded)

    def test_damaged_selected_lut_preserves_the_primary(self):
        path = self.root/'damaged.vlogcraft'
        doc = timing.encode(self.state)
        project_store.save(path,doc,server.validate_document)
        project_store.save(path,doc,server.validate_document)
        broken=deepcopy(doc)
        broken['luts'][self.ident]['data']='AAAA'
        data=json.dumps(broken).encode()
        path.write_bytes(data)
        with self.assertRaisesRegex(project_store.UnsafeRecoveryError,'LUT'):
            project_store.load(path,server.validate_document)
        self.assertEqual(path.read_bytes(),data)
        self.assertEqual(json.loads(project_store.backup_path(path).read_bytes()),doc)

    def test_routes_refuse_a_lut_alone_before_media_work(self):
        self.grade['rgbCurves']={}
        for route in [lambda:native_plan.compile_plan(self.state),
                      lambda:native_project_plan.compile_project(self.state,self.root),
                      lambda:mixed_export.compile_mixed(self.state,self.root),
                      lambda:checkpoint_export.preflight(self.state),
                      lambda:hdr10plus_export.timeline_source(self.state)]:
            with self.assertRaisesRegex(ValueError,'managed creative grade'):
                route()
        for request in [{'delivery':d} for d in ('hdr10plus-copy','youtube-hdr','samsung-hdr10plus')]+[
                    {'delivery':'hdr10plus-master','checkpointExport':True},{'experimentalFirstExport':True}]:
            with self.assertRaisesRegex(ValueError,'managed creative grade'):
                managed_grade_routes.check_delivery(self.state,request,False)
        self.assertTrue(managed_grade_routes.check_delivery(self.state,{'delivery':'hdr10plus-master'},False))
