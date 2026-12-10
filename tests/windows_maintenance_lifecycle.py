"""Qualify an installed Development editor's signed update and registered uninstall."""
import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import urlopen

from playwright.sync_api import sync_playwright
import psutil

from windows_development_install import CODE, DAILY, DEV, shortcuts
from windows_installer_welcome import capture, click, wait_controls, windows
from windows_release import related_products, sha256
from windows_session import session
from windows_setup_lifecycle import channel_state, DAILY_CODE, PROGRAMS

EXE = PROGRAMS/DEV/'VlogCraftStudio.exe'
STAGING = Path(os.environ['LOCALAPPDATA'])/'VlogCraft'/'Maintenance'/'development'


@contextmanager
def feed(receipt, envelope, port):
    build = json.loads(receipt.read_bytes())
    paths = {'/'+info['name']: receipt.parent/info['name'] for info in build['artifacts'].values()}
    control = {'mode': 'normal', 'requests': []}

    class Publisher(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            path = urlsplit(self.path).path
            supplied = envelope if path == '/updates.json' else paths.get(path)
            if supplied is None:
                self.send_error(404)
                return
            control['requests'].append(path)
            self.send_response(200)
            self.send_header('Content-Length', str(supplied.stat().st_size))
            self.end_headers()
            altered = supplied.suffix == '.msi' and control['mode'] == 'corrupt'
            try:
                with supplied.open('rb') as file:
                    while chunk := file.read(128*1024):
                        if altered:
                            chunk = bytes([chunk[0] ^ 1])+chunk[1:]
                            altered = False
                        self.wfile.write(chunk)
                        if supplied.suffix == '.msi' and control['mode'] == 'slow':
                            time.sleep(.025)
            except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                pass

    with ThreadingHTTPServer(('127.0.0.1', port), Publisher) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield control
        finally:
            server.shutdown()
            worker.join(timeout=4)


def panel(page):
    page.set_default_timeout(12000)
    page.locator('#menuHelp').click()
    direct = page.get_by_role('menuitem', name='Updates and uninstall…')
    if direct.count():
        direct.click()
    else:
        page.locator('#helpBtn').click()
        page.locator('#openMaintenance').click()
    page.locator('#maintenanceInstalled').wait_for(state='visible')
    page.wait_for_function("document.getElementById('maintenanceInstalled').textContent.includes('build')")


def dismiss_panel(page):
    page.locator('#maintenanceClose').click()
    if page.locator('#helpModal').is_visible():
        page.locator('#helpModal [data-close="helpModal"]').click()


def status(page, message, timeout=15000):
    page.wait_for_function("text=>document.getElementById('maintenanceStatus').textContent.includes(text)",
                           arg=message, timeout=timeout)


def owned_setup(name):
    deadline = time.monotonic()+25
    while time.monotonic() < deadline:
        for process in psutil.process_iter(['exe']):
            image = process.info['exe']
            if image and Path(image).name == name and Path(image).is_relative_to(STAGING):
                return process
        time.sleep(.05)
    raise AssertionError('The verified Studio operation did not start its staged Setup executable')


def finish_setup(process, folder, prefix, heading):
    hwnd, done = wait_controls(process.pid, texts=(heading,), button='Done', timeout=180)
    evidence = capture(hwnd, folder/f'{prefix}-complete.png', check=None)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x101000, False, process.pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        click(hwnd, done)
        assert kernel.WaitForSingleObject(handle, 20000) == 0, 'Setup did not exit after Done'
        exit_code = wintypes.DWORD()
        assert kernel.GetExitCodeProcess(handle, ctypes.byref(exit_code))
        evidence['exit'] = exit_code.value
    finally:
        kernel.CloseHandle(handle)
    assert evidence['exit'] == 0, evidence
    return evidence


def reattach(automation, endpoint, original, project):
    limit = time.monotonic()+60
    owned = None
    while time.monotonic() < limit:
        owned = next((process for process in psutil.process_iter(['exe', 'cmdline'])
                      if process.pid != original and process.info['exe'] and Path(process.info['exe']) == EXE and
                      str(project) in (process.info['cmdline'] or [])), None)
        if owned:
            try:
                with urlopen(endpoint+'/json/list', timeout=1) as response:
                    if any(target['url'].startswith('http://127.0.0.1:') for target in json.load(response)):
                        break
            except OSError:
                pass
        time.sleep(.1)
    if not owned:
        raise AssertionError('Setup did not reopen the exact saved project in the new editor')
    browser = automation.chromium.connect_over_cdp(endpoint, timeout=15000, no_defaults=True)
    page = browser.contexts[0].pages[0]
    page.wait_for_function("typeof state!=='undefined'&&state?.desktop&&recoveryAckSequence>=0",timeout=45000)
    return page, owned


def close_owned_editor(process):
    for hwnd in windows(process.pid):
        ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)
    process.wait(25)


