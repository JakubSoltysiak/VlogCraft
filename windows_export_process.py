"""Launch one Windows worker and its descendants in a kill-on-close job.

The kernel enrolls the process in the job inside CreateProcessW. Only the
three redirected standard handles are inherited. The editor keeps the sole
job handle, so abrupt loss of the editor also terminates an in-flight child.
"""
from contextlib import ExitStack, contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import os
import shutil
import subprocess
import sys
from threading import Lock, Thread
from weakref import ref


class _BasicLimits(ct.Structure):
    _fields_ = [('process_time', ct.c_int64), ('job_time', ct.c_int64), ('flags', wt.DWORD),
                ('minimum_ws', ct.c_size_t), ('maximum_ws', ct.c_size_t), ('active_limit', wt.DWORD),
                ('affinity', ct.c_size_t), ('priority', wt.DWORD), ('scheduling', wt.DWORD)]


class _ExtendedLimits(ct.Structure):
    _fields_ = [('basic', _BasicLimits), ('io_counters', ct.c_uint64 * 6),
                ('memory_limits_and_peaks', ct.c_size_t * 4)]


class _Startup(ct.Structure):
    _fields_ = [('cb', wt.DWORD), ('reserved', wt.LPWSTR), ('desktop', wt.LPWSTR), ('title', wt.LPWSTR),
                ('x', wt.DWORD), ('y', wt.DWORD), ('width', wt.DWORD), ('height', wt.DWORD),
                ('columns', wt.DWORD), ('rows', wt.DWORD), ('fill', wt.DWORD), ('flags', wt.DWORD),
                ('show_window', wt.WORD), ('reserved_size', wt.WORD),
                ('reserved_bytes', ct.c_void_p), ('stdin', wt.HANDLE), ('stdout', wt.HANDLE),
                ('stderr', wt.HANDLE)]


class _StartupEx(ct.Structure):
    _fields_ = [('base', _Startup), ('attributes', ct.c_void_p)]


class _ProcessInfo(ct.Structure):
    _fields_ = [('process', wt.HANDLE), ('thread', wt.HANDLE), ('pid', wt.DWORD), ('tid', wt.DWORD)]


kernel = ct.WinDLL('kernel32', use_last_error=True)


def _function(name, result, *args):
    fn = getattr(kernel, name)
    fn.restype, fn.argtypes = result, args
    return fn


create_job = _function('CreateJobObjectW', wt.HANDLE, ct.c_void_p, wt.LPCWSTR)
set_limits = _function('SetInformationJobObject', wt.BOOL, wt.HANDLE, ct.c_int, ct.c_void_p, wt.DWORD)
close_handle = _function('CloseHandle', wt.BOOL, wt.HANDLE)
init_attrs = _function('InitializeProcThreadAttributeList', wt.BOOL, ct.c_void_p, wt.DWORD, wt.DWORD,
                       ct.POINTER(ct.c_size_t))
update_attr = _function('UpdateProcThreadAttribute', wt.BOOL, ct.c_void_p, wt.DWORD, ct.c_size_t,
                        ct.c_void_p, ct.c_size_t, ct.c_void_p, ct.c_void_p)
delete_attrs = _function('DeleteProcThreadAttributeList', None, ct.c_void_p)
create_process = _function('CreateProcessW', wt.BOOL, wt.LPCWSTR, wt.LPWSTR, ct.c_void_p, ct.c_void_p,
                           wt.BOOL, wt.DWORD, ct.c_void_p, wt.LPCWSTR, ct.POINTER(_StartupEx),
                           ct.POINTER(_ProcessInfo))
terminate_job = _function('TerminateJobObject', wt.BOOL, wt.HANDLE, wt.UINT)
wait_handle = _function('WaitForSingleObject', wt.DWORD, wt.HANDLE, wt.DWORD)


def _checked(result):
    if not result:
        raise ct.WinError(ct.get_last_error())
    return result


def _environment_block(environment):
    if environment is None:
        return None
    entries = []
    for key, value in sorted(environment.items(), key=lambda pair: pair[0].upper()):
        if not key or '=' in key[1:] or '\0' in key or '\0' in value:
            raise ValueError('Invalid Windows environment entry')
        entries.append(key + '=' + value)
    return ct.create_unicode_buffer('\0'.join(entries) + '\0')


