import sys
import unittest
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))

from phase3b_ordinary_evidence import SchedulerIndex, picture_timing, report
from phase3b_stall_evidence import NO_PTS


def event(name, qpc, **fields):
    return {"event": name, "qpc": qpc, "index": qpc, "thread": 10, "frame": -1, "generation": -1,
            "source": -1, "decoder": -1, "epoch": -1, "pts": NO_PTS, "value": 0, "detail": 0,
            "extra": 0, "texture": 0, "slice": -1, **fields}


class OrdinaryEvidenceTests(unittest.TestCase):
    def test_picture_packet_retirement_and_dma_are_distinct(self):
        index = SchedulerIndex()
        index.contexts["video"].add(("device", 7))
        index.adapters["device"].add("adapter")
        index.nodes["adapter", 7].add(("OTHER", "Video Codec Engine"))
        packet = ("video", "18", "packet")
        index.calls[22].extend([("DecoderBeginFrame", 102, 103, None), ("DecoderEndFrame", 104, 106, None)])
        index.work_by_thread[22].append((105, packet))
        index.stops[packet].append((150, "0", "false", "false"))
        dma = "dma", "9", "18"
        index.dma[packet[:2]].append((130, dma))
        index.dma_stops[dma].append((137, "false"))
        timeline = defaultdict(list)
        for name, stamp in (("packet_begin", 100), ("decode_surface", 101), ("packet_return", 107),
                            ("decode_output", 140), ("decode_visible", 141)):
            timeline[name].append(event(name, stamp, thread=22, pts=0, texture=1, slice=2))
        events = {(3, 5): timeline}
        timing = picture_timing(events, index, (3, 5), 0, lambda qpc: qpc - 100)
        packet_record, = timing["same_thread_video_packets_in_decoder_end_frame"]
        self.assertEqual((packet_record["residence_ms"], packet_record["dma_span_ms"]), (45, 7))
        timeline["decode_output"][0]["slice"] = 3
        self.assertNotIn("video_calls", picture_timing(events, index, (3, 5), 0, lambda qpc: qpc))

    def test_call_return_is_not_a_display_observation(self):
        rows = [event("producer_open", 200, source=1, decoder=4, epoch=0, pts=0, value=1, detail=15360),
                event("prime_rewind", 1_480_000, frame=90, generation=2, source=1, decoder=4, epoch=1, pts=0),
                event("request", 1_500_000, frame=90, generation=2, value=1_500_000),
                event("source_selection", 1_500_001, frame=90, generation=2, source=1, decoder=4, epoch=1,
                      pts=0, value=0, detail=NO_PTS, extra=2),
                event("selection_end", 1_500_002, frame=90, generation=2, value=0),
                event("draw_begin", 1_519_000, frame=91, generation=2, value=21),
                event("present_return", 1_519_900, frame=91, generation=2, value=21, detail=51)]
        cuts = report({"qpc_hz": 1_000_000}, rows, SchedulerIndex(), frames=120)["cuts"]
        cut, = cuts
        self.assertEqual(cut["frame"], 90)
        self.assertFalse(cut["source_ready_before_deadline"])
        self.assertEqual(cut["layers"][0]["selection_attempts"][0]["reason"], "missing_successor")
        first = cut["first_submission_at_or_after_cut"]
        self.assertEqual((first["frame"], first["dxgi_present_id"]), (91, 51))
        self.assertNotIn("display", first)
        rows.append(event("present_displayed", 1_527_000, pts=1_525_000, value=51, detail=19, extra=19))
        observed = report({"qpc_hz": 1_000_000}, rows, SchedulerIndex(), frames=120)["cuts"][0]
        self.assertEqual(observed["first_submission_at_or_after_cut"]["display"]["sync_sample_ms"], 25)

    def test_present_block_can_precede_any_request_for_the_cut(self):
        rows = [event("request", 1_484_000, frame=89, generation=2, value=1_484_000),
                event("draw_begin", 1_490_000, frame=89, generation=2, value=20),
                event("present_begin", 1_499_000, frame=89, generation=2, value=20),
                event("present_return", 1_518_000, frame=89, generation=2, value=20, detail=50),
                event("request", 1_519_000, frame=91, generation=2, value=1_519_000),
                event("draw_begin", 1_519_100, frame=91, generation=2, value=21)]
        cut, = report({"qpc_hz": 1_000_000}, rows, SchedulerIndex(), frames=120)["cuts"]
        self.assertEqual(cut["request_ms"], [])
        self.assertIsNone(cut["source_ready_before_deadline"])
        self.assertEqual(cut["renderer_at_deadline"], {"phase": "inside_present", "frame": 89,
                                                       "begin_ms": -1, "return_ms": 18})


if __name__ == "__main__":
    unittest.main()
