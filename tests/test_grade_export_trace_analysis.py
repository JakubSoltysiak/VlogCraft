from copy import deepcopy
import json
import unittest

from benchmarks.grade_export_trace_analysis import analyze


ORIGIN = 10_000_000_000


def captures():
    events = []

    def mark(name, offset, stage=None, **fields):
        events.append(dict(event=name, ns=ORIGIN + offset, stage=stage,
                           segment=1 if stage else None, **fields))

    for name, offset in {
        'request_received': 10, 'precheck_begin': 12, 'snapshot_copy_begin': 14, 'snapshot_copy_end': 20,
        'admission_begin': 22, 'admitted': 23, 'receipt_start_begin': 25, 'receipt_id_allocated': 27,
        'frozen_snapshot_encode_begin': 31, 'frozen_snapshot_encode_end': 35,
        'initial_project_write_begin': 37, 'initial_project_write_end': 47,
        'initial_status_write_begin': 49, 'initial_status_write_end': 59, 'receipt_start_end': 61,
        'worker_start_call': 62, 'worker_enter': 64, 'scratch_registration_begin': 65,
        'worker_start_return': 66, 'remember_export_folder_begin': 67, 'scratch_registration_end': 77,
        'remember_export_folder_end': 106, 'request_returned': 109,
    }.items():
        mark(name, offset)

    stages = (('video', 80, 120), ('audio', 125, 145), ('segment-mux', 150, 175), ('final-mux', 195, 229))
    for pid, (stage, start, end) in enumerate(stages, start=4):
        for name, offset in {'stage_enter': start, 'command_prepare_begin': start + 2,
                             'command_ready': start + 6, 'owned_launch_begin': start + 8,
                             'create_process_call': start + 10}.items():
            mark(name, offset, stage)
        mark('create_process_return', start + 12, stage, child_pid=pid)
        mark('owned_launch_return', start + 14, stage, child_pid=pid)
        mark('child_wait_return', end, stage, child_pid=pid, code=0)
        if stage != 'audio':
            mark('first_observed_positive_progress', end - 2, stage, child_pid=pid, frame=3, out_time_us=4_000)
        if stage in ('video', 'audio'):
            mark('child_exit_signal_observed', end - 4, stage, child_pid=pid)
        if stage == 'final-mux':
            mark('child_exit_signal_observed', end + 5, stage, child_pid=pid)

    mark('final_mux_setup_begin', 185, 'segment-mux')
    for name, offset in {
        'staged_file_complete': 232, 'publication_proof_begin': 237, 'publication_proof_end': 243,
        'publication_intent_write_begin': 245, 'publication_intent_write_end': 249,
        'atomic_publish_begin': 252, 'atomic_publish_end': 256,
        'scratch_cleanup_begin': 260, 'scratch_cleanup_end': 267,
    }.items():
        mark(name, offset, 'final-mux')
    mark('terminal_status_begin', 272, 'final-mux', state='done')
    mark('status_write_begin', 275, 'final-mux', state='done')
    mark('status_write_end', 282, 'final-mux', state='done')
    mark('terminal_status_return', 284, 'final-mux', state='done')
    mark('private/unknown/path', 285, 'final-mux', private_field='sensitive')
    events[0]['destination'] = 'private/delivery.mp4'
    document = {
        'schema_version': 1, 'host_pid': 1, 'platform': 'win32', 'python': '3.13.8',
        'clock': 'time.perf_counter_ns',
        'clock_info': {'implementation': 'QueryPerformanceCounter()', 'monotonic': True, 'adjustable': False},
        'traces': [{'job_id': 'test-job', 'truncated': False, 'events': events}],
    }
    client = {'host_pid': 1, 'job_id': 'test-job',
              'client': {'submit_ns': ORIGIN, 'observed_ns': ORIGIN + 283, 'accepted_ms': .000111}}
    return document, client


class GradeExportTraceAnalysisTests(unittest.TestCase):
    def test_exact_nonoverlapping_waterfall_excludes_side_timings(self):
        report = analyze(*captures())
        self.assertEqual(report['post_to_durable_ns'], 282)
        self.assertEqual(report['post_to_observed_ns'], 283)
        self.assertEqual(report['durable_to_observed_ns'], 1)
        self.assertEqual(report['assigned_ns'] + report['unassigned_ns'], 282)
        self.assertEqual(report['unassigned_ns'], 22)
        self.assertEqual(report['closure_error_ns'], 0)
        waterfall = report['waterfall']
        self.assertEqual([row['end_ns'] for row in waterfall[:-1]],
                         [row['start_ns'] for row in waterfall[1:]])
        self.assertEqual(waterfall[-1]['step'], 'terminal_status_write')
        self.assertEqual(report['inclusive']['initial_receipt_ns'], 36)
        self.assertEqual(report['inclusive']['remember_export_folder_ns'], 39)
        self.assertEqual(report['inclusive']['remember_folder_worker_overlap_ns'], 39)
        self.assertEqual(report['inclusive']['request_worker_overlap_ns'], 45)
        self.assertEqual(report['inclusive']['worker_enter_relative_to_thread_start_return_ns'], -2)
        self.assertEqual(report['inclusive']['post_to_staged_file_complete_ns'], 232)
        self.assertEqual(report['inclusive']['post_to_final_mux_create_return_ns'], 207)

    def test_child_observation_order_and_missing_optional_events(self):
        report = analyze(*captures())
        stages = report['stages']
        self.assertEqual([stage['stage_to_host_wait_ns'] for stage in stages.values()], [40, 20, 25, 34])
        self.assertEqual([stage['windows_create_process_ns'] for stage in stages.values()], [2] * 4)
        self.assertEqual(stages['video']['command_preparation_ns'], 4)
        self.assertEqual(stages['video']['first_observed_positive_progress']['from_create_return_ns'], 26)
        self.assertEqual(stages['video']['child_exit_signal_observed']['relative_to_host_wait_return_ns'], -4)
        self.assertEqual(stages['final-mux']['child_exit_signal_observed']['relative_to_host_wait_return_ns'], 5)
        self.assertIsNone(stages['audio']['first_observed_positive_progress'])
        self.assertIsNone(stages['segment-mux']['child_exit_signal_observed'])
        terminal = report['timeline'][-2:]
        self.assertEqual([row['event'] for row in terminal], ['client_done_observed', 'terminal_status_return'])
        self.assertNotIn('private/', json.dumps(report))

    def test_rejects_mismatched_truncated_incomplete_or_overlapping_captures(self):
        document, client = captures()
        with self.assertRaisesRegex(ValueError, 'host PID'):
            analyze(document, dict(client, host_pid=2))
        with self.assertRaisesRegex(ValueError, 'QPC'):
            analyze(dict(document, platform='linux'), client)
        altered = deepcopy(document)
        altered['traces'][0]['truncated'] = True
        with self.assertRaisesRegex(ValueError, 'truncated'):
            analyze(altered, client)
        for missing in ('command_ready', 'status_write_end'):
            with self.subTest(missing=missing):
                altered = deepcopy(document)
                events = altered['traces'][0]['events']
                events[:] = [event for event in events if event['event'] != missing]
                with self.assertRaisesRegex(ValueError, missing):
                    analyze(altered, client)
        altered = deepcopy(document)
        event = next(e for e in altered['traces'][0]['events'] if e['event'] == 'stage_enter' and e['stage'] == 'audio')
        event['ns'] = ORIGIN + 119
        with self.assertRaisesRegex(ValueError, 'Overlapping'):
            analyze(altered, client)
