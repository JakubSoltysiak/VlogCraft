"""Preflight the runtime selected by the source ZIP launcher without downloads."""
import importlib
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys


def main():
    if sys.version_info < (3, 11) or struct.calcsize('P') != 8:
        raise ValueError('64-bit Python 3.11 or newer is required.')
    expected = Path(__file__).resolve().parents[1] / '.venv-source'
    if Path(sys.prefix).resolve() != expected:
        raise ValueError('The extracted project needs its own .venv-source.')
    for module in ('psutil', 'PIL.Image', 'cv2', 'webview'):
        try:
            importlib.import_module(module)
        except (ImportError, OSError) as exc:
            raise ValueError(f'The local runtime could not load {module}: {exc}') from exc
    for tool in ('ffmpeg', 'ffprobe'):
        program = shutil.which(tool)
        if not program:
            raise ValueError(f'{tool} is missing from PATH.')
        banner = subprocess.check_output([program, '-version'], text=True, timeout=10).splitlines()[0]
        version = re.search(r'\bversion (\d+)\.(\d+)(?:\.(\d+))?', banner)
        if not version:
            raise ValueError(f'Could not identify the {tool} release. Use the qualified 9.0.2 full build.')
        if version.group(0) != 'version 9.0.2':
            print(f'Warning: {banner}. Color and HDR regression tests use 9.0.2.', file=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f'{error}\nRun INSTALL_WINDOWS_DEPS.cmd in the extracted folder.')
