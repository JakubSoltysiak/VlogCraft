import json
import math
from pathlib import Path
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'benchmarks'))
from grade_closeout_campaign import plan
from grade_closeout_statistics import summarize


class GradeCloseoutStatisticsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        declared = list(plan())
        (self.folder/'plan.json').write_text(json.dumps(declared), encoding='utf-8')
        self.paths = {}
        for index, slot in enumerate(declared, 1):
            pair, build, startup, grade, trace = slot
            name = f'{index:02}-pair{pair}-{build}-{startup}-{grade}'+('-observer' if trace else '')
            case = self.folder/name
            case.mkdir()
            path = case/'measurement.json'
            self.paths[slot] = path
            path.write_text(json.dumps(self.measurement(index, *slot)), encoding='utf-8')

    def edit(self, slot, operation):
        path = self.paths[slot]
        row = json.loads(path.read_bytes())
        operation(row)
        path.write_text(json.dumps(row), encoding='utf-8')
        return path, row

    @staticmethod
    def measurement(index, pair, build, startup, grade, trace):
        elapsed = 1200 if startup == 'immediate' else 1000
        if grade == 'legacy':
            elapsed = 1400
        if build == 'candidate' and startup == 'settled' and grade == 'neutral':
            elapsed *= 1.10 if pair in (1, 4, 5) else .90
        if trace:
            elapsed *= 1.10 if build == 'candidate' else 1.03
        job_id = f'{index:032x}'
        row = {
            'valid': True, 'startup': startup, 'grade': grade, 'external_observer': trace,
            'job_id': job_id, 'receipt_ms': elapsed, 'project_ready_ms': 700,
            'additional_wait_ms': 1100 if startup == 'settled' else 0,
            'reference_seconds': [.15, .16, .14, .20], 'cold_preview_seek_seconds': .34,
            'peak_private_mib': 345, 'ac_start': True, 'ac_end': True, 'owned_remaining': [0, 0],
            'source_sha256': 'a'*64, 'delivery': {
                'video_sha256': 'b'*64, 'pictures': 48, 'fps': '60/1',
                'audio': {'audio_endpoint_samples': 38400, 'decoded_pcm_sha256': 'c'*64},
                'private_file': r'C:\Users\PrivatePerson\test.mp4',
            },
            'submission_workers': {'scan_ns': 200_000, 'media': []},
            'client': {'client_ms': elapsed+10, 'accepted_ms': 30, 'count': 10, 'poll_ms': 25,
                       'last_rendering_ms': elapsed-15, 'last_rendering_request_ms': elapsed-17,
                       'changes': [{'stage': 'video', 'status': 'rendering', 'positive_counter': True,
                                    'request_ms': 200, 'observed_ms': 210}]},
        }
        if trace:
            stages = []
            for stage_index, (name, start, end) in enumerate((
                ('video', 50, 550), ('pcm', 560, 710), ('segment-mux', 720, 750), ('final-mux', 760, 800),
            )):
                stages.append({'stage': name, 'pid': 100+stage_index,
                               'segment': None if name == 'final-mux' else 0,
                               'created_from_submission_ns': start*10**6, 'exited_from_submission_ns': end*10**6,
                               'lifetime_ns': (end-start)*10**6})
            row['receipt_start_to_mp4_creation_ms'] = 750
            row['export_observer'] = {
                'fixture_stage_capture_complete': True, 'job_id': job_id,
                'clock': {'qpc_alignment_usable': True}, 'stages': stages,
                'receipt_started_from_submission_ns': 20*10**6,
                'media_active_at_submission': [{'image': 'ffmpeg.exe', 'pid': 301,
                                                'created_from_submission_ns': -20*10**6}],
            }
        return row

    def test_complete_comparison_uses_only_declared_primary_pairs(self):
        report = summarize(self.folder)
        self.assertTrue(report['ordinary_cohort_complete'])
        self.assertTrue(report['all_planned_groups_complete'])
        self.assertEqual(len(report['rows']), 36)
        groups = report['groups']
        self.assertEqual(groups['immediate_neutral']['metrics']['receipt_ms']['parent']['median'], 1200)
        self.assertEqual(groups['settled_legacy']['matched_pairs'], [2, 5])
        receipt = groups['settled_neutral']['metrics']['receipt_ms']
        self.assertEqual(receipt['pairs'][1], [2, -100, .9])
        self.assertEqual(receipt['pairs'][3], [4, 100, 1.1])
        self.assertEqual(groups['immediate_neutral']['metrics']['additional_wait_ms']['ratio']['n'], 0)
        self.assertEqual(groups['settled_neutral']['metrics']['reference_frame_33_ms']['parent']['median'], 160)

        primary = report['primary']['metrics']['receipt_ms']
        self.assertEqual(primary['overall']['n'], 6)
        self.assertEqual(primary['overall']['degrees_of_freedom'], 5)
        self.assertEqual(primary['overall']['pairs_by_order']['parent-first'], [1, 4, 5])
        expected_log_mean = math.log(.9*1.1) / 2
        expected_se = (math.log(1.1)-math.log(.9)) / (2*math.sqrt(5))
        self.assertAlmostEqual(primary['overall']['upper_one_sided_95_ratio'],
                               math.exp(expected_log_mean+2.0150483733330233*expected_se), places=6)
        self.assertTrue(primary['gate_margin_straddled_by_order'])
        self.assertEqual(len(primary['leave_one_out']), 6)
        self.assertEqual(primary['leave_one_out'][0]['n'], 5)
        self.assertFalse(report['primary']['both_upper_bounds_below_margin'])
        public = json.dumps(report, allow_nan=False)
        self.assertNotIn('PrivatePerson', public)
        self.assertNotIn(str(self.folder), public)

    def test_retains_invalid_and_missing_attempts_with_one_replacement(self):
        slot = (2, 'candidate', 'settled', 'neutral', False)
        path, row = self.edit(slot, lambda row: row.update(valid=False, error_type='AssertionError'))
        missing = self.paths[(6, 'candidate', 'settled', 'neutral', False)]
        missing.unlink()
        report = summarize(self.folder)
        self.assertFalse(report['ordinary_cohort_complete'])
        primary = report['primary']['metrics']['client_ms']['overall']
        self.assertEqual(primary['n'], 4)
        self.assertIsNone(primary['upper_one_sided_95_ratio'])
        failed = next(row for row in report['rows'] if row.get('error_type') == 'AssertionError')
        self.assertEqual(failed['state'], 'invalid')
        self.assertEqual(failed['reason'], 'harness-rejected')

        retry = path.parent.with_name(path.parent.name+'-retry')
        retry.mkdir()
        row['valid'] = True
        (retry/'measurement.json').write_text(json.dumps(row), encoding='utf-8')
        report = summarize(self.folder)
        attempts = [row for row in report['rows'] if row['observation'] == failed['observation']]
        self.assertEqual([(row['attempt'], row['state']) for row in attempts], [(1, 'invalid'), (2, 'valid')])
        self.assertEqual(report['primary']['metrics']['client_ms']['overall']['n'], 5)
        self.assertIsNone(report['primary']['both_upper_bounds_below_margin'])

    def test_missing_stage_preserves_ordinary_and_observer_timing(self):
        slot = (5, 'candidate', 'settled', 'neutral', True)

        def drop_stage(row):
            trace = row['export_observer']
            trace['stages'].pop(1)
            trace['fixture_stage_capture_complete'] = False

        self.edit(slot, drop_stage)
        self.edit((6, 'parent', 'settled', 'neutral', True),
                  lambda row: row['export_observer']['clock'].update(qpc_alignment_usable=False))
        report = summarize(self.folder)
        self.assertTrue(report['ordinary_cohort_complete'])
        observer = report['external_observer']
        overhead = observer['observer_on_vs_off_by_build']
        self.assertEqual(overhead['candidate']['receipt_ms']['ratio']['n'], 4)
        self.assertTrue(overhead['candidate']['receipt_ms']['median_change_exceeds_5_percent'])
        self.assertFalse(overhead['parent']['receipt_ms']['median_change_exceeds_5_percent'])
        self.assertEqual(observer['stage_metrics']['video_lifetime_ms']['ratio']['n'], 3)
        self.assertEqual(observer['stage_metrics']['pcm_lifetime_ms']['ratio']['n'], 2)
        self.assertEqual(observer['stage_metrics']['receipt_to_video_start_ms']['parent']['median'], 30)
        self.assertEqual(observer['stage_metrics']['receipt_to_final_mux_start_minus_pre_final_children_ms']
                         ['candidate']['median'], 60)
        self.assertEqual(observer['stage_metrics']['coarse_before_mp4_creation_minus_pre_final_children_ms']
                         ['candidate']['median'], 70)
        self.assertEqual(len(observer['coverage']['candidate']['complete_routes']), 3)
        self.assertEqual(len(observer['coverage']['parent']['usable_clock_alignment']), 3)
        self.assertEqual(len(observer['coverage']['candidate']['active_media_at_submission']), 4)


if __name__ == '__main__':
    unittest.main()
