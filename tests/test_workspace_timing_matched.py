import unittest

from windows_workspace_timing_matched import WORKSPACES, couple


def fixture(delta=0, later=0):
    samples=[]
    for cycle in range(1,10):
        for workspace in WORKSPACES:
            time=16+delta if cycle<=3 else 16+later
            samples.append({'cycle':cycle,'preset':workspace,'focused_visible':True,
                            'handler_ms':5,'first_frame_ms':10,'second_frame_ms':time,
                            'after_handler_ms':time-5,'between_callbacks_ms':time-10,
                            'layouts':1,'style_recalculations':2,'main_thread_ms':{'TaskDuration':6}})
    return {'complete':True,'fixture':{'project_sha256':'test'},'power_scheme':'balanced','power':'AC',
            'viewport':{'width':1366,'height':768,'dpr':1.75}, 'webview':'same',
            'requested_cycles':9,'workspace_order':list(WORKSPACES),'starting_workspace':'Edit','samples':samples}


class WorkspaceTimingComparisonTests(unittest.TestCase):
    def test_strict_gate_uses_first_three_per_workspace(self):
        same=couple(fixture(),fixture(delta=3,later=20))
        self.assertTrue(same['strict_workspace_gate_passed'])
        audio=same['workspaces']['Audio']
        self.assertEqual(audio['legacy_gate']['median_delta_ms'],3)
        self.assertEqual(audio['descriptive_all_cycles']['second_frame_ms']['median_delta'],20)
        self.assertEqual(audio['descriptive_all_cycles']['handler_ms']['median_delta'],0)
        self.assertEqual(audio['descriptive_all_cycles']['TaskDuration']['median_delta'],0)
        slower=couple(fixture(),fixture(delta=4))
        self.assertTrue(slower['gate_evaluable'])
        self.assertFalse(slower['strict_workspace_gate_passed'])

    def test_fixture_or_foreground_mismatch_preserves_observations(self):
        control,candidate=fixture(),fixture()
        candidate['fixture']={'project_sha256':'changed'}
        result=couple(control,candidate)
        self.assertIn('fixture',result['condition_differences'])
        self.assertIsNone(result['strict_workspace_gate_passed'])
        self.assertEqual(result['workspaces']['Audio']['legacy_gate']['median_delta_ms'],0)
        candidate=fixture()
        candidate['samples'][0]['focused_visible']=False
        self.assertIsNone(couple(control,candidate)['strict_workspace_gate_passed'])
        candidate=fixture()
        candidate['samples'][-1]['focused_visible']=False
        self.assertTrue(couple(control,candidate)['strict_workspace_gate_passed'])
        self.assertFalse(couple(control,candidate)['workspaces']['Color']['foreground_visible_all_cycles'])


if __name__=='__main__':
    unittest.main()
