import json
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from phase3b_late_gap import active_pairs, counter_windows, post_session_gap, report, select_gaps, unavailable_layer
from phase3b_incident_history import (References, decoder_packet_sends, earlier_video_packet_evidence,
                                      incident_details, observer_comparison)
from phase3b_ordinary_evidence import SchedulerIndex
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

    def test_longest_overlapping_decoder_hold_joins_its_send_without_a_presented_picture(self):
        rows = []
        def add(event, qpc, **values):
            row = dict(index=len(rows), event=event, qpc=qpc, source=-1, decoder=-1, epoch=-1, frame=-1,
                       generation=2, thread=4, texture=0, slice=-1, pts=NO_PTS, value=0, detail=0, extra=0,
                       request_generation=2)
            row.update(values)
            rows.append(row)
            return row

        old_decode = dict(source=2, decoder=7, epoch=1, thread=7)
        decode = dict(source=1, decoder=8, epoch=2, thread=8)
        packet = dict(pts=4096, value=3800, detail=2000, extra=100)
        add('packet_begin', 2, **old_decode, **packet)
        add('draw_begin', 28, frame=8, value=12)
        add('present_begin', 29, frame=8, value=12, detail=1)
        add('present_return', 30, frame=8, value=12, extra=1)
        add('device_span', 34, value=3, detail=4, **old_decode)
        add('packet_return', 35, **old_decode, **packet)
        add('packet_begin', 36, **decode, **packet)
        add('device_span', 55, value=37, detail=38, **decode)
        returned = add('packet_return', 57, **decode, **packet)
        add('draw_begin', 58, frame=25, value=13)
        add('present_begin', 59, frame=25, value=13, detail=1)
        add('present_return', 60, frame=25, value=13, extra=1)
        etw = SchedulerIndex()
        etw.calls[7].append(('GetDecoderBuffer', 5, 33, '0'))
        etw.calls[8].extend([('GetDecoderBuffer', 39, 49, '6'), ('ReleaseDecoderBuffer', 46, 51, '0'),
                             ('DecoderEndFrame', 53, 54, None), ('DecoderBeginFrame', 34, 39, None)])
        etw.contexts['context'].add(('device', 7))
        etw.adapters['device'].add('adapter')
        etw.nodes['adapter', 7].add(('0x00000002', 'Video Codec Engine'))
        key = ('context', '18', 'packet')
        etw.work_by_thread[8].append((53, key))
        etw.stops[key] = [(71, '0', 'false', 'false')]
        reduced = report({'qpc_hz':1000}, rows, etw, 1645, 1732, earlier_video_packets=True)['longest_active']
        self.assertEqual(reduced['longest_device_hold']['source'], 1)
        attr = reduced['longest_decoder_hold_attribution']
        self.assertEqual((attr['decoder'], attr['hold_ms'], attr['packet_send']['pts']), (8,17,4096))
        self.assertEqual(attr['hold_outside_observed_api_ms'], 4)
        self.assertEqual([span['api'] for span in attr['d3d11_video_api']['spans']],
                         ['GetDecoderBuffer','ReleaseDecoderBuffer','DecoderEndFrame'])
        sched = attr['same_thread_video_scheduler_packets']
        self.assertEqual((sched['count'], sched['retired'], sched['dma_observed']), (1,1,0))
        self.assertEqual(sched['packets'][0]['residence_ms'], 18)
        self.assertEqual(attr['same_thread_video_scheduler_packets_in_decoder_end_frame'], sched)
        earlier = attr['earlier_video_packets']
        self.assertEqual((earlier['call_begin_qpc'], earlier['call_return_qpc']), (39,49))
        self.assertEqual([lane['source'] for lane in earlier['lanes']], [1,2])
        returned['detail'] += 1
        unbound = report({'qpc_hz':1000}, rows, etw, 1645, 1732)['longest_active']['longest_decoder_hold_attribution']
        self.assertEqual(unbound['observation'], 'no_unique_containing_packet_send')
        self.assertEqual(unbound['hold_outside_observed_api_ms'], 17)
        self.assertIsNone(unbound['same_thread_video_scheduler_packets'])

    def test_earlier_packets_preserve_qpc_order_and_sender_epoch(self):
        rows = []
        def send(thread, source, epoch, generation, begin, end):
            fields = dict(thread=thread, source=source, decoder=source+8, epoch=epoch, request_generation=generation,
                          pts=256, value=128, detail=1024, extra=64)
            rows.extend([dict(fields, event='packet_begin', qpc=begin), dict(fields, event='packet_return', qpc=end)])

        send(7, 0, 0, 1, 1, 3)
        send(7, 0, 1, 2, 8, 24)
        send(8, 1, 4, 2, 5, 14)
        send(9, 2, 3, 2, 8, 11)
        send(9, 2, 4, 2, 12, 19)
        etw = SchedulerIndex()
        etw.contexts['context'].add(('device', 7))
        etw.adapters['device'].add('adapter')
        etw.nodes['adapter', 7].add(('0x00000002', 'Video Codec Engine'))
        for tid, seq, enqueue, retire in ((7, 1, 2, 31), (7, 2, 9, 15), (7, 3, 10, 14),
                                         (8, 4, 7, None), (8, 5, 8, 9), (8, 6, 9, 10), (9, 7, 9, 21)):
            key = ('context', str(seq), str(seq))
            etw.work_by_thread[tid].append((enqueue, key))
            if retire is not None:
                etw.stops[key] = [(retire, '0', 'false', 'false')]
        sends = decoder_packet_sends(sorted(rows, key=lambda row: row['qpc']))
        hold = dict(thread=7, request_generation=2)
        evidence = earlier_video_packet_evidence(etw, sends, hold, (10,20), 8, 1_000_000_000)
        self.assertEqual((evidence['observed_outstanding_at_entry'], evidence['observed_outstanding_through_return']), (2,1))
        self.assertEqual(evidence['ambiguous_sender_threads'], [9])
        self.assertEqual(evidence['unresolved_before_entry_count'], 1)
        hold_lane, peer = evidence['lanes']
        older, current = hold_lane['outstanding_at_entry']
        self.assertEqual((older['submit_sequence'], older['sender']['decoder_epoch']), (1,0))
        self.assertFalse(older['observed_sender_matches_incident'])
        self.assertTrue(current['observed_sender_matches_incident'])
        self.assertEqual(current['retire_qpc'], 15)
        self.assertEqual(hold_lane['submitted_during_call'][0]['submit_sequence'], 3)
        self.assertEqual((peer['latest_prior_retirement']['retire_qpc'], peer['retirements_at_entry_order_unknown']), (9,1))
        self.assertEqual(peer['unresolved_before_entry'][0]['submit_sequence'], 4)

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
