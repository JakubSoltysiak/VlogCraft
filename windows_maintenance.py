"""Admission, signed download and bounded handoff for an installed Studio editor."""
from contextlib import contextmanager, ExitStack
import ctypes
from ctypes import wintypes
from hashlib import file_digest, sha256
from http.client import HTTPException
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

import psutil

from app_version import CHANNELS, INSTALLATION_MANIFEST, MAINTENANCE_EXE, VERSION
from update_manifest import decode_json, FEED_LIMIT, validate_identity, validate_policy, verify_release

EDITOR_EXE = 'VlogCraftStudio.exe'
READ = 0x80000000
WRITE = 0x40000000
SHARE_READ = 1
INVALID_HANDLE = ctypes.c_void_p(-1).value
HTTP_TIMEOUT = 6
DOWNLOAD_LIMIT_SECONDS = 600


if os.name == 'nt':
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    msi = ctypes.WinDLL('msi', use_last_error=True)
    kernel.CreateFileW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
    )
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    msi.MsiEnumRelatedProductsW.argtypes = (
        wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPWSTR,
    )
    msi.MsiGetProductInfoExW.argtypes = (
        wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, wintypes.LPCWSTR,
        wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    )


def _hold_file(path, access, share, *, create=False):
    handle = kernel.CreateFileW(str(path), access, share, None, 4 if create else 3, 0x80, None)
    if handle == INVALID_HANDLE:
        raise ctypes.WinError(ctypes.get_last_error())
    return handle


@contextmanager
def hold_read(path):
    handle = _hold_file(path, READ, SHARE_READ)
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


def related_products(upgrade_code):
    products = []
    value = ctypes.create_unicode_buffer(39)
    while True:
        status = msi.MsiEnumRelatedProductsW(upgrade_code, 0, len(products), value)
        if status == 259:
            return products
        if status:
            raise OSError(f'Windows Installer returned {status} while reading this channel.')
        products.append(value.value)


def product_property(code, key):
    value = ctypes.create_unicode_buffer(32768)
    size = wintypes.DWORD(len(value))
    result = msi.MsiGetProductInfoExW(code, None, 2, key, value, ctypes.byref(size))
    if result:
        raise OSError(f'Windows Installer returned {result} while reading {key}.')
    return value.value


