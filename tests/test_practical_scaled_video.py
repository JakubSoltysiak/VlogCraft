"""Representation-sensitive coverage of a scaled YUV camera under a steep grade."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import hdr_layers
import hdr_render
import server
from test_hdr_color import project, source
from test_managed_rgb_render import CURVES, embedded_cube, grade, lut_choice


class ScaledVideoPreviewTests(unittest.TestCase):
    def test_downsampled_camera_keeps_full_canvas_rgba_picture(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            path=root/'chroma.mkv'
            subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
                            'testsrc2=s=768x384:r=24,format=yuv420p10le,setsar=1',
                            '-frames:v','6','-color_range','tv','-colorspace','bt2020nc',
                            '-color_trc','smpte2084','-color_primaries','bt2020','-c:v','ffv1',str(path)],check=True)
            subject=dict(id='subject',kind='video',name=path.name,path=str(path),size=path.stat().st_size,**server.probe(path))
            background=source(root,'back',50)
            state=project([subject,background])
            ident,state['luts'],_=embedded_cube(
                lambda r,g,b:(r,g,.075 if round(b*7)<3 else .91),size=8)
            clip=state['tracks'][0]['clips'][0]
            clip.update(inputColor={'profile':'pq2020','range':'limited','pixelAspect':'square'},opacity=1,managedGrade=grade(rgb=CURVES,lut=lut_choice(ident,.75)))
            def render(working):
                cmd=hdr_render.command(state,0,6/24,root/'out.mp4',root,'preview')
                if working:
                    graph=Path(cmd[cmd.index('-/filter_complex')+1])
                    before,tail,_=graph.read_text(encoding='utf8').partition(',sidedata=mode=delete')
                    self.assertTrue(tail)
                    graph.write_text(before+'[finished]\n',encoding='utf8')
                return subprocess.check_output(cmd[:cmd.index('-map')+2]+['-an','-frames:v','6',
                    '-fps_mode','passthrough','-pix_fmt','gbrpf32le' if working else 'yuv420p','-c:v','rawvideo','-threads','1',
                    '-f','rawvideo','-'],cwd=root,timeout=30)
            for working in (True,False):
                with self.subTest(working=working):
                    with patch.object(hdr_layers,'creative_region',return_value=None):reference=render(working)
                    actual=render(working)
                    self.assertEqual(len(actual),128*72*(12 if working else 1.5)*6)
                    changed=sum(a!=b for a,b in zip(actual,reference,strict=True))
                    self.assertEqual(changed,0,'Working or quantized samples changed after spatial composition')
