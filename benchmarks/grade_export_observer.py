"""Observe legacy grading exports from the Windows QA job, outside the editor."""
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
from dataclasses import dataclass
from pathlib import PureWindowsPath
import re
import threading
import time

import psutil


_MEDIA_IMAGES = {'ffmpeg.exe', 'ffprobe.exe', 'vlogcraftnative.exe', 'vlogcraftproject.exe'}
_STAGES = ('video', 'pcm', 'segment-mux', 'final-mux')
_SCRATCH = re.compile(r'\.vlogcraft_[0-9a-f]{32}')
_SEGMENT = re.compile(r'segment_(\d{5,})(_video|_audio)?\.(mov|mp4|wav)')
_JOB_KEY, _FENCE_KEY, _STOP_KEY = 1, 2, 3
_NEW_PROCESS = 6
_EXIT_MESSAGES = {7, 8}
_PROCESS_OBSERVATION_ACCESS = 0x00101000  # SYNCHRONIZE | PROCESS_QUERY_LIMITED_INFORMATION


def _windows_path(value):
    value = str(value)
    if value.startswith('\\\\?\\UNC\\'):
        value = '\\\\' + value[8:]
    elif value.startswith('\\\\?\\'):
        value = value[4:]
    return PureWindowsPath(value)


def _option(command, *expected):
    size = len(expected)
    return any(command[index:index+size] == expected for index in range(len(command) - size + 1))


@dataclass(frozen=True)
class _ExportCommand:
    stage: str
    scratch: PureWindowsPath
    segment: int | None


def _classify(argv):
    """Match the legacy runner's progress pipe, scratch path, output and stream options."""
    command = tuple(argv)
    if len(command) < 4 or command[1:3] != ('-progress', 'pipe:1'):
        return None
    output = _windows_path(command[-1])
    scratch = output.parent
    if not output.is_absolute() or not _SCRATCH.fullmatch(scratch.name.lower()):
        return None
    name = output.name.lower()
    if (name == 'delivery.partial.mp4' and _option(command, '-f', 'concat') and
            _option(command, '-c:v', 'copy') and _option(command, '-c:a', 'aac')):
        return _ExportCommand('final-mux', scratch, None)
    segment = _SEGMENT.fullmatch(name)
    if not segment:
        return None
    index, stream, extension = segment.groups()
    if stream == '_video' and extension in ('mov', 'mp4') and '-an' in command:
        stage = 'video'
    elif stream == '_audio' and extension == 'wav' and _option(command, '-c:a', 'pcm_s16le'):
        stage = 'pcm'
    elif stream is None and extension in ('mov', 'mp4') and _option(command, '-c:v', 'copy'):
        stage = 'segment-mux'
    else:
        return None
    return _ExportCommand(stage, scratch, int(index))


def _filetime(value):
    return (value.dwHighDateTime << 32) | value.dwLowDateTime


@dataclass(frozen=True)
class _ClockMark:
    file_ns: int
    before_ns: int
    after_ns: int

    @property
    def offset_ns(self):
        return (self.before_ns + self.after_ns) // 2 - self.file_ns

    @property
    def sampling_span_ns(self):
        return self.after_ns - self.before_ns


def _clock_mark(windows):
    samples = []
    for _ in range(8):
        value = wt.FILETIME()
        before = time.perf_counter_ns()
        windows.GetSystemTimePreciseAsFileTime(ct.byref(value))
        after = time.perf_counter_ns()
        samples.append(_ClockMark(_filetime(value)*100, before, after))
    return min(samples, key=lambda mark: mark.sampling_span_ns)


@dataclass(frozen=True)
class _ClockAlignment:
    start: _ClockMark
    end: _ClockMark

    @property
    def offset_change_ns(self):
        return self.end.offset_ns - self.start.offset_ns

    @property
    def usable(self):
        return self.end.file_ns > self.start.file_ns and abs(self.offset_change_ns) <= 1_000_000

    def qpc(self, filetime):
        if not filetime or not self.usable:
            return None
        point = filetime*100
        offset_adjustment = (point-self.start.file_ns)*self.offset_change_ns // (self.end.file_ns-self.start.file_ns)
        return point + self.start.offset_ns + offset_adjustment


