from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from benchmarks.phase3a_quality_context import retained_binding
from benchmarks.phase3a_quality_join import joined_spans
from benchmarks.phase3a_segment_resume import canonical


class QualityJoinTests(unittest.TestCase):
    def test_repair_slots_preserve_absolute_and_delivery_positions(self):
        bounds = [(57694, 57814), (57814, 57821)]
        first, second = joined_spans((57694, 57821), bounds)
        self.assertEqual(first.binding['audio_sample_range'], [46155200, 46251200])
        self.assertEqual(second.binding['audio_sample_range'], [46251200, 46256800])
        self.assertEqual(second.binding['delivery_sample_range'], [96000, 101600])
        for invalid in (bounds[::-1], [(57694, 57813), (57814, 57821)],
                        [(57694, 57815), (57815, 57821)], bounds[:1]):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, 'two adjacent original checkpoint slots'):
                    joined_spans((57694, 57821), invalid)

    def test_retained_input_attestation_cannot_be_substituted(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            session_file = root / 'session.json'
            rejection = root / 'serial' / 'rejection.json'
            retained = root / 'serial' / 'video-001-retained' / 'candidate.mp4'
            retained.parent.mkdir(parents=True)
            attestation = retained.with_name('raster-0.sha256')
            digest = sha256(b'exact original picture').hexdigest()
            chain = sha256(bytes.fromhex(digest)).hexdigest()
            session = {'frame_rate': '60', 'spans': [{'frame_range': [57820, 57821]}]}
            session_file.write_text(json.dumps(session), 'utf8')
            binding = {'frame_range': [57820, 57821], 'raw_input_gate': True, 'exact_master': False,
                       'spec_sha256': sha256(canonical(session)).hexdigest()}
            quality = {'passed': False, 'encoder_input_hashes_checked': 1, 'encoder_input_hash_chain': chain}
            verification = {'raw_input_quality': quality, 'provider': 'indexed-camera',
                            'source_clock': {}, 'verified_source_pictures': 1}
            rejection.write_text(json.dumps({'binding': binding, 'verification': verification}), 'utf8')
            attestation.write_text(f'0, 0, 0, 1, 24883200, {digest}\n', 'ascii')
            self.assertEqual(retained_binding(session_file, rejection, retained)[-2:], ([digest], chain))
            attestation.write_text(f'0, 0, 0, 1, 24883200, {"0" * 64}\n', 'ascii')
            with self.assertRaisesRegex(ValueError, 'attestation changed'):
                retained_binding(session_file, rejection, retained)
