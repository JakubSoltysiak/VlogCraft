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
