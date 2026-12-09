"""Transparent coverage outside an animated legacy SDR layer is defined every frame."""
from pathlib import Path
import subprocess
import tempfile
import unittest

import numpy as np
import video_effects


def coverage():
    clip = {'position': 0, 'start': 0, 'speed': 1,
            'keys': {'rotation': [{'time': 0, 'value': -45, 'mode': 'linear'},
                                  {'time': 1, 'value': 45, 'mode': 'linear'}]}}
    height, width = 32, 96
    with tempfile.TemporaryDirectory() as scratch:
        filters = video_effects.filters(clip, 0, 1, Path(scratch))
        raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-filter_threads', '1',
            '-f', 'lavfi', '-i', 'color=white:s=96x32:r=24:d=1',
            '-vf', 'null'+filters, '-c:v', 'rawvideo', '-threads', '1',
            '-pix_fmt', 'rgba', '-f', 'rawvideo', '-'])
    side = int(np.ceil(np.hypot(width, height)/2))*2
    frames = np.frombuffer(raw, np.uint8).reshape(24, side, side, 4)
    y, x = np.indices((side, side), dtype=float) - (side-1)/2
    bad, covered = 0, 0
    for i, rgba in enumerate(frames):
        angle = np.deg2rad(-45+90*i/24)
        u = np.abs(x*np.cos(angle)+y*np.sin(angle))
        v = np.abs(y*np.cos(angle)-x*np.sin(angle))
        # Two-pixel margin excludes the filter's bilinear edge kernel.
        outside = (u>width/2+2)|(v>height/2+2)
        inside = (u<width/2-2)&(v<height/2-2)
        bad += int(np.count_nonzero(rgba[:,:,3][outside]))
        covered += int(np.count_nonzero(rgba[:,:,3][inside] != 255))
    return {'uncovered_nonzero_alpha': bad, 'covered_nonopaque': covered}


class RotationCoverageTests(unittest.TestCase):
    def test_animated_rotation_coverage(self):
        self.assertEqual(coverage(), {'uncovered_nonzero_alpha':0, 'covered_nonopaque':0})