class _PortAssociation(ct.Structure):
    _fields_ = [('completion_key', ct.c_void_p), ('port', wt.HANDLE)]


def _windows():
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    pointer = ct.c_void_p
    handle, dword, boolean = wt.HANDLE, wt.DWORD, wt.BOOL
    for name, result, arguments in (
        ('CreateIoCompletionPort', handle, (handle, handle, ct.c_size_t, dword)),
        ('GetQueuedCompletionStatus', boolean, (handle, ct.POINTER(dword), ct.POINTER(ct.c_size_t), ct.POINTER(pointer), dword)),
        ('PostQueuedCompletionStatus', boolean, (handle, dword, ct.c_size_t, pointer)),
        ('CloseHandle', boolean, (handle,)),
        ('OpenProcess', handle, (dword, boolean, dword)),
        ('IsProcessInJob', boolean, (handle, handle, ct.POINTER(boolean))),
        ('QueryFullProcessImageNameW', boolean, (handle, dword, wt.LPWSTR, ct.POINTER(dword))),
        ('WaitForSingleObject', dword, (handle, dword)),
        ('GetProcessTimes', boolean, (handle, *(ct.POINTER(wt.FILETIME),)*4)),
        ('GetSystemTimePreciseAsFileTime', None, (ct.POINTER(wt.FILETIME),)),
    ):
        function = getattr(kernel, name)
        function.restype = result
        function.argtypes = arguments
    return kernel


@dataclass
class _Process:
    pid: int
    image: str
    handle: int | None
    created: int
    new_notice_ns: int
    command: _ExportCommand | None
    exited: int = 0
    exit_notice_ns: int | None = None


