import sys
import unittest
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'benchmarks'))
from phase3b_late_gap import active_pairs, counter_windows, post_session_gap, select_gaps, unavailable_layer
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
