import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks"))
from phase3b_broadcast_fences import BroadcastIndex


class BroadcastFenceTests(unittest.TestCase):
    def setUp(self):
        self.events = {name: {"qpc": qpc, "thread": 7, "value": 55} for name, qpc in
                       (("signal_call_begin", 90), ("signal_call_return", 105), ("copy_pending", 110))}
        self.index = BroadcastIndex()
        self.api = {"ContextCount": "3", "hContext": "[0xa : 0xb : 0xc]", "Flags": "0", "ObjectCount": "1",
                    "ObjectArray": "[0xef]", "MonitoredFenceValue": "[55]"}
        self.index.consume(100, "SignalSynchronizationObjectFromGpu/win:Info", 2, 7, self.api, 2)
        for i in range(2):
            # Kernel context addresses differ from API context handles. Only two
            # broadcast contexts emitted a packet. System threads retire both.
            self.packet(i, start=95+i, stop=130+i)

    def packet(self, i, start, stop, obj="0xef", tid=7):
        fields = {"hContext": str(i+40), "SubmitSequence": "9", "pQueuePacket": str(i+100),
                  "ObjectCount": "1", "Flags": "0", "ObjectArray": f"[{obj}]", "FenceValue": "[55]"}
        self.index.consume(start, "QueuePacket/win:Start", 2, tid, fields, 2)
        fields.update(PacketType="5", bPreempted="false", bTimeouted="false")
        self.index.consume(stop, "QueuePacket/win:Stop", 0, 0, fields, 2)

    def test_exact_fanout(self):
        self.packet(3, 98, 115, obj="0xfe")
        self.packet(4, 97, 116, tid=1)
        count, packets = self.index.match(self.events)
        self.assertEqual((count, [(a,b) for a,b,_ in packets]), (3, [(95,130), (96,131)]))

    def test_missing_ambiguous_or_aborted_stop(self):
        for stop in ([], [(1,"5","false","false")], [(130,"5","true","false")],
                     [(130,"5","false","true")], [(130,"4","false","false")], [(130,"5","false","false")]*2):
            self.index.stops["40","9","100"] = stop
            self.assertIsNone(self.index.match(self.events))

    def test_second_same_point_or_start_outside_call_fails(self):
        self.packet(4, 80, 120)
        self.assertIsNone(self.index.match(self.events))
        self.setUp()
        self.index.consume(101, "SignalSynchronizationObjectFromGpu/win:Info", 2, 7, self.api, 2)
        self.assertIsNone(self.index.match(self.events))

    def test_context_metadata_must_be_unambiguous(self):
        self.index.consume(1, "Context/win:Start", 2, 7, {"hContext":"40","hDevice":"d","NodeOrdinal":"1"}, 2)
        self.index.consume(2, "Device/win:Start", 2, 7, {"hDevice":"d","pDxgAdapter":"a"}, 2)
        self.index.consume(3, "NodeMetadata/win:Info", 0, 0, {"pDxgAdapter":"a","NodeOrdinal":"1","EngineType":"2"}, 2)
        self.assertEqual(self.index.node("40"), {"node":1, "engine_type":"2"})
        self.index.consume(3, "HwQueue/win:Start", 2, 7, {"ParentDxgHwQueue":"queue","hContext":"40"}, 2)
        self.assertEqual(self.index.node("queue"), {"node":1, "engine_type":"2"})
        self.index.consume(4, "Context/win:Start", 3, 9, {"hContext":"40","hDevice":"other","NodeOrdinal":"2"}, 2)
        self.assertEqual(self.index.node("40"), {})

    def test_prior_work_requires_matching_context_sequence_and_complete_dma(self):
        work = {"hContext":"40", "SubmitSequence":"7", "pQueuePacket":"ptr",
                "PacketType":"0", "ProgressFenceValue":"18"}
        self.index.consume(84, "QueuePacket/win:Start", 2, 8, work, 2)
        dma = {"hQueuePacketContext":"40", "hContext":"hw", "ulQueueSubmitSequence":"7", "uliSubmissionId":"13"}
        self.index.consume(98, "DmaPacket/win:Start", 0, 0, dma, 2)
        self.index.consume(114, "DmaPacket/win:Stop", 0, 0, dict(dma, uliCompletionId="13", bPreempted="false"), 2)
        self.index.consume(115, "QueuePacket/win:Stop", 4, 0, dict(work, bTimeouted="false", bPreempted="false"), 2)
        result = self.index.predecessors(95, ("40","9","100"), int)
        self.assertEqual(result["observed_outstanding_prior_work"], 1)
        self.assertEqual(result["last_retired_prior_work"]["dma_stop_ms"], 114)
        self.assertEqual(self.index.predecessors(95, ("41","9","101"), int)["observed_outstanding_prior_work"], 0)