def _create_in_job(job, executable, args, cwd, environment, flags, std_handles, inherit):
    limits = _ExtendedLimits()
    limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    _checked(set_limits(job, 9, ct.byref(limits), ct.sizeof(limits)))
    count = 2 if inherit else 1
    size = ct.c_size_t()
    init_attrs(None, count, 0, ct.byref(size))
    if ct.get_last_error() != 122:  # expected size query
        raise ct.WinError(ct.get_last_error())
    attrs = ct.create_string_buffer(size.value)
    _checked(init_attrs(attrs, count, 0, ct.byref(size)))
    with ExitStack() as stack:
        stack.callback(delete_attrs, attrs)
        jobs = (wt.HANDLE * 1)(job)
        _checked(update_attr(attrs, 0, 0x2000d, jobs, ct.sizeof(jobs), None, None))
        if inherit:
            handles = (wt.HANDLE * len(inherit))(*inherit)
            _checked(update_attr(attrs, 0, 0x20002, handles, ct.sizeof(handles), None, None))
        startup = _StartupEx()
        startup.base.cb = ct.sizeof(startup)
        if std_handles is not None:
            startup.base.flags = 0x100  # STARTF_USESTDHANDLES
            startup.base.stdin, startup.base.stdout, startup.base.stderr = std_handles
        startup.attributes = ct.addressof(attrs)
        info = _ProcessInfo()
        line = ct.create_unicode_buffer(args)
        env = _environment_block(environment)
        # EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT
        _checked(create_process(executable, line, None, None, bool(inherit), flags | 0x80400,
                                env, cwd, ct.byref(startup), ct.byref(info)))
        return info


class WorkerProcess(subprocess.Popen):
    """Use CPython's Windows pipe and wait plumbing with a job-aware CreateProcessW."""

    def __init__(self, command, **kwargs):
        self._job = None
        self._job_lock = Lock()
        super().__init__(command, **kwargs)
        # A descendant retaining stdout can delay communicate/read beyond the
        # leader's exit. Release the job independently of pipe draining.
        try:
            Thread(target=self._release_after_exit, args=(ref(self), self._handle), daemon=True).start()
        except RuntimeError:
            self.kill()
            self.__exit__(*sys.exc_info())
            raise

    @staticmethod
    def _release_after_exit(owner, handle):
        if wait_handle(handle, 0xffffffff) == 0:  # WAIT_OBJECT_0
            worker = owner()
            if worker is not None:
                worker._release_job()

    def _execute_child(self, args, executable, preexec_fn, close_fds, pass_fds, cwd, env,
                       startupinfo, creationflags, shell, p2cread, p2cwrite, c2pread, c2pwrite,
                       errread, errwrite, *unused):
        # CPython has already duplicated just the standard handles as inheritable.
        # Reuse its stream setup, encoding, wait and communicate implementations.
        try:
            if shell or startupinfo is not None or not close_fds or pass_fds:
                raise ValueError('Workers require direct launch and standard handle inheritance')
            line = subprocess.list2cmdline(args)
            if '\0' in line:
                raise ValueError('Embedded null character in worker command')
            executable = os.fsdecode(executable) if executable is not None else None
            cwd = os.fsdecode(cwd) if cwd is not None else None
            std_handles = (p2cread, c2pwrite, errwrite) if p2cread != -1 else None
            inherit = self._filter_handle_list(std_handles) if std_handles is not None else []
            sys.audit('subprocess.Popen', executable, line, cwd, env)
            job = subprocess.Handle(_checked(create_job(None, None)))
            try:
                info = _create_in_job(job, executable, line, cwd, env, creationflags, std_handles, inherit)
                self._handle = subprocess.Handle(info.process)
                self.pid = info.pid
                self._child_created = True
                self._job = job
                close_handle(info.thread)
            except BaseException:
                job.Close()
                raise
        finally:
            self._close_pipe_fds(p2cread, p2cwrite, c2pread, c2pwrite, errread, errwrite)

    def _release_job(self):
        with self._job_lock:
            if self._job is not None:
                self._job.Close()
                self._job = None

    def poll(self):
        code = super().poll()
        if code is not None:
            self._release_job()
        return code

    def wait(self, timeout=None):
        code = super().wait(timeout=timeout)
        self._release_job()
        return code

    def terminate(self):
        with self._job_lock:
            if self._job is not None:
                _checked(terminate_job(self._job, 1))

    kill = terminate


@contextmanager
def launch(command, cwd, errors):
    """Run a managed render with progress on stdout and diagnostics in a file."""
    executable = shutil.which(os.fspath(command[0]))
    if not executable:
        raise FileNotFoundError(command[0])
    with WorkerProcess(command, executable=executable, cwd=cwd, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=errors, creationflags=subprocess.CREATE_NO_WINDOW) as child:
        try:
            yield child
        finally:
            if child.poll() is None:
                child.terminate()
