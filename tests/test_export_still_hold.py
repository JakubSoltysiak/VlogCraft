from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

from export_raster_options import prepare_still_command
import hdr_render
import checkpoint_export
from test_hdr_color import project
from test_hdr_editing import asset


class FinalStillRasterTests(unittest.TestCase):
    def test_original_checkpoint_tail_matches_entire_managed_scene_with_static_and_animated_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/'tail.png'
            y, x = np.indices((19, 31))
            Image.fromarray(np.stack((x*4, y*8, (x+y)*3), axis=-1).astype('uint8')).save(path)
            state = project([asset(path)])
            state['output']['fps'] = 60
            clip = state['tracks'][0]['clips'][0]
            clip.update(end=.5, rotation=18, mask='ellipse')
            slot = checkpoint_export.Slot(0, 30, 25, 30)
            for opacity_keys in ([], [{'time': 0, 'value': .3, 'mode': 'linear'},
                                      {'time': .5, 'value': 1, 'mode': 'linear'}]):
                clip['keys'] = {'opacity': opacity_keys}
                with patch.object(checkpoint_export, 'constant_still_clip', return_value=None):
                    reference = checkpoint_export.raster_command(state, slot, root, None)
                    expected = subprocess.check_output(reference, stderr=subprocess.PIPE)
                command = checkpoint_export.raster_command(state, slot, root, None)
                graph = Path(command[command.index('-/filter_complex')+1]).read_text('utf8')
                self.assertEqual('trim=end_frame=1,loop=loop=4' in graph, not opacity_keys)
                self.assertEqual(subprocess.check_output(command, stderr=subprocess.PIPE), expected)

    def test_constant_alpha_and_geometry_hold_exact_quantized_picture(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root/"photo.png"
            y, x = np.indices((37, 51))
            Image.fromarray(np.stack((2*x, 5*y, x+y, (x*y)%255), axis=-1).astype("uint8")).save(path)
            state = project([asset(path)])
            still = state["tracks"][0]["clips"][0]
            still.update(end=.25, opacity=.73, scale=.91, mask="ellipse", rotation=18)
            def raw(command):
                tail = ["-c:v","rawvideo","-threads:v","1","-f","rawvideo","-"]
                return subprocess.run(command[:command.index("-c:v")]+tail, check=True, capture_output=True).stdout
            command = hdr_render.command(state, 0, .25, root/"test.mov", root)
            fast = prepare_still_command(command, state, 0, .25, root)
            self.assertNotEqual(command, fast)
            self.assertEqual(raw(command), raw(fast))
            for change in ({"fadeOut":.125}, {"fadeOut":0,"keys":{"opacity":[{"time":0,"value":.4}]}}):
                still.update(change)
                self.assertIs(prepare_still_command(command, state, 0, .25, root), command)
