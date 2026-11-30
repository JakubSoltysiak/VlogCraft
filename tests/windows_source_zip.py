"""Run both source ZIP entry points from a fresh extraction on Windows."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import zipfile

import psutil

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
from owned_process import ProcessScope


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results', type=Path)
    args = parser.parse_args()
    folder = args.results.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    archive = folder / 'source.zip'
    subprocess.run(['git','archive','HEAD','--format=zip','-o',str(archive)], cwd=ROOT, check=True)
    src = folder / 'Source ZIP'
    with zipfile.ZipFile(archive) as z:
        z.extractall(src)
    env = dict(os.environ, VLOGCRAFT_NO_PAUSE='1', PYTHONUTF8='1', PYTHONNOUSERSITE='1')
    for k in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV'):
        env.pop(k, None)
    cmd = [os.environ['COMSPEC'],'/d','/c']
    def run(script, *args):
        return subprocess.run([*cmd, script, *args], cwd=src, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', timeout=480)
    assert not (src/'.venv-source').exists()
    missing=run('START_WINDOWS.cmd')
    assert missing.returncode and 'INSTALL_WINDOWS_DEPS.cmd' in missing.stdout
    setup=run('INSTALL_WINDOWS_DEPS.cmd')
    (folder/'setup.log').write_text(setup.stdout, encoding='utf8')
    assert setup.returncode==0, setup.stdout[-1800:]
    python=src/'.venv-source/Scripts/python.exe'
    installed=subprocess.check_output([str(python),'-I','-c','import importlib.util,psutil,sys,json;print(json.dumps([sys.prefix,psutil.__version__,importlib.util.find_spec("PyInstaller") is None]))'],text=True)
    prefix, version, runtime_only=json.loads(installed)
    assert Path(prefix)==python.parents[1] and runtime_only
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0))
        port=sock.getsockname()[1]
    env.update(PIP_NO_INDEX='1', HTTP_PROXY='http://127.0.0.1:9', HTTPS_PROXY='http://127.0.0.1:9', NO_PROXY='localhost,127.0.0.1')
    with ProcessScope() as owner, (folder/'launch.log').open('wb') as log:
        process=owner.launch([*cmd,'START_WINDOWS.cmd','--no-browser','--port',str(port)],cwd=str(src),env=env,stdout=log,stderr=log)
        deadline=time.monotonic()+35
        while time.monotonic()<deadline:
            if process.poll() is not None: raise RuntimeError('Source server exited during launch')
            try:
                with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/state',timeout=1) as response:
                    assert 'tracks' in json.load(response)
                break
            except OSError:
                time.sleep(.1)
        else: raise TimeoutError('Source server did not become ready')
        children=psutil.Process(process.pid).children(recursive=True)
        assert any(Path(p.exe())==python for p in children)
    print(json.dumps({'clean_zip': True, 'local_python':True, 'psutil':version, 'offline_launch':True, 'windows_build':sys.getwindowsversion().build}))


if __name__=='__main__':
    main()
