from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import project_store
import server
import timing


def project(fps):
    state = server.default_state()
    state['output'].update(width=640,height=360,fps=fps)
    rate = timing.rate(fps)
    cue = dict(server.default_title(), textLayout='caption', text='Łódź 100%', titleAlign='lower',
               position=float(239/rate),end=float(2/rate),fadeIn=0,fadeOut=0)
    state['tracks'].insert(0,dict(server.make_track('video',5),role='captions',clips=[cue]))
    return state


class CaptionProjectTests(unittest.TestCase):
    def test_exact_published_clock_and_recovery(self):
        for fps in ['30000/1001','60000/1001',30]:
            state = project(fps)
            checked = server.validate_state(state, state)
            with TemporaryDirectory() as work:
                path = Path(work)/'project.vlogcraft'
                doc = timing.encode(checked)
                clock = doc['tracks'][0]['clips'][0]['timing']
                self.assertEqual((clock['positionFrame'], clock['outTick'], Fraction(clock['sourceTimeBase'])),
                                 (239, 2, 1/timing.rate(fps)))
                project_store.save(path,doc,server.validate_document)
                second=deepcopy(checked)
                second['output']['captionBurnIn']=False
                second['tracks'][0]['clips'][0]['text']='Changed'
                project_store.save(path,timing.encode(second),server.validate_document)
                restored, recovered=project_store.load(path,server.validate_document)
                self.assertFalse(recovered)
                self.assertEqual(restored['tracks'][0]['clips'][0]['text'],'Changed')
                self.assertIs(restored['output']['captionBurnIn'],False)
                path.write_bytes(b'{')
                restored,recovered=project_store.load(path,server.validate_document)
                self.assertTrue(recovered)
                self.assertEqual(restored['tracks'][0],checked['tracks'][0])

    def test_invalid_associations_overlap_and_lane_membership(self):
        state=project(30)
        lane=state['tracks'][0]
        cue=lane['clips'][0]
        for extra in [dict(cue,id='overlap'), dict(server.default_title(),id='general'),
                      dict(cue,id='legacy',captionFor='linked')]:
            lane['clips']=[cue,extra]
            with self.assertRaises(ValueError):
                server.validate_state(state,state)
        lane['clips']=[cue]
        with self.assertRaisesRegex(ValueError,'audio solo'):
            server.validate_state(dict(state,tracks=[dict(lane,solo=True)]),state)
        state['tracks'].append(dict(lane,id='second',clips=[]))
        with self.assertRaisesRegex(ValueError,'one flat'):
            server.validate_state(state,state)

    def test_legacy_proposal_writes_its_caption_to_a_regular_picture_track(self):
        state=project(30)
        lane=deepcopy(state['tracks'][0])
        main=next(t for t in reversed(state['tracks']) if t['type']=='video')
        media=dict(id='camera',kind='video',duration=2,hasAudio=False,name='Camera')
        main['clips']=[server.default_clip(media)]
        state['assets']=[media]
        legacy=server._legacy(state)
        legacy['timeline'][0]['caption']='Associated title'
        result=server._apply_legacy(state,legacy)
        self.assertEqual(result['tracks'][0],lane)
        self.assertTrue(any(c.get('captionFor')==main['clips'][0]['id']
                            for t in result['tracks'][1:] for c in t['clips']))

    def test_legacy_title_and_caption_for_are_retained(self):
        state=server.default_state()
        state['tracks'][0]['clips']=[dict(server.default_title(),captionFor='old',text='Legacy')]
        legacy=server.validate_state(state,state)['tracks'][0]['clips'][0]
        self.assertNotIn('textLayout',legacy)
        self.assertEqual(legacy['captionFor'],'old')
