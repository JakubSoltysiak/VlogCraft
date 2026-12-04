import json
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from phase3b_late_gap import active_pairs, counter_windows, post_session_gap, select_gaps, unavailable_layer
from phase3b_incident_history import References, incident_details, observer_comparison
from phase3b_stall_evidence import NO_PTS, PICTURE_REASONS


class LateGapTests(unittest.TestCase):
    def test_post_session_summary_must_match_the_active_histogram(self):
        gap = dict(first_generation=1,last_generation=1,first_frame=10,last_frame=14,interval_ms=74.1,
                   ending_present_ms=4.2,misses_in_interval=[{'frame':14,'skips':3}])
        status = dict(late_present_summary=gap, timings={'playback_present_interval':{'max_ms':74.1}})
        self.assertIs(post_session_gap(status), gap)
        for edit in ({'interval_ms':75.0}, {'first_generation':0}, {'ending_present_ms':75.0},
                     {'misses_in_interval':[{'frame':19,'skips':1}]}):
            with self.assertRaises(ValueError):
                post_session_gap(dict(status, late_present_summary=dict(gap, **edit)))

    def test_missing_successor_uses_a_later_tick_from_the_same_decode_epoch(self):
        decoded = defaultdict(lambda: defaultdict(list))
        missing = dict(source=1, decoder=2, epoch=3, value=100, pts=96, detail=NO_PTS,
                       index=5, extra=PICTURE_REASONS.index('missing_successor'))
        data = decoded[2, 3]
        data['decode_visible'] = [dict(index=i, pts=p, qpc=i+5) for i,p in [(4,105), (6,100), (8,103)]]
        decoded[2, 4]['decode_visible'] = [dict(index=7, pts=101, qpc=12)]
        packet = dict(index=2, thread=10, qpc=4, pts=103, value=95, detail=800, extra=55)
        data['packet_begin'] = [packet]
        successor = unavailable_layer(missing, decoded, None, int)['next_published_successor']
        self.assertEqual((successor['pts'], successor['visible_ms']), (103,13))
        self.assertEqual(successor['unique_packet'], dict(pts=103,dts=95,position=800,bytes=55))
        data['packet_begin'].append(dict(packet,detail=900))
        self.assertIsNone(unavailable_layer(missing, decoded, None, int)['next_published_successor']['unique_packet'])

    def test_worker_samples_keep_counter_increments_in_their_original_window(self):
        baseline = dict(wall_seconds=29.3536, sequence_frame=1645, present_calls=1645, completed_frames=1641,
                        skipped_sequence_frames=2, source_wait_iterations=152, gpu_wait_iterations=0,
                        skipped_without_queue_wait=2)
        end = dict(baseline, wall_seconds=30.8039, sequence_frame=1732, present_calls=1682,
                   completed_frames=1680, skipped_sequence_frames=52, source_wait_iterations=480,
                   skipped_without_queue_wait=11)
        window, = counter_windows([baseline, end])
        self.assertEqual((window['frames'], window['skipped_sequence_frames'], window['source_wait_iterations']),
                         ([1645, 1732], 50, 328))
        with self.assertRaises(ValueError):
            counter_windows([baseline, dict(end, present_calls=1)])

    def test_paused_or_cross_generation_returns_cannot_be_a_playback_stall(self):
        def draw(serial, frame, gen, active, end):
            row = dict(value=serial, frame=frame, generation=gen, detail=active)
            return [dict(row,event='present_begin',qpc=end-1), dict(row,event='present_return',qpc=end)]
        draws = {i:draw(i,*v) for i,v in enumerate([(0,1,0,1),(1,1,1,1000),(2,1,1,1015),
                 (100,2,1,3000),(104,2,1,3100),(105,2,1,3115),(108,2,1,3160)],start=1)}
        choices = select_gaps(active_pairs(draws), 105, 108)
        self.assertEqual([r['frame'] for r in choices['longest_active']], [100,104])
        self.assertEqual([r['frame'] for r in choices['first_skipped']], [100,104])
        self.assertEqual([r['frame'] for r in choices['longest_in_requested_window']], [105,108])

    def test_surface_slices_wrappers_aliases_and_shader_views_are_independent(self):
        refs = References()
        def add(event, *, value=0, detail=0, array=100, slice_number=2, holder=10, decoder=7):
            refs.update(dict(event=event, holder=holder, texture=array, slice=slice_number,
                             value=value, detail=detail, decoder=decoder))

        add('decode_pool', value=35, detail=1)
        add('producer_ref')
        add('producer_ref', value=5, detail=2)
        add('source_selected')
        add('decode_receive_return', holder=11)
        add('slot_ref', value=44, holder=12, slice_number=3)
        add('view_acquire', value=2, slice_number=5)
        first, = refs.snapshot()
        self.assertEqual(first['array_slots'], 35)
        self.assertEqual((first['app_unique_slices'], first['avframe_wrappers'], first['avframe_alias_slots']), (2, 3, 2))
        self.assertEqual((first['cached_view_slices'], first['shader_resource_views']), (1, 2))
        self.assertFalse(refs.update(dict(event='query_complete', holder=0, texture=0, slice=-1)))
        self.assertEqual(refs.snapshot(), [first])
        add('slot_ref_release', value=44)
        add('producer_release')
        add('selected_release')
        add('decoder_ref_release', holder=11)
        last, = refs.snapshot()
        self.assertEqual((last['app_unique_slices'], last['shader_resource_views']), (0, 2))

    def test_incident_history_retains_each_lanes_first_failure_and_overlapping_waits(self):
        rows = []
        def add(event, qpc, **values):
            row = dict(index=len(rows), event=event, qpc=qpc, source=1, decoder=7, epoch=3, frame=10,
                       generation=2, thread=22, texture=0, slice=-1, holder=0, pts=NO_PTS, value=0, detail=0,
                       extra=0, request_frame=10, request_generation=2)
            row.update(values)
            rows.append(row)
            return row

        add('producer_open', 1, value=1, detail=15360)
        left = add('present_return', 10, value=12, frame=9)
        add('selection_begin', 11, pts=100, detail=1, extra=15360)
        add('source_selection', 12, value=100, pts=96, detail=NO_PTS,
            extra=PICTURE_REASONS.index('missing_successor'))
        add('source_state', 13, value=2, extra=1 | 2 | 8)
        add('decode_surface_begin', 14)
        add('selection_begin', 15, decoder=8, source=2, value=1, pts=200, detail=1, extra=15360)
        add('source_selection', 16, decoder=8, source=2, value=200, pts=NO_PTS, detail=NO_PTS,
            extra=PICTURE_REASONS.index('missing_floor'))
        add('source_state', 17, decoder=8, source=2, value=3, extra=1 | 2)
        add('device_span', 18, value=9, detail=15)
        add('decode_surface', 19, texture=101, slice=3)
        add('selection_begin', 20, pts=100, detail=1, extra=15360)
        add('source_selection', 21, value=100, pts=99, detail=103, extra=PICTURE_REASONS.index('live'))
        add('miss', 22, frame=12, value=2, detail=1)
        right = add('present_return', 23, value=13, frame=12)
        result = incident_details(rows, {'startup': (left, right)}, 1000)['startup']
        first, second = result['lanes']
        self.assertEqual(first['reasons'], {'missing_successor': 1, 'live': 1})
        self.assertEqual(first['first_unmet']['reason'], 'missing_successor')
        self.assertEqual(first['first_unmet']['stream_time_base'], [1, 15360])
        self.assertTrue(first['first_unmet']['decoding_another_epoch'])
        self.assertTrue(first['first_unmet']['rewind_prepared'])
        self.assertEqual(second['first_unmet']['reason'], 'missing_floor')
        self.assertIsNone(second['first_unmet']['stream_time_base'])
        spans = {s['stage']: (s['begin_ms'], s['return_ms']) for s in result['longest_overlapping_cpu_spans']}
        self.assertEqual(spans, {'shared_device_wait': (-1, 5), 'get_buffer2': (4, 9), 'shared_device_hold': (5, 8)})
        self.assertEqual(result['missed_pictures'], [dict(frame=12, lost=2, source_wait=True, gpu_slot_wait=False)])

    def test_observer_comparison_requires_same_runtime_and_instrumentation(self):
        with tempfile.TemporaryDirectory() as test_dir:
            recorded, control = (Path(test_dir) / mode for mode in ('record', 'control'))
            expected = dict(conditions={'ac': True}, host_sha256='host', worker_sha256='worker',
                            runtime_sha256={'avutil.dll': 'original'}, package_sha256='package',
                            browser_resource_sha256='browser', media_sha256=['fixture'],
                            options=['--seconds', '60'], surface_px=[958,539], etw=False,
                            playback=0, controls={'zero_owned_survivors': False})
            owner = {'Windows_job': True, 'remaining_owned_processes': 0, 'unrelated_processes_targeted': 0}
            for path, mode, skips in ((recorded, 'record', 20), (control, 'control', 5)):
                (path / 'playback').mkdir(parents=True)
                (path / 'supervisor').mkdir()
                (path / 'conditions.private.json').write_text(json.dumps(dict(expected, incident_mode=mode)),
                                                              encoding='utf-8')
                (path / 'playback/process-ownership.json').write_text(json.dumps(owner), encoding='utf-8')
                (path / 'supervisor/supervisor.json').write_text(json.dumps(dict(exit_code=0, process_ownership=owner)),
                                                               encoding='utf-8')
                (path / 'playback/native-playback.json').write_text(json.dumps(dict(
                    distinct_sequence_fps=59.5, measured_seconds=60.1, base={'skipped_sequence_frames': 1},
                    window_condition={'condition_held': True}, conditions={'samples': [{'ac_power': True}]},
                    physical_alignment={'actual_client_pixels': [0,0,958,539]}, reached_end=True, samples=2_880_000,
                    expected_samples=2_880_000, underruns=0,
                    last=dict(skipped_sequence_frames=skips, surface_width=958, surface_height=539,
                              picture_handoff=False, stall_recording=True, completed_sequence_frame=3599,
                              timings={'playback_present_interval': {'max_ms': 36}}))), encoding='utf-8')
            result = observer_comparison(recorded, control)
            self.assertEqual(result['record_minus_control']['skips'], 15)
            self.assertTrue(result['independently_verified_controls']['record']['zero_owned_survivors'])
            ownership = control / 'playback/process-ownership.json'
            ownership.write_text(json.dumps(dict(owner, remaining_owned_processes=1)), encoding='utf-8')
            with self.assertRaises(ValueError):
                observer_comparison(recorded, control)
            ownership.write_text(json.dumps(owner), encoding='utf-8')
            receipt = control / 'conditions.private.json'
            for change in ({'etw': True}, {'runtime_sha256': {'avutil.dll': 'changed'}}):
                receipt.write_text(json.dumps(dict(expected, incident_mode='control', **change)), encoding='utf-8')
                with self.assertRaises(ValueError):
                    observer_comparison(recorded, control)
