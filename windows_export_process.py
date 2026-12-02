"""Launch one Windows render command and its descendants in a kill-on-close job.

The kernel enrolls the process in the job inside CreateProcessW. Only the
three redirected standard handles are inherited. The editor keeps the sole
job handle, so abrupt loss of the editor also terminates an in-flight child.
"""
from contextlib import ExitStack, contextmanager
import ctypes as ct
from ctypes import wintypes as wt
import msvcrt
import os
import shutil
import subprocess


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
exit_code = _function('GetExitCodeProcess', wt.BOOL, wt.HANDLE, ct.POINTER(wt.DWORD))


def _checked(result):
    if not result:
        raise ct.WinError(ct.get_last_error())
    return result


class _Child:
    def __init__(self, info, job, stdout):
        self.pid, self.handle, self.job, self.stdout = info.pid, info.process, job, stdout
        self.returncode = None

    def poll(self):
        result = wait_handle(self.handle, 0)
        if result == 258:  # WAIT_TIMEOUT
            return None
        if result != 0:
            raise ct.WinError(ct.get_last_error())
        code = wt.DWORD()
        _checked(exit_code(self.handle, ct.byref(code)))
        self.returncode = code.value
        return self.returncode

    def wait(self):
        if wait_handle(self.handle, 0xffffffff) != 0:
            raise ct.WinError(ct.get_last_error())
        return self.poll()

    def terminate(self):
        _checked(terminate_job(self.job, 1))

    kill = terminate


@contextmanager
def launch(command, cwd, errors):
    executable = shutil.which(os.fspath(command[0]))
    if not executable:
        raise FileNotFoundError(command[0])
    with ExitStack() as owner:
        job = _checked(create_job(None, None))
        owner.callback(close_handle, job)
        limits = _ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        _checked(set_limits(job, 9, ct.byref(limits), ct.sizeof(limits)))
        read_fd, write_fd = os.pipe()
        output = owner.enter_context(os.fdopen(read_fd, 'rb'))
        with ExitStack() as launch_handles:
            writer = launch_handles.enter_context(os.fdopen(write_fd, 'wb'))
            stdin = launch_handles.enter_context(open(os.devnull, 'rb'))
            # Duplicate each descriptor rather than changing inheritance on a
            # caller-owned handle that another concurrent launch could be using.
            handles = (wt.HANDLE * 3)()
            for index, file in enumerate((stdin, writer, errors)):
                duplicate = os.dup(file.fileno())
                launch_handles.callback(os.close, duplicate)
                handles[index] = msvcrt.get_osfhandle(duplicate)
                os.set_handle_inheritable(handles[index], True)
            size = ct.c_size_t()
            init_attrs(None, 2, 0, ct.byref(size))
            if ct.get_last_error() != 122:  # expected size query
                raise ct.WinError(ct.get_last_error())
            attrs = ct.create_string_buffer(size.value)
            _checked(init_attrs(attrs, 2, 0, ct.byref(size)))
            launch_handles.callback(delete_attrs, attrs)
            jobs = (wt.HANDLE * 1)(job)
            _checked(update_attr(attrs, 0, 0x2000d, jobs, ct.sizeof(jobs), None, None))
            _checked(update_attr(attrs, 0, 0x20002, handles, ct.sizeof(handles), None, None))
            startup = _StartupEx()
            startup.base.cb = ct.sizeof(startup)
            startup.base.flags = 0x100  # STARTF_USESTDHANDLES
            startup.base.stdin, startup.base.stdout, startup.base.stderr = handles
            startup.attributes = ct.addressof(attrs)
            info = _ProcessInfo()
            line = ct.create_unicode_buffer(subprocess.list2cmdline(command))
            _checked(create_process(executable, line, None, None, True,
                                    subprocess.CREATE_NO_WINDOW | 0x80000, None, str(cwd),
                                    ct.byref(startup), ct.byref(info)))
            close_handle(info.thread)
            owner.callback(close_handle, info.process)
        child = _Child(info, job, output)
        try:
            yield child
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait()