class GradeExportObserver:
    """One observer per fresh, single-export Windows QA session.

    The private port subscribes to the existing QA job before launch. The
    observer holds temporary process handles for query and wait access.
    """

    def __init__(self):
        self._processes = []
        self._active = {}
        self._notices = set()
        self._gaps = []
        self._start = self._end = None
        self._error = None
        self._lock = threading.Lock()
        self._fence = threading.Event()

    @contextmanager
    def attach(self, scope):
        if self._start is not None or not scope.job or scope.processes:
            raise ValueError('The observer needs a fresh Windows QA job before launch')
        self._api = _windows()
        self._scope = scope
        port = self._api.CreateIoCompletionPort(ct.c_void_p(-1), None, 0, 1)
        if not port:
            raise ct.WinError(ct.get_last_error())
        self._port = port
        try:
            association = _PortAssociation(_JOB_KEY, port)
            if not scope.kernel.SetInformationJobObject(scope.job, 7, ct.byref(association), ct.sizeof(association)):
                raise ct.WinError(ct.get_last_error())
            self._start = _clock_mark(self._api)
            self._thread = threading.Thread(target=self._listen, name='grade-export-observer', daemon=True)
            self._thread.start()
            try:
                yield self
            finally:
                if self._thread.is_alive() and not self._post(_STOP_KEY):
                    raise ct.WinError(ct.get_last_error())
                self._thread.join(timeout=5)
                if self._thread.is_alive():
                    raise TimeoutError('The grading stage observer did not stop')
                self._end = _clock_mark(self._api)
        finally:
            self._api.CloseHandle(port)

    def _post(self, key):
        return self._api.PostQueuedCompletionStatus(self._port, 0, key, None)

    def _listen(self):
        message, key, identifier = wt.DWORD(), ct.c_size_t(), ct.c_void_p()
        try:
            while True:
                if not self._api.GetQueuedCompletionStatus(self._port, ct.byref(message), ct.byref(key),
                                                           ct.byref(identifier), 0xffffffff):
                    raise ct.WinError(ct.get_last_error())
                notice_ns = time.perf_counter_ns()
                if key.value == _STOP_KEY:
                    return
                if key.value == _FENCE_KEY:
                    self._fence.set()
                if key.value != _JOB_KEY or not identifier.value:
                    continue
                pid = identifier.value
                with self._lock:
                    if message.value == _NEW_PROCESS:
                        self._new_process(pid, notice_ns)
                    elif message.value in _EXIT_MESSAGES:
                        self._exited_process(pid, notice_ns)
        except Exception as error:
            self._error = {'type': type(error).__name__, 'winerror': getattr(error, 'winerror', None)}
        finally:
            with self._lock:
                for process in self._active.values():
                    self._refresh_exit(process)
                    self._close(process)
            self._fence.set()

    def _new_process(self, pid, notice_ns):
        self._notices.add(pid)
        handle = self._api.OpenProcess(_PROCESS_OBSERVATION_ACCESS, False, pid)
        if not handle:
            self._gaps.append((notice_ns, pid, 'process-handle-unavailable'))
            return
        try:
            in_job = wt.BOOL()
            job = self._scope.job
            if not job or not self._api.IsProcessInJob(handle, job, ct.byref(in_job)) or not in_job.value:
                self._gaps.append((notice_ns, pid, 'job-membership-unverified'))
                return
            path = ct.create_unicode_buffer(32768)
            length = wt.DWORD(len(path))
            if not self._api.QueryFullProcessImageNameW(handle, 0, path, ct.byref(length)):
                self._gaps.append((notice_ns, pid, 'process-image-unavailable'))
                return
            image = _windows_path(path.value).name.lower()
            if image not in _MEDIA_IMAGES:
                return
            times = self._times(handle)
            if not times:
                self._gaps.append((notice_ns, pid, 'media-creation-time-unavailable'))
                return
            command = None
            if image == 'ffmpeg.exe':
                try:
                    command = _classify(psutil.Process(pid).cmdline())
                except psutil.Error:
                    self._gaps.append((notice_ns, pid, 'ffmpeg-command-unavailable'))
            process = _Process(pid, image, handle, times[0], notice_ns, command, exited=times[1])
            self._processes.append(process)
            self._active[pid] = process
            handle = None
        finally:
            if handle:
                self._api.CloseHandle(handle)

    def _times(self, handle):
        signalled = self._api.WaitForSingleObject(handle, 0) == 0
        created, exited, kernel, user = (wt.FILETIME() for _ in range(4))
        if not self._api.GetProcessTimes(handle, ct.byref(created), ct.byref(exited), ct.byref(kernel), ct.byref(user)):
            return None
        return _filetime(created), _filetime(exited) if signalled else 0

    def _refresh_exit(self, process):
        if process.handle and not process.exited:
            times = self._times(process.handle)
            if times and times[0] == process.created:
                process.exited = times[1]

    def _close(self, process):
        if process.handle:
            self._api.CloseHandle(process.handle)
            process.handle = None

    def _exited_process(self, pid, notice_ns):
        if pid not in self._notices:
            self._gaps.append((notice_ns, pid, 'exit-without-start-notice'))
        self._notices.discard(pid)
        process = self._active.get(pid)
        if process:
            process.exit_notice_ns = notice_ns
            self._refresh_exit(process)
            if process.exited:
                self._close(process)
                del self._active[pid]

    def export_trace(self, *, job_id, output, submitted_ns, completed_ns, receipt_started_ns=None):
        """Return a path-free, JSON-serializable witness for one completed export."""
        if self._start is None or submitted_ns > completed_ns:
            raise ValueError('The observer needs a valid export interval from an attached session')
        if self._end is None:
            self._fence.clear()
            if not self._post(_FENCE_KEY) or not self._fence.wait(timeout=5):
                raise TimeoutError('Could not drain grading process notifications')
        alignment = _ClockAlignment(self._start, self._end or _clock_mark(self._api))
        destination_parent = _windows_path(output).parent
        with self._lock:
            for process in self._active.values():
                self._refresh_exit(process)
            return self._trace(job_id, destination_parent, submitted_ns, completed_ns, receipt_started_ns, alignment)

    def _trace(self, job_id, destination_parent, submitted_ns, completed_ns, receipt_started_ns, alignment):
        def offset(point):
            return point-submitted_ns if point is not None else None

        stages, active, uncertain = [], [], []
        scratch_folders = set()
        for process in self._processes:
            created = alignment.qpc(process.created)
            exited = alignment.qpc(process.exited)
            command = process.command
            row = {
                'pid': process.pid, 'image': process.image,
                'created_from_submission_ns': offset(created), 'exited_from_submission_ns': offset(exited),
                'lifetime_ns': (process.exited-process.created)*100 if process.exited else None,
                'start_notice_from_submission_ns': offset(process.new_notice_ns),
                'exit_notice_from_submission_ns': offset(process.exit_notice_ns),
            }
            if created is not None and created <= submitted_ns and (exited is None or submitted_ns < exited):
                active.append(row)
            if ((created is None and process.new_notice_ns <= submitted_ns and
                 (process.exit_notice_ns is None or submitted_ns <= process.exit_notice_ns)) or
                any(point is not None and abs(point-submitted_ns) < 1_000_000 for point in (created, exited))):
                uncertain.append(row)
            if command is None or command.scratch.parent != destination_parent:
                continue
            possible_start = created if created is not None else process.new_notice_ns
            if submitted_ns <= possible_start <= completed_ns:
                scratch_folders.add(command.scratch)
                stages.append({**row, 'stage': command.stage, 'segment': command.segment})
        stages.sort(key=lambda stage: stage['start_notice_from_submission_ns'])
        expected = tuple((name, None if name == 'final-mux' else 0) for name in _STAGES)
        ordered = tuple((stage['stage'], stage['segment']) for stage in stages) == expected
        complete = (ordered and len(scratch_folders) == 1 and
                    all(stage['lifetime_ns'] is not None and stage['lifetime_ns'] >= 0 for stage in stages))
        gaps = [{'from_submission_ns': offset(point), 'pid': pid, 'reason': reason}
                for point, pid, reason in self._gaps if submitted_ns <= point <= completed_ns]
        return {
            'job_id': job_id, 'receipt_started_from_submission_ns': offset(receipt_started_ns),
            'completion_observed_from_submission_ns': offset(completed_ns),
            'submission_boundary': 'client monotonic mark immediately before invoking the export request',
            'correlation': 'single export in fresh owned QA job and common staging folder under delivery parent',
            'fixture_stage_capture_complete': complete, 'stages': stages,
            'media_active_at_submission': active, 'media_near_submission_boundary': uncertain,
            'first_positive_ffmpeg_progress_from_submission_ns': None,
            'observation_gaps': gaps, 'observer_error': self._error,
            'clock': {
                'event_clock': 'Python perf_counter_ns (Windows QueryPerformanceCounter)',
                'process_clock': 'GetProcessTimes FILETIME, aligned to QPC with bracketed precise system-time samples',
                'qpc_alignment_usable': alignment.usable,
                'calibration_offset_change_ns': alignment.offset_change_ns,
                'calibration_max_sampling_span_ns': max(alignment.start.sampling_span_ns, alignment.end.sampling_span_ns),
                'near_submission_window_ns': 1_000_000,
            },
            'limits': [
                'Job completion packets are best-effort; retained process handles supply kernel lifetimes.',
                'Each stage is correlated to the receipt through its QA scratch directory and request window.',
                'The observer cannot read the application progress pipe or split the time outside process lifetimes.',
                'System clock adjustments can affect FILETIME values. Calibration sampling span measures the clock read.',
            ],
        }
