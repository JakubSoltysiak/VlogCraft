from copy import deepcopy
from fractions import Fraction
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import desktop_recovery
import project_store
import server
import timing


class TimelineMarkerPersistence(unittest.TestCase):
    def test_exact_ticks_reopen_with_the_same_media_and_output(self):
        state=server.default_state()
        state['output']['fps']='30000/1001'
        title=server.default_title(float(Fraction(143*1001,30000)))
        state['tracks'][0]['clips']=[title]
        state=server.validate_document(timing.encode(state))
        markers=[{'id':'one','label':'Łódź & <b>','positionTick':143*4004},
                 {'id':'two','label':'Later','positionTick':108_001*4004}]

        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'project.vlogcraft'
            with patch.multiple(server,PROJECT=path,STATE=deepcopy(state),RECOVERED=False):
                server.save_state(server.validate_state({**state,'markers':markers}))
            disk=json.loads(path.read_bytes())
            expected=timing.encode(state)
            self.assertEqual(disk['version'],4)
            self.assertEqual(disk['markers'],markers)
            self.assertEqual(disk['tracks'],expected['tracks'])
            self.assertEqual(disk['assets'],expected['assets'])
            self.assertEqual(disk['output'],expected['output'])
            reopened,recovered=project_store.load(path,server.validate_document)

        self.assertFalse(recovered)
        self.assertEqual(reopened['markers'],markers)
        self.assertEqual(Fraction(reopened['markers'][0]['positionTick'],120000),Fraction(143*1001,30000))
        for fps in timing.RATES:
            with self.subTest(fps=fps):
                self.assertEqual((Fraction(120000,1)/fps).denominator,1)
                reopened['output']['fps']=timing.persisted_rate(fps)
                self.assertEqual(server.validate_document(timing.encode(reopened))['markers'],markers)

    def test_legacy_and_invalid_marker_documents(self):
        older=server.default_state()
        older.pop('markers')
        self.assertEqual(server.validate_document({'version':2})['markers'],[])
        self.assertEqual(server.validate_document(older)['markers'],[])
        self.assertEqual(server.validate_document(timing.encode(older))['markers'],[])
        self.assertEqual(server.state_digest(older),server.state_digest({**older,'markers':[]}))
        marker={'id':'one','label':'Opening','positionTick':4004}
        invalid=[None,{},[None],[{**marker,'id':'<> '}],[marker,marker],
                 [{**marker,'label':'  '}],[{**marker,'label':'x'*91}],[{**marker,'label':'a\u0000b'}],[{**marker,'positionTick':True}],
                 [{**marker,'positionTick':-1}],[{**marker,'positionTick':4004.5}],
                 [{**marker,'positionTick':2**53}]]
        for values in invalid:
            with self.subTest(markers=values),self.assertRaisesRegex(ValueError,'timeline marker'):
                server.validate_document({**older,'markers':values})

        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'project.vlogcraft'
            good=timing.encode({**older,'markers':[marker]})
            project_store.backup_path(path).write_text(json.dumps(good),encoding='utf8')
            path.write_text(json.dumps({**good,'markers':invalid[-1]}),encoding='utf8')
            state,recovered=project_store.load(path,server.validate_document)
            self.assertTrue(recovered)
            self.assertEqual(state['markers'],[marker])

    def test_recovery_retains_unsaved_marker_edits_and_reopens_a_distinct_project(self):
        with tempfile.TemporaryDirectory() as folder:
            project=Path(folder)/'current.vlogcraft'
            other=Path(folder)/'other.vlogcraft'
            state=server.default_state()
            original={'id':'one','label':'Opening','positionTick':4004}
            updated={**original,'label':'Updated','positionTick':8008}
            project_store.save(project,timing.encode({**state,'markers':[original]}),server.validate_document)
            project_store.save(other,timing.encode(state),server.validate_document)
            opened,_=project_store.load(project,server.validate_document)
            with patch.multiple(server,PROJECT=project,STATE=opened,RECOVERED=False):
                recovery=desktop_recovery.Recovery(server,folder)
                self.assertTrue(recovery.checkpoint({
                    'epoch':recovery.epoch,'sequence':1,'revision':1,
                    'document':{'name':opened['name'],'tracks':opened['tracks'],'output':opened['output'],
                                'markers':[updated]},
                    'ui':{'history':{'encoding':'json','data':json.dumps({'undo':[{'markers':[original]}],'redo':[]})}},
                }))
                recovery.journal.flush()
                before,_=project_store.load(project,server.validate_document)
                self.assertEqual(before['markers'],[original])
                restarted=desktop_recovery.Recovery(server,folder)
                self.assertEqual(restarted.restore['history']['encoding'],'json')
            restored,_=project_store.load(project,server.validate_document)
            untouched,_=project_store.load(other,server.validate_document)
            self.assertEqual(restored['markers'],[updated])
            self.assertEqual(untouched['markers'],[])
