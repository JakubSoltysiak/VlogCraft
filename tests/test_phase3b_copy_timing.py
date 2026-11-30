import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from phase3b_copy_timing import matching_packet, packet_events


class PictureCopyTimingTests(unittest.TestCase):
    def test_matching_requires_fence_object_context_point_and_one_stop(self):
        events = {
            "signal_call_begin": {"thread": 42, "qpc": 1000},
            "signal_call_return": {"value": 12, "qpc": 1300},
            "copy_pending": {"value": 12, "qpc": 1400},
            "copy_ready": {"qpc": 2000},
        }

        def row(event, qpc, pid, thread, fields):
            prefix = f"#   5 # {qpc:#x} # 0 # 0"
            return prefix, f"Microsoft-Windows-DxgKrnl/{event}, 0, worker ({pid}), {thread}, 5, , , , , {fields}"

        def parse(rows):
            return packet_events((line for pair in rows for line in pair), 123)

        lines = [
            row("SignalSynchronizationObjectFromGpu/win:Info", 1100, 123, 42,
                '"ContextCount : 1", "ObjectCount : 1", "hContext : [0xd]", "ObjectArray : [0xf]", "MonitoredFenceValue : [12]"'),
            row("QueuePacket/win:Start", 1102, 123, 87,
                '"hContext : 0xd", "SubmitSequence : 88", "pQueuePacket : 0x1", "hSyncObject : 0xf", "FenceValue : 12"'),
            row("QueuePacket/win:Start", 1103, 123, 42,
                '"hContext : 0xd", "SubmitSequence : 89", "pQueuePacket : 0x2", "hSyncObject : 0xa", "FenceValue : 12"'),
            row("QueuePacket/win:Stop", 1700, 0, 0,
                '"hContext : 0xd", "SubmitSequence : 88", "pQueuePacket : 0x1"'),
        ]
        packets = parse(lines)
        self.assertEqual(matching_packet(events, packets, 10_000_000, None), (1100, 1102, 1700))
        inferred = parse(lines[1:])
        self.assertIsNone(matching_packet(events, inferred, 10_000_000, None))
        self.assertEqual(matching_packet(events, inferred, 10_000_000, ("0xd", "0xf")), (None, 1102, 1700))
        ambiguous = parse(lines + [lines[-1]])
        self.assertIsNone(matching_packet(events, ambiguous, 10_000_000, None))


if __name__ == "__main__":
    unittest.main()