def verify_installed(product, receipt):
    assert related_products(CODE) == [product]
    identity = json.loads((EXE.parent/'_internal'/'installation.json').read_bytes())
    assert identity['productCode'] == product and sha256(EXE) == receipt.get('editorHash', sha256(EXE))
    for field in ('channel', 'build', 'commit', 'msiVersion', 'productCode'):
        assert identity[field] == receipt[field], field
    return identity


def update(prior, bundle, envelope, folder, port, smoke=False):
    current = json.loads(prior.read_bytes())
    candidate = json.loads(bundle.read_bytes())
    assert current['upgradeCode'] == candidate['upgradeCode'] == CODE
    assert current['channel'] == candidate['channel'] == 'development' and current['build'] != candidate['build']
    identity = verify_installed(current['productCode'], current)
    assert identity['updatePolicy']['url'] == f'http://127.0.0.1:{port}/updates.json'
    project = folder/'Retained project.vlogcraft'
    evidence = {}
    with feed(bundle, envelope, port) as publisher, sync_playwright() as automation:
        with session(EXE, folder/'before-update', offline=True, project_path=project, automation=automation) as (page, host, _, errors):
            panel(page)
            page.get_by_role('button', name='Check for updates').click()
            status(page, 'An authenticated build is available')
            assert f'build {candidate["build"]}' in page.locator('#maintenanceVersion').inner_text()
            page.screenshot(path=folder/'editor-update-review.png')
            if not smoke:
                exercise_download_failures(page, publisher, current, evidence)
            download = 'Download update' if smoke else 'Retry download'
            page.get_by_role('button', name=download).click()
            status(page, 'are verified', 90000)
            if not smoke:
                exercise_update_ownership(page, folder, automation, evidence)
            before = sha256(project)
            endpoint = page._vlogcraft_cdp_endpoint
            page.get_by_role('button', name='Restart and update…').click()
            page._vlogcraft_intentional_detach = True
            proceed = 'Restart and update' if smoke else 'Discard draft and continue'
            page.get_by_role('button', name=proceed, exact=True).click()
            proc = owned_setup(candidate['artifacts']['setup']['name'])
            stage = Path(proc.info['exe']).parent
            hwnd, _ = wait_controls(proc.pid, texts=('Updating Studio', 'Installed → proposed'))
            evidence['progress'] = capture(hwnd, folder/'setup-update-progress.png', check=None)
            evidence['completed'] = finish_setup(proc, folder, 'setup-update', 'Update complete')
            installed = verify_installed(candidate['productCode'], candidate)
            page, restarted = reattach(automation, endpoint, host.pid, project)
            try:
                panel(page)
                assert f'build {installed["build"]}' in page.locator('#maintenanceInstalled').inner_text()
                assert page.evaluate('state.name') == 'Retained project' and sha256(project) == before
                page.get_by_role('button', name='Check for updates').click()
                status(page, 'up to date')
                page.screenshot(path=folder/'editor-update-reopened.png')
            finally:
                close_owned_editor(restarted)
            assert not errors, errors
            evidence['stage_reclaimed'] = not stage.exists()
            assert evidence['stage_reclaimed']
    evidence['requests'] = publisher['requests']
    evidence['project_preserved_reopened'] = True
    return evidence


def exercise_download_failures(page, publisher, current, evidence):
    publisher['mode'] = 'slow'
    page.get_by_role('button', name='Download update').click()
    page.locator('#maintenanceProgress').wait_for(state='visible')
    page.get_by_role('button', name='Cancel update').click()
    status(page, 'Update cancelled')
    evidence['download_cancelled_without_changes'] = related_products(CODE) == [current['productCode']]
    assert evidence['download_cancelled_without_changes']
    publisher['mode'] = 'corrupt'
    page.get_by_role('button', name='Check for updates').click()
    status(page, 'An authenticated build is available')
    page.get_by_role('button', name='Download update').click()
    status(page, 'failed verification', 90000)
    evidence['corrupt_payload_rejected'] = related_products(CODE) == [current['productCode']]
    assert evidence['corrupt_payload_rejected']
    publisher['mode'] = 'normal'


