"""Start editor-owned worker processes using Windows job containment when available."""
import os
from pathlib import Path
import subprocess

if os.name == 'nt':
    from windows_export_process import WorkerProcess


def render_staging_parent(folder):
    """Keep enough Windows path space for the worker and its generated artifacts."""
    location=Path(os.path.abspath(folder))
    if os.name!='nt':
        return location
    name=str(location)
    if name.upper().startswith('\\\\?\\UNC\\'):
        name='\\\\'+name[8:]
    elif name.startswith('\\\\?\\'):
        name=name[4:]
    # Allow for the temporary directory and the longest managed LUT atlas name.
    units=len(name.encode('utf-16-le',errors='surrogatepass'))//2
    return Path(name) if units+112<260 else None


def popen(command, **kwargs):
    if os.name == 'nt':
        return WorkerProcess(command, **kwargs)
    return subprocess.Popen(command, **kwargs)


def run(command, *, capture_output=False, timeout=None, check=False, **kwargs):
    if os.name != 'nt':
        return subprocess.run(command, capture_output=capture_output, timeout=timeout, check=check, **kwargs)
    if capture_output:
        if kwargs.get('stdout') is not None or kwargs.get('stderr') is not None:
            raise ValueError('capture_output cannot be combined with stdout or stderr')
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    with popen(command, **kwargs) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as error:
            process.kill()
            error.stdout, error.stderr = process.communicate()
            raise
        except BaseException:
            process.kill()
            raise
        result = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result
