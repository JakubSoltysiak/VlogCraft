"""Source-picture and alpha contracts for practical managed rendering."""
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import numpy as np
import hdr_layers
import managed_grade
import server
from test_hdr_color import project, source
from test_managed_rgb_render import CURVES, composed, grade, lut_choice, raw_grade, embedded_cube
from test_managed_grade_render import unpack_float


class PracticalRenderTests(unittest.TestCase):
    def test_exact_rectangular_support_and_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            portrait=source(root,'subject',900,width=48,height=72,ramp=True)
            base=source(root,'base',80)
            state=project([portrait,base])
            c=state['tracks'][0]['clips'][0]
            c.update(managedGrade=grade(rgb=CURVES),opacity=.65,position=1/24,start=1/24,end=.375,fadeIn=.125)
            title=server.default_title(0);title.update(text='I',end=.5,fontScale=.09)
            state['tracks'].insert(0,dict(id='text',type='video',volume=1,clips=[title]))
            for working in (True,False):
                with patch.object(hdr_layers,'creative_region',return_value=None):
                    old=composed(state,root,'baseline',0,12,working=working)
                actual=composed(state,root,'candidate',0,12,working=working)
                np.testing.assert_array_equal(actual,old)
            self.assertIsNone(hdr_layers.creative_region(c,None,(128,72),(48,72),True,False,False))
            self.assertIsNone(hdr_layers.creative_region(c,None,(128,72),(48,72),False,True,False))

    def test_unit_coverage_camera_matches_original_alpha_compositor_across_cuts(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            portrait=source(root,'subject',900,width=48,height=72,ramp=True)
            base=source(root,'base',80)
            state=project([portrait,base])
            c=state['tracks'][0]['clips'][0]
            c.update(managedGrade=grade(rgb=CURVES),opacity=1,position=2/24,start=1/24,end=9/24)
            for working in (True,False):
                with patch.object(hdr_layers,'creative_region',return_value=None):
                    original=composed(state,root,'baseline',0,12,working=working)
                actual=composed(state,root,'candidate',0,12,working=working)
                np.testing.assert_array_equal(actual,original)

    def test_tiled_general_grid_matches_original_precision_at_edges(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            ident,lib,table=embedded_cube(lambda r,g,b: (r, .875 if (round(r*7)+round(b*7))%2 else -.5,
                                                            2 if (round(g*7)+round(b*7))%2 else -1),size=8)
            lut=grade(lut=lut_choice(ident,.78125))
            rng=np.random.default_rng(814)
            for width in (6,8,19,64):
                pixels=rng.uniform(-2,12,(4,width,4)).astype('<f4')
                pixels[0,:3,:3]=[[0,10,5],[10,10,10],[-0.,10,-.1]]
                pixels[0,0,3]=-0.
                with patch.object(managed_grade,'_append_tiled_lut',managed_grade._append_precise_lut):
                    ref=raw_grade(pixels,lut,lib,root)
                out=raw_grade(pixels,lut,lib,root)
                a=unpack_float(out,width,4,4);b=unpack_float(ref,width,4,4)
                np.testing.assert_allclose(a,b,rtol=3e-6,atol=2e-6)
                self.assertEqual(a[:,:,:,3].tobytes(),b[:,:,:,3].tobytes())
                self.assertEqual(a[:,:,:,0].tobytes(),b[:,:,:,0].tobytes())