def exercise_update_ownership(page, folder, automation, evidence):
    with session(EXE, folder/'concurrent-update', offline=True, automation=automation) as (other, _, _, _):
        panel(other)
        other.get_by_role('button', name='Check for updates').click()
        status(other, 'already handling maintenance')
        evidence['concurrent_operation_excluded'] = True
    dismiss_panel(page)
    page.locator('[data-tab="project"]').click()
    page.locator('#sequenceAspect').select_option('custom')
    page.locator('#sequenceWidth').fill('1198')
    panel(page)
    page.get_by_role('button', name='Restart and update…').click()
    assert page.locator('#maintenanceDraft').is_visible()
    page.get_by_role('button', name='Go back').click()
    dismiss_panel(page)
    assert page.locator('#sequenceWidth').input_value() == '1198'
    evidence['draft_preserved_after_back'] = True
    panel(page)


def uninstall(bundle, folder):
    candidate = json.loads(bundle.read_bytes())
    assert candidate['upgradeCode'] == CODE and candidate['channel'] == 'development'
    verify_installed(candidate['productCode'], candidate)
    project = folder/'Retained project.vlogcraft'
    before = sha256(project)
    report = {}
    with sync_playwright() as automation, session(
        EXE, folder/'before-uninstall', offline=True, project_path=project, automation=automation
    ) as (page, _, _, errors):
        panel(page)
        page.get_by_role('button', name='Uninstall…', exact=True).click()
        page.get_by_role('button', name='Go back').click()
        assert related_products(CODE) == [candidate['productCode']]
        dismiss_panel(page)
        transfer = page.evaluate("request('upload/start','POST',{name:'owned-transfer.mp4',size:1024})")
        panel(page)
        page.get_by_role('button', name='Uninstall…', exact=True).click()
        page.get_by_role('button', name='Continue to uninstall', exact=True).click()
        status(page, 'Finish or cancel active')
        report['blocked_by_active_import'] = True
        dismiss_panel(page)
        page.evaluate("id=>request('upload/cancel','POST',{id})", transfer['id'])
        with session(EXE, folder/'other-window', offline=True, automation=automation):
            panel(page)
            page.get_by_role('button', name='Uninstall…', exact=True).click()
            page.get_by_role('button', name='Continue to uninstall', exact=True).click()
            status(page, 'Close the other')
            report['blocked_by_other_window'] = True
            dismiss_panel(page)
        panel(page)
        page.get_by_role('button', name='Uninstall…', exact=True).click()
        page.screenshot(path=folder/'editor-uninstall-confirmation.png')
        page._vlogcraft_intentional_detach = True
        page.get_by_role('button', name='Continue to uninstall', exact=True).click()
        proc = owned_setup('VlogCraftMaintenance.exe')
        stage = Path(proc.info['exe']).parent
        hwnd, button = wait_controls(proc.pid, texts=('Uninstall '+DEV+'?', 'Your files are kept'), button='Uninstall')
        report['confirmation'] = capture(hwnd, folder/'setup-uninstall-confirmation.png', check=None)
        click(hwnd, button)
        hwnd, _ = wait_controls(proc.pid, texts=('Uninstalling Studio',))
        report['progress'] = capture(hwnd, folder/'setup-uninstall-progress.png', check=None)
        report['completed'] = finish_setup(proc, folder, 'setup-uninstall', 'Uninstall complete')
        assert not errors, errors
    report['stage_name'] = stage.name
    report['staged_payloads_removed'] = not tuple(stage.glob('*.msi')) and not (stage/'handoff.ready').exists()
    assert report['staged_payloads_removed']
    report['registration_removed'] = not related_products(CODE) and not EXE.exists() and shortcuts(DEV) == ['-', '-']
    report['project_retained'] = sha256(project) == before
    assert report['registration_removed'] and report['project_retained']
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('update', 'uninstall'))
    parser.add_argument('receipt', type=Path)
    parser.add_argument('results', type=Path)
    parser.add_argument('--previous', type=Path)
    parser.add_argument('--signed-feed', type=Path)
    parser.add_argument('--port', type=int, default=18473)
    parser.add_argument('--smoke', action='store_true', help='Repeat the installed signed upgrade and reopen')
    args = parser.parse_args()
    folder = args.results.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    daily = channel_state(DAILY, DAILY_CODE)
    with patch.dict(os.environ, {'VLOGCRAFT_PREFERENCES_DIR': str(folder/'retained-preferences')}):
        if args.stage == 'update':
            assert args.previous and args.signed_feed
            result = update(args.previous.resolve(), args.receipt.resolve(), args.signed_feed.resolve(),
                            folder, args.port, args.smoke)
        else:
            result = uninstall(args.receipt.resolve(), folder)
    result['daily_unchanged'] = channel_state(DAILY, DAILY_CODE) == daily
    (folder/f'{args.stage}-receipt.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    assert result['daily_unchanged']
    print(json.dumps(result, indent=2))