def _same_path(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class Cancelled(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Maintenance:
    def __init__(self, bundle, executable, channel, *, installed, request_close=None):
        self.bundle = Path(bundle)
        self.exe = Path(executable)
        self.channel = channel
        self.name, self.upgrade_code = CHANNELS[channel]
        self.system_local = Path(os.environ.get('LOCALAPPDATA', str(Path.home())))
        self.location = self.system_local / 'Programs' / self.name
        self.root = self.system_local / 'VlogCraft' / 'Maintenance' / channel
        self.request_close = request_close
        self.guard = threading.RLock()
        self.stop = threading.Event()
        self.status = 'idle'
        self.detail = ''
        self.release = None
        self.stage = None
        self.progress = 0
        self.worker = None
        self.operation = None
        self.handoff = False
        self.identity = None
        self.policy = None
        if installed and _same_path(self.exe, self.location / EDITOR_EXE):
            manifest = self.bundle / INSTALLATION_MANIFEST
            try:
                self.identity = validate_identity(decode_json(manifest.read_bytes()), channel)
                self.revalidate()
                if self.identity.get('updatePolicy'):
                    self.policy = validate_policy(self.identity['updatePolicy'], self.channel)
            except (OSError, ValueError):
                logging.exception('Reading registered Studio installation')
                self.identity = None

    def revalidate(self):
        code = self.identity['productCode']
        if (related_products(self.upgrade_code) != [code]
                or product_property(code, 'State') != '5'
                or product_property(code, 'InstalledProductName') != self.name
                or product_property(code, 'VersionString') != self.identity['msiVersion']
                or not _same_path(product_property(code, 'InstallLocation'), self.location)
                or not self.exe.is_file()):
            raise ValueError('Windows Installer no longer reports this exact installation. Reopen Studio.')

    @contextmanager
    def hold_editor(self):
        if not self.identity:
            yield
            return
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            handle = _hold_file(self.root / 'editors.lock', READ, SHARE_READ, create=True)
        except OSError as error:
            raise RuntimeError(f'{self.name} is being maintained. Open it again after Setup finishes.') from error
        try:
            # Maintenance may have completed between identification and opening the lease.
            self.revalidate()
            yield
        finally:
            kernel.CloseHandle(handle)

    def _begin_operation(self):
        if self.operation is None:
            self.root.mkdir(parents=True, exist_ok=True)
            try:
                self.operation = _hold_file(self.root / 'operation.lock', READ | WRITE, 0, create=True)
            except OSError as error:
                raise ValueError(f'Another {self.name} window or Setup is already handling maintenance.') from error
            self._prune_stages()

    def _end_operation(self):
        if self.operation is not None:
            kernel.CloseHandle(self.operation)
            self.operation = None

    def _state(self, status, detail=''):
        with self.guard:
            self.status, self.detail = status, detail

    def report(self):
        with self.guard:
            identity = self.identity or {}
            release = self.release or {}
            artifacts = release.get('artifacts', {})
            return {
                'available': bool(self.identity), 'updateConfigured': bool(self.policy),
                'name': self.name, 'channel': self.channel, 'version': identity.get('version', VERSION),
                'commit': identity.get('commit'), 'build': identity.get('build'),
                'state': self.status, 'message': self.detail, 'downloaded': self.progress,
                'staged': self.stage is not None and self.status in ('ready', 'error'),
                'total': sum(item['size'] for item in artifacts.values()),
                'release': {key: release[key] for key in ('version', 'build', 'commit', 'notes') if key in release},
            }

    def _launch_worker(self, target):
        self.stop.clear()
        self.worker = threading.Thread(target=self._work, args=(target,), name='studio-update', daemon=True)
        self.worker.start()

    def command(self, action, discard_draft=False):
        with self.guard:
            if action == 'status':
                return self.report()
            if not self.identity:
                raise ValueError('Install this channel with VlogCraft Setup to use Windows maintenance.')
            if action == 'cancel':
                if self.status in ('checking', 'downloading', 'verifying'):
                    self.stop.set()
                    self._state('cancelling', 'Stopping update work…')
                elif self.status in ('review', 'ready') or (self.status == 'error' and self.release):
                    self._remove_stage()
                    self.release = None
                    self._end_operation()
                    self._state('cancelled', 'Update cancelled. You can continue editing.')
                return self.report()
            if self.worker and self.worker.is_alive():
                raise ValueError('Wait for the current update action or cancel it first.')
            if self.status == 'closing':
                raise ValueError('Studio is already preparing for maintenance.')
            if action == 'check':
                if not self.policy:
                    raise ValueError('This build has no configured update publisher.')
                self.revalidate()
                self._begin_operation()
                self._remove_stage()
                self.release = None
                self.progress = 0
                self._state('checking', 'Checking the configured publisher…')
                self._launch_worker(self._check)
            elif action == 'download':
                if self.release is None or self.status not in ('review', 'error', 'offline'):
                    raise ValueError('Check for an eligible build first.')
                self.revalidate()
                self._begin_operation()
                self.progress = 0
                self._state('downloading', 'Downloading Setup and the Windows Installer package…')
                self._launch_worker(self._download)
            elif action in ('update', 'uninstall'):
                if action == 'update' and (self.stage is None or self.release is None):
                    raise ValueError('Download and verify the update first.')
                if action == 'update' and self.release['expires'] <= time.time():
                    self._remove_stage()
                    self.release = None
                    self._end_operation()
                    self._state('error', 'The verified release expired. Check for updates again.')
                    return self.report()
                self.check_handoff()
                self._begin_operation()
                self._state('closing', 'Saving the project and preparing to close Studio…')
                if not self.request_close(action, discard_draft):
                    self.failed_close('Studio is already handling another close request.')
            else:
                raise ValueError('Unknown maintenance action.')
            return self.report()

    def _work(self, target):
        try:
            target()
        except Cancelled:
            self._remove_stage()
            self.release = None
            self._state('cancelled', 'Update cancelled. You can continue editing.')
        except HTTPError as error:
            self._remove_stage()
            self._state('error', f'The update publisher returned HTTP {error.code}. Retry when it is available.')
        except (URLError, TimeoutError, ConnectionError, HTTPException):
            self._remove_stage()
            if self.stop.is_set():
                self.release = None
                self._state('cancelled', 'Update cancelled. You can continue editing.')
            else:
                self._state('offline', 'The update publisher could not be reached. Check the connection and retry.')
        except (ValueError, OSError) as error:
            self._remove_stage()
            self._state('error', str(error))
        finally:
            with self.guard:
                if self.status != 'ready':
                    self._end_operation()

    def _open(self, url):
        handlers = [NoRedirect()]
        if url.startswith('http://127.0.0.1:'):
            handlers.append(ProxyHandler({}))
        return build_opener(*handlers).open(
            Request(url, headers={'User-Agent': 'VlogCraft-Studio-Updater/1', 'Accept-Encoding': 'identity'}),
            timeout=HTTP_TIMEOUT,
        )

    def _check(self):
        response_body = bytearray()
        with self._open(self.policy['url']) as response:
            deadline = time.monotonic() + 30
            while True:
                self._validate_transfer_time(deadline)
                chunk = response.read1(min(8192, FEED_LIMIT + 1 - len(response_body)))
                if not chunk:
                    break
                response_body.extend(chunk)
                if len(response_body) > FEED_LIMIT:
                    raise ValueError('The update feed exceeds its size limit.')
        self.release = verify_release(response_body, self.policy, self.identity, sys.getwindowsversion().build)
        if self.release:
            self._state('review', 'An authenticated build is available for this channel.')
        else:
            self._state('current', 'This installation is up to date.')

    def _validate_transfer_time(self, deadline):
        if self.stop.is_set():
            raise Cancelled()
        if time.monotonic() >= deadline:
            raise TimeoutError('The update transfer exceeded its time limit.')

    def _download(self):
        total_size = sum(file['size'] for file in self.release['artifacts'].values())
        if shutil.disk_usage(self.root).free < total_size + 64 * 1024**2:
            raise ValueError('Free space for Setup and its Windows Installer package, then retry.')
        self.stage = Path(tempfile.mkdtemp(prefix='stage-', dir=self.root))
        deadline = time.monotonic() + DOWNLOAD_LIMIT_SECONDS
        for item in self.release['artifacts'].values():
            digest = sha256()
            count = 0
            with self._open(item['url']) as response, (self.stage / item['name']).open('xb') as file:
                length = response.getheader('Content-Length')
                if length is not None and length != str(item['size']):
                    raise ValueError('The update payload length differs from the signed release.')
                while True:
                    self._validate_transfer_time(deadline)
                    chunk = response.read1(256 * 1024)
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > item['size']:
                        raise ValueError('The update payload is larger than the signed release.')
                    file.write(chunk)
                    digest.update(chunk)
                    with self.guard:
                        self.progress += len(chunk)
                file.flush()
                os.fsync(file.fileno())
            if count != item['size'] or digest.hexdigest() != item['sha256']:
                raise ValueError('An update payload failed verification. Download the build again.')
        with self.guard:
            self._validate_transfer_time(deadline)
            self._state('ready', 'Setup and the Windows Installer package are verified.')

    def _prune_stages(self):
        for directory in self.root.glob('stage-*'):
            if directory != self.stage:
                self._remove_directory(directory)

    @staticmethod
    def _remove_directory(directory):
        # Stage directories contain only direct, operation-owned files. Leave anything
        # unexpected in place and never walk into a linked directory.
        if directory.is_symlink() or (
            hasattr(directory, 'is_junction') and directory.is_junction()
        ):
            return
        try:
            if directory.lstat().st_file_attributes & 0x400:
                return
            for entry in directory.iterdir():
                if entry.name.endswith(('.msi', '.exe', '.ready')):
                    entry.unlink(missing_ok=True)
            directory.rmdir()
        except OSError:
            pass

    def _remove_stage(self):
        if self.stage is not None:
            self._remove_directory(self.stage)
            self.stage = None

    def check_handoff(self):
        self.revalidate()
        for process in psutil.process_iter(['exe']):
            if process.pid != os.getpid() and process.info['exe'] and _same_path(process.info['exe'], self.exe):
                raise ValueError(f'Close the other {self.name} project windows before continuing.')

    def failed_close(self, message):
        with self.guard:
            self._state('error', message)
            if self.stage is None:
                self._end_operation()

    def start_handoff(self, action, project):
        with self.guard:
            self.check_handoff()
            if action == 'uninstall':
                self._remove_stage()
                self.release = None
                self.stage = Path(tempfile.mkdtemp(prefix='stage-', dir=self.root))
                host = self.stage / MAINTENANCE_EXE
                shutil.copyfile(self.bundle / MAINTENANCE_EXE, host)
                artifacts = [(host, self.identity['maintenanceHash'])]
            else:
                files = self.release['artifacts']
                host = self.stage / files['setup']['name']
                artifacts = [(self.stage / file['name'], file['sha256']) for file in files.values()]
                if self.release['expires'] <= time.time():
                    self._remove_stage()
                    raise ValueError('The verified release expired. Check for updates again.')
            ready = self.stage / 'handoff.ready'
            args = [
                str(host), f'--{action}', '--parent', str(os.getpid()),
                '--expected-product', self.identity['productCode'], '--expected-version',
                self.identity['msiVersion'], '--project', str(project),
            ]
            if action == 'update':
                args.extend(['--expected-new-product', self.release['productCode'],
                             '--expected-new-version', self.release['msiVersion'],
                             '--expected-new-commit', self.release['commit'], '--notes', self.release['notes']])
            with ExitStack() as held:
                for path, digest in artifacts:
                    held.enter_context(hold_read(path))
                    with path.open('rb') as file:
                        if file_digest(file, 'sha256').hexdigest() != digest:
                            self._remove_stage()
                            raise ValueError('The verified update or maintenance program changed. Try again.')
                if ready.exists():
                    ready.unlink()
                process = subprocess.Popen(args, cwd=str(self.stage))
                deadline = time.monotonic() + 10
                while not ready.is_file():
                    if process.poll() is not None:
                        raise OSError('Setup could not start. Studio remains open.')
                    if time.monotonic() >= deadline:
                        process.terminate()
                        process.wait(timeout=5)
                        raise TimeoutError('Setup did not acknowledge the handoff. Studio remains open.')
                    time.sleep(.05)
            self.handoff = True

    def close(self):
        self.stop.set()
        if self.worker is not None:
            self.worker.join(HTTP_TIMEOUT + 1)
        if not self.handoff and (self.worker is None or not self.worker.is_alive()):
            self._remove_stage()
        with self.guard:
            self._end_operation()
