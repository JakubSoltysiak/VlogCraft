from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import captions
import timing


class CaptionInterchangeTests(unittest.TestCase):
    def test_roundtrip_every_supported_rate(self):
        for rate in timing.RATES:
            for fmt in ('srt', 'vtt'):
                rows = [(0, 1), (1, 2), (7, 9), (309, 370), (108044, 108095)]
                words = "Żółć & <dosłownie> 100% ' \"\nSecond line --> &amp;"
                clips = [dict(position=float(a/rate), end=float((b-a)/rate), text=words) for a,b in rows]
                data = captions.serialize(clips[::-1], rate, fmt)
                cues = captions.parse(b'\xef\xbb\xbf'+data.replace(b'\n',b'\r\n'), fmt, rate)
                self.assertEqual([(c['first'],c['last'],c['text']) for c in cues],
                                 [(a,b,words) for a,b in rows])
                for a,b in rows:
                    for frame in (a,b):
                        ms = timing.nearest(Fraction(frame*1000)/rate)
                        self.assertLessEqual(abs(ms-Fraction(frame*1000)/rate),Fraction(1,2))

    def test_parse_whole_file_and_identify_bad_cue(self):
        head=b'WEBVTT\n\nidentifier\n00:00.000 --> 00:01.000\nGood\n\n'
        for bad, reason in [(b'00:02.000 --> 00:01.000\nX','follow'),
                            (b'00:02.000 --> 00:02.001\nX','zero frames'),
                            (b'00:02.000 --> 00:02.123 align:start\nX','settings'),
                            (b'00:02.000 --> 00:04.000\n<v Peter>Text','Markup'),
                            (b'STYLE\n::cue {}','styling'),
                            (b'00:72.000 --> 00:74.000\nx','Expected')]:
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'Cue 2, line 7: .*'+reason):
                captions.parse(head+bad,'vtt',30)
        with self.assertRaisesRegex(ValueError,'Overlapping cues at frame 15'):
            captions.parse(head+b'00:00.500 --> 00:02.000\nOverlap','vtt',30)
        with self.assertRaisesRegex(ValueError,'UTF-8'):
            captions.parse(b'\xff','srt',30)

    def test_text_validation_without_truncation(self):
        text = 'ą'*251
        self.assertEqual(captions.text_value(text,True),text)
        for text in ['x'*4097,'one\n \ntwo','\x00','\ud800']:
            with self.assertRaises(ValueError):
                captions.text_value(text,True)

    def test_failed_or_protected_write_keeps_previous_file(self):
        with TemporaryDirectory() as root:
            path=Path(root)/'captions.srt'
            path.write_bytes(b'old')
            with self.assertRaisesRegex(ValueError,'separate'):
                captions.publish(path,'srt',b'new',[path])
            with patch('project_store.os.replace',side_effect=OSError('busy')), self.assertRaises(OSError):
                captions.publish(path,'srt',b'new',[])
            self.assertEqual(path.read_bytes(),b'old')
            self.assertEqual(list(path.parent.iterdir()),[path])
            captions.publish(path,'srt',b'new',[])
            self.assertEqual(path.read_bytes(),b'new')
