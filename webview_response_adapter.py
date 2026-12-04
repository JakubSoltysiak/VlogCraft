"""Pin the Studio response-event edit shared by source and frozen Windows launches."""
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from importlib.metadata import PackageNotFoundError, distribution
from importlib.util import find_spec
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory


VERSION = '6.2.1'
UPSTREAM_SHA256 = 'f3f9168ecb39f7447566112fd14c5ec55830eddf02053eafef0d86fac509a3a4'
EDGE_MODULE = 'webview.platforms.edgechromium'
EDGE_SOURCE = Path('platforms/edgechromium.py')
WINDOW_SETTING = '_vlogcraft_observe_web_responses'
SUBSCRIPTION_WITNESS = '_vlogcraft_response_subscription'
ORIGINAL = b'        sender.CoreWebView2.WebResourceResponseReceived += self.on_web_resource_response\n'


def adapt_edge_source(source, version):
    source = source.replace(b'\r\n', b'\n')
    if version != VERSION or sha256(source).hexdigest() != UPSTREAM_SHA256 or source.count(ORIGINAL) != 1:
        raise ValueError('pywebview Edge source differs from the pinned adapter input')
    guarded = (f'        self.{SUBSCRIPTION_WITNESS} = False\n'
               f'        if getattr(self.pywebview_window, {WINDOW_SETTING!r}, True) or len(self.pywebview_window.events.response_received):\n'
               f'    {ORIGINAL.decode("ascii")}'
               f'            self.{SUBSCRIPTION_WITNESS} = True\n').encode('ascii')
    return source.replace(ORIGINAL, guarded, 1)


def installed_edge_source():
    dependency = distribution('pywebview')
    package = Path(dependency.locate_file('webview')).resolve(strict=True)
    return package, adapt_edge_source((package/EDGE_SOURCE).read_bytes(), dependency.version)


def configure_window(window, *, observe_web_responses=False):
    # Call before an Edge control is initialized. The same Window is reused
    # when recovery creates another Edge controller.
    setattr(window, WINDOW_SETTING, observe_web_responses)


def stage_build_package(overlay):
    package, edge = installed_edge_source()
    target = overlay/'webview'
    shutil.copytree(package, target, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    (target/EDGE_SOURCE).write_bytes(edge)


@contextmanager
def source_edge_overlay():
    if getattr(sys, 'frozen', False):
        yield None
        return
    if EDGE_MODULE in sys.modules:
        yield 'the Edge wrapper was loaded before Studio initialization'
        return
    with ExitStack() as stack:
        try:
            package, edge = installed_edge_source()
            origin = find_spec(EDGE_MODULE)
            if origin is None or not origin.origin or Path(origin.origin).resolve() != package/EDGE_SOURCE:
                raise ValueError('The selected Edge wrapper is outside the pinned package')
            overlay = Path(stack.enter_context(TemporaryDirectory(prefix='vlogcraft-webview-')))
            # Only the Python leaf is overlaid. The SDK DLLs stay in the wheel,
            # so they cannot hold the temporary overlay open on Windows.
            (overlay/EDGE_SOURCE.name).write_bytes(edge)
        except (OSError, ValueError, PackageNotFoundError):
            yield 'the pinned Edge wrapper could not be staged'
            return
        platforms = sys.modules['webview.platforms']
        original_paths = platforms.__path__
        platforms.__path__ = [str(overlay), *original_paths]
        try:
            yield None
        finally:
            platforms.__path__ = original_paths
