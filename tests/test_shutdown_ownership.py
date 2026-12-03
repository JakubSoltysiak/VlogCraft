from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import desktop_recovery
import server


class ShutdownOwnershipTests(unittest.TestCase):
    def test_failure_does_not_skip_other_owners_or_report_a_false_drain(self):
        events = []
        later = Mock()
        def capture(event, **details):
            events.append((event, details['owner']))
        with self.assertLogs(level='ERROR'):
            desktop_recovery.close_owned_resources(capture, [
                ('first', Mock(side_effect=OSError('injected close failure'))), ('remaining', later)])
        self.assertEqual(events, [('cleanup_begin','first'), ('cleanup_failed','first'),
                                  ('cleanup_begin','remaining'), ('cleanup_end','remaining')])
        later.assert_called_once_with()

    def test_stop_waits_for_export_cleanup_and_rejects_late_admission(self):
        signal = threading.Event()
        cleaned = threading.Event()
        def render():
            signal.wait(3)
            with server.JOB_LOCK:
                cleaned.set()
        thread = threading.Thread(target=render)
        with (patch.object(server, 'EXPORT_THREAD', thread), patch.object(server,'EXPORT_CLOSING',False),
              patch.dict(server.CANCEL, export=signal, clear=True), patch.object(server, 'CURRENT_PROCESS', {})):
            thread.start()
            server.stop_background_jobs()
            self.assertTrue(cleaned.is_set())
            self.assertFalse(thread.is_alive())
            with server.JOB_LOCK, self.assertRaisesRegex(ValueError, 'closing'):
                server.require_export_slot()

    def test_unresponsive_thread_is_reported_after_bounded_owned_termination(self):
        thread = Mock()
        thread.is_alive.return_value = True
        process = Mock()
        process.poll.return_value = None
        with (patch.object(server, 'EXPORT_THREAD',thread), patch.object(server,'EXPORT_CLOSING',False),
              patch.object(server, 'CURRENT_PROCESS',{'export':process}), patch.object(server, 'CANCEL',{})):
            with self.assertRaisesRegex(TimeoutError, 'draining'):
                server.stop_background_jobs()
        process.terminate.assert_called_once_with()
        process.kill.assert_called_once_with()
        self.assertEqual([call.kwargs['timeout'] for call in thread.join.call_args_list], [10, 3])

    def test_standalone_interrupt_drains_active_export_and_closes_listener(self):
        closing = threading.Event()
        running = threading.Event()
        cleaned = threading.Event()
        http_server = server.ThreadingHTTPServer
        endpoints = []

        def render():
            running.set()
            if closing.wait(3):
                with server.JOB_LOCK:
                    cleaned.set()

        thread = threading.Thread(target=render)

        def interrupt(listener, _):
            endpoints.append(listener.server_address)
            thread.start()
            self.assertTrue(running.wait(1))
            raise KeyboardInterrupt

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            paths = {name: work/name.lower() for name in ('MEDIA', 'THUMBS', 'PROXIES', 'REVIEWS', 'EXPORTS')}
            with (patch.multiple(server, **paths, EXPORT_CLOSING=False, EXPORT_THREAD=thread,
                                 CURRENT_PROCESS={}, PROGRAM_PREVIEW=Mock(), HDR10PLUS_INDEX=Mock()),
                  patch.dict(server.CANCEL, export=closing, clear=True),
                  patch.object(server, 'reconcile_export_jobs'),
                  patch.object(server.shutil, 'which', return_value='media-tool'),
                  patch.object(http_server, 'serve_forever', interrupt),
                  patch.object(sys, 'argv', ['server.py','--no-browser'])):
                try:
                    server.main()
                    self.assertTrue(cleaned.is_set())
                    self.assertFalse(thread.is_alive())
                    self.assertTrue(server.EXPORT_CLOSING)
                    server.PROGRAM_PREVIEW.close.assert_called_once_with()
                    server.HDR10PLUS_INDEX.close.assert_called_once_with()
                finally:
                    closing.set()
                    if thread.ident is not None:
                        thread.join(timeout=3)
            with http_server(endpoints[0], server.Handler):
                pass

    def test_standalone_drain_failure_still_releases_other_owners_and_listener(self):
        http_server = server.ThreadingHTTPServer
        endpoints = []

        def finish(listener, _):
            endpoints.append(listener.server_address)

        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            paths = {name: work/name.lower() for name in ('MEDIA', 'THUMBS', 'PROXIES', 'REVIEWS', 'EXPORTS')}
            with (patch.multiple(server, **paths, PROGRAM_PREVIEW=Mock(), HDR10PLUS_INDEX=Mock()),
                  patch.object(server, 'reconcile_export_jobs'),
                  patch.object(server, 'stop_background_jobs', side_effect=TimeoutError('drain stalled')),
                  patch.object(server.shutil, 'which', return_value='media-tool'),
                  patch.object(http_server, 'serve_forever', finish),
                  patch.object(sys, 'argv', ['server.py','--no-browser'])):
                with self.assertRaisesRegex(TimeoutError, 'drain stalled'):
                    server.main()
                server.PROGRAM_PREVIEW.close.assert_called_once_with()
                server.HDR10PLUS_INDEX.close.assert_called_once_with()
            with http_server(endpoints[0], server.Handler):
                pass
