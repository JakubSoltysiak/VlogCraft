"""Abort a native PCM request at each HTTP write boundary and immediately retry."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import native_playback
import server


class PCMDisconnectTests(unittest.TestCase):
    def test_disconnect_before_or_during_first_write_releases_admission(self):
        for fault in ("end_headers", "write"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                controller = native_playback.Controller(None, root, root)
                controller.snapshot = {"output": {"fps": 60}, "tracks": [{"type": "video",
                    "clips": [{"assetId": "clip", "start": 0, "end": 1, "position": 0}]}]}
                controller.generation = 1
                workers = []
                def launch(*args, **kwargs):
                    child = Mock()
                    child.poll.return_value = None
                    child.wait.return_value = 0
                    child.stdout = io.BytesIO(bytes(48000 * 4))
                    workers.append(child)
                    return child
                handler = Mock(path="/api/native/audio?generation=1&frame=0", headers={})
                handler.check_origin.return_value = True
                sink = handler.end_headers if fault == "end_headers" else handler.wfile.write
                sink.side_effect = ConnectionResetError("test client disconnected")
                try:
                    with patch.object(server, "NATIVE_PLAYBACK", controller), \
                         patch("native_playback.render_engine.segment_command", return_value=["encoder", "out"]), \
                         patch("native_playback.worker_process.popen", side_effect=launch):
                        server.Handler.do_GET(handler)
                        self.assertFalse(controller.audio_processes, "disconnected request retained its PCM worker")
                        self.assertEqual(len(workers), 1)
                        self.assertIs(handler.close_connection, True)
                        self.assertTrue(workers[0].stdout.closed)
                        workers[0].terminate.assert_called_once()
                        self.assertFalse(list(controller.cache.glob("pcm-*")))
                        samples, _, stream = controller.audio(1, 0)
                        self.assertEqual(samples, 48000)
                        self.assertEqual(b"".join(stream), bytes(samples * 4))
                        self.assertFalse(controller.audio_processes)
                finally:
                    controller.close()
