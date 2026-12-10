"""Missing measurements and failed attempts must survive public collation."""
import json
from pathlib import Path
import tempfile
import unittest

from verify_practical_render import compare


class PracticalReportTests(unittest.TestCase):
    def test_partial_reverse_is_neither_a_speed_gain_nor_a_picture_disagreement(self):
        def write(folder, name, data):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(json.dumps(data), encoding='utf8')

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            camera = root / 'p1/4-long'
            write(camera, 'attempt-error.log', 'first acquisition timed out')
            complete = {'window_seconds': 2, 'startup_media_seconds': 280,
                        'reference_seconds': 2, 'client_seconds': 255, 'peak_private_mib': 2000,
                        'available_start_mib': 9999, 'idle_sample_cpu_percent': 12, 'processes': [],
                        'start_power': 'AC', 'end_power': 'AC',
                        'fresh': {'seconds': 240, 'hit': False, 'key': 'range'},
                        'cached': {'seconds': .01, 'hit': True, 'key': 'range'}}
            witness = {'pictures': 360, 'audio_endpoint_samples': 288000, 'preview': 'p',
                       'reference': 'r', 'video': 'v', 'pcm': 'a'}
            for arm in ('p1-long-followup/1-long', 'h1/4-long', 'h2/1-long'):
                write(root / arm, 'timing.json', complete)
                write(root / arm, 'witness.json', witness)
                write(root / arm, 'startup-timeout.json', {'limit_seconds': 150})
            end = root / 'p2/1-long'
            write(end, 'timing.partial.json', {**{k: complete[k] for k in ('window_seconds','reference_seconds')},
                  'startup_media_seconds': 550, 'completed': 'reference'})
            write(end, 'startup-timeout.json', {'limit_seconds': 150})
            write(end, 'attempt-error.log', 'Composited request exceeded 480 seconds')
            result = compare(root, ('h1', 'h2'))
            gate = result['gates']['long']
            self.assertTrue(gate['all_available_witnesses_identical'])
            self.assertFalse(gate['all_witnesses_identical'])
            self.assertNotIn('export', gate)
            self.assertEqual(gate['witness_arms'], ['p1','h1','h2'])
            row = result['attempts'][3]
            self.assertTrue(row['supplemental'])
            self.assertFalse(row['original_attempt']['startup_gate_passed'])
            row = next(r for r in result['attempts'] if r['arm']=='p2' and r['mode']=='long')
            self.assertEqual((row['startup'],row['fresh_timeout_seconds']), (550,480))
            self.assertNotIn('export', row)
