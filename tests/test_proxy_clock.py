import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock
from unittest.mock import patch

import proxy_clock
import server


def ffmpeg(*args):
    subprocess.run(['ffmpeg','-v','error','-nostdin','-n',*map(str,args)],check=True,
                   creationflags=proxy_clock.FLAGS)


class ProxyClockTests(unittest.TestCase):
    def test_rotated_irregular_h264_keeps_every_original_pts(self):
        with tempfile.TemporaryDirectory() as temp:
            work=Path(temp)
            raw=work/'input.mp4'
            ffmpeg('-f','lavfi','-i','testsrc2=s=128x72:r=30:d=0.7',
                   '-f','lavfi','-i','sine=r=48000:d=0.7','-vf',
                   "settb=1/90000,setpts=PTS+17*floor(N/3)",'-c:v','libx264',
                   '-fps_mode:v','passthrough','-enc_time_base:v','1/90000','-c:a','aac',raw)
            source=work/'rotated.mp4'
            ffmpeg('-display_rotation:v:0','-90','-i',raw,'-map','0','-c','copy',source)
            asset={'id':'subject','name':'source','path':str(source),'duration':.7}
            with (patch.object(server,'PROXIES',work/'proxies'),
                  patch.object(server,'CANCEL',{'proxy':threading.Event()}),
                  patch.object(server,'CURRENT_PROCESS',{}),patch.object(server,'job_status') as status,
                  patch.object(server,'start_next_proxy')):
                server.run_proxy(asset)
                self.assertEqual(status.call_args.kwargs['status'],'done',status.call_args)
                output=server.proxy_path(asset)
                proxy_clock.verify(source,output,lambda:False)
                with self.assertRaisesRegex(RuntimeError,'cancelled'):
                    proxy_clock.verify(source,output,lambda:True)
                info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-of','json',output]))
                video,audio=info['streams']
                self.assertGreater(video['height'],video['width'])
                self.assertEqual(audio['sample_rate'],'48000')
                self.assertFalse(output.with_suffix('.partial.mp4').exists())
            old=work/'constant.mp4'
            ffmpeg('-i',source,'-an','-r','30','-c:v','libx264',old)
            with self.assertRaisesRegex(ValueError,'timestamps differ'):
                proxy_clock.verify(source,old,lambda:False)

    def test_pending_range_requests_remain_on_original_after_publication(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            source=root/'original.mp4'
            asset={'id':'a'*32,'path':str(source)}
            legacy=root/(asset['id']+'.mp4')
            legacy.touch()
            handler=Mock()
            def get(representation):
                handler.path='/media/'+asset['id']+'?proxy='+representation
                server.Handler.do_GET(handler)
                return handler.file_response.call_args.args[0]
            with (patch.object(server,'PROXIES',root), patch.object(server,'STATE',{'assets':[asset]}),
                  patch.object(server,'LEGACY_PROXY_REQUESTS',set()),patch.object(server,'queue_proxy') as queue):
                self.assertEqual(get('0'),str(source))
                queue.assert_not_called()
                self.assertEqual(get('pending'),str(source))
                self.assertEqual(get('pending'),str(source))
                queue.assert_called_once_with(asset)
                verified=server.proxy_path(asset)
                verified.touch()
                self.assertEqual(get('1'),verified)
                self.assertEqual(get('pending'),str(source))
                self.assertTrue(legacy.is_file())


