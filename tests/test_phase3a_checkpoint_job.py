from contextlib import nullcontext
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy

from benchmarks.phase3a_checkpoint_job import verify_picture_metadata
from hdr10plus_authoring import payload
from hdr10plus_bitstream import parse_payload


class FinalCheckpointAuditTests(unittest.TestCase):
    def test_metadata_recalculated_per_display_picture_rejects_valid_swapped_messages(self):
        dark = numpy.full((3, 2, 2), 5000, dtype=numpy.uint16)
        light = numpy.full((3, 2, 2), 25000, dtype=numpy.uint16)
        expected = [parse_payload(payload(frame)) for frame in (dark, light)]
        packets = [
            {b'pts': b'2000', b'duration': b'2000', b'pos': b'1', b'size': b'1'},
            {b'pts': b'0', b'duration': b'2000', b'pos': b'0', b'size': b'1'},
        ]
        video = {'width': 2, 'height': 2, 'time_base': '1/120000'}
        with tempfile.TemporaryDirectory() as temporary:
            artifact = Path(temporary)/'master.mp4'
            artifact.write_bytes(b'..')
            with (patch('hdr10plus_authoring.decoded_frames', side_effect=lambda *args: nullcontext(iter((dark, light)))),
                  patch('hdr10plus_bitstream.packet_records', side_effect=lambda *args: nullcontext(iter(packets))),
                  patch('hdr10plus_bitstream.length_size', return_value=4),
                  patch('hdr10plus_bitstream.sample_metadata', side_effect=lambda file, pos, *_: expected[pos])):
                verify_picture_metadata(artifact, video, 2)
                expected.reverse()
                with self.assertRaisesRegex(ValueError, 'decoded display picture 0'):
                    verify_picture_metadata(artifact, video, 2)


if __name__ == '__main__':
    unittest.main()
