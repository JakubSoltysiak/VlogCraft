"""Missing or unmatched export controls must remain visible and private."""
import json
from pathlib import Path
import tempfile
import unittest
from report_responsive_exports import CASES, report

class ExportReportTests(unittest.TestCase):
    def test_partial_and_nonidentical_arms_do_not_become_timing_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            left,right=Path(tmp)/'control',Path(tmp)/'candidate'
            complete=dict(ac_start='AC',ac_end='AC',power_scheme='Balanced',survivors=0,decoded_matches_control=True,
                fixture_sha256='private-source',video='private-picture',audio='private-wave',pictures=6,pcm_endpoint=4800,
                startup_gate_passed=True,client_seconds=10)
            def store(root,case,**fields):
                dest=root/case/'timing.json';dest.parent.mkdir(parents=True)
                dest.write_text(json.dumps({**complete,**fields}))
            for case in CASES:store(right,case)
            store(left,CASES[0],client_seconds=12,startup_gate_passed=False)
            store(left,CASES[1],video='different')
            store(left,CASES[2],power_scheme='other')
            result=report(left,right);rows=result['cases']
            self.assertEqual(rows[CASES[0]]['client_delta_s'],-2)
            self.assertIs(rows[CASES[0]]['parent']['startup_gate_passed'],False)
            for case in CASES[1:]:self.assertIsNone(rows[case]['client_delta_s'])
            self.assertIn('missing receipt',rows[CASES[3]]['reasons_comparison_unavailable'])
            self.assertNotIn('private-',json.dumps(result))
