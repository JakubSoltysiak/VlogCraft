"""Compare pywebview response delivery on the same offline desktop workload."""
import argparse
from hashlib import sha256
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

from windows_preview_resources import qualify

WRAPPER_SHA256 = 'f3f9168ecb39f7447566112fd14c5ec55830eddf02053eafef0d86fac509a3a4'
RESPONSE_LINE = b'        sender.CoreWebView2.WebResourceResponseReceived += self.on_web_resource_response\n'


def compare(mode, desktop, media, results, cycles):
    wrapper = distribution('pywebview')
    source = Path(wrapper.locate_file('webview'))
    edge = Path('platforms/edgechromium.py')
    original = (source/edge).read_bytes().replace(b'\r\n', b'\n')
    if wrapper.version != '6.2.1' or sha256(original).hexdigest() != WRAPPER_SHA256 or original.count(RESPONSE_LINE) != 1:
        raise ValueError('The installed wrapper differs from the qualified pywebview source')
    results.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=results.parent) as temporary:
        root = Path(temporary)
        shutil.copytree(source, root/'webview', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        arm = original if mode == 'subscribed' else original.replace(RESPONSE_LINE, b'')
        (root/'webview'/edge).write_bytes(arm)
        # This entry point checks which module the editor will import before
        # creating a controller. Both arms use the real desktop and original request filter.
        bootstrap = root/'launch.py'
        bootstrap.write_text(
            "import hashlib, importlib.util, pathlib, runpy, sys\n"
            "root = pathlib.Path(__file__).parent\n"
            "package = pathlib.Path(importlib.util.find_spec('webview').origin).parent\n"
            "assert package.resolve() == (root/'webview').resolve()\n"
            f"assert hashlib.sha256((package/'platforms/edgechromium.py').read_bytes()).hexdigest() == '{sha256(arm).hexdigest()}'\n"
            f"sys.path.insert(0, {str(desktop.resolve().parent)!r})\n"
            f"runpy.run_path({str(desktop.resolve())!r}, run_name='__main__')\n", encoding='utf8')
        with patch.dict(os.environ, {'PYTHONPATH':os.pathsep.join([str(root), os.environ.get('PYTHONPATH','')])}):
            qualify(Path(sys.executable),media,results,cycles,True,True,30,
                    entrypoint=bootstrap,renderer_observations=True)
    (results/'response-arm.json').write_text(json.dumps({'mode':mode,'pywebview':wrapper.version,
        'wrapper_source_sha256':WRAPPER_SHA256,'arm_source_sha256':sha256(arm).hexdigest(),
        'request_filter_preserved':True,'desktop_source_sha256':sha256(desktop.read_bytes()).hexdigest()},
        indent=2)+'\n',encoding='utf8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('subscribed','omitted'))
    for argument in ('desktop','media','results'):
        parser.add_argument(argument, type=Path)
    parser.add_argument('--cycles',type=int,default=24)
    args=parser.parse_args()
    compare(args.mode,args.desktop,args.media,args.results,args.cycles)
