"""Use the rendered Development Setup controls against a disposable installation."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

import psutil

from windows_development_install import CODE, DAILY, DEV, shortcuts
from windows_installer_welcome import capture, click, run as welcome, wait_controls, windows
from windows_release import msi_properties, related_products, sha256

DAILY_CODE = '{09FA364C-4D7B-4B43-A1CF-7D82A0B62F02}'
PROGRAMS = Path(os.environ['LOCALAPPDATA'])/'Programs'


def channel_state(name, family):
    executable = PROGRAMS/name/'VlogCraftStudio.exe'
    return {'products': related_products(family), 'shortcuts': shortcuts(name),
            'exe_sha256': sha256(executable) if executable.is_file() else None}


def assert_development(package, present):
    identity = msi_properties(package)
    assert identity['UpgradeCode'] == CODE and identity['ProductName'] == DEV
    expected = [identity['ProductCode']] if present else []
    assert related_products(CODE) == expected


def run_setup(setup, folder, name, first, action, page, finish, *, expected, resize=False, launch=False,
              no_desktop=False):
    env = dict(os.environ, VLOGCRAFT_PREFERENCES_DIR=str(folder/'launch-preferences')) if launch else None
    proc = subprocess.Popen([str(setup)], cwd=setup.parent, env=env)
    report = {}
    try:
        hwnd, button = wait_controls(proc.pid, texts=(first,), button=action)
        if resize:
            assert ctypes.windll.user32.SetWindowPos(hwnd, None, 0, 0, 730, 559, 0x2 | 0x4)
            report['smaller_window'] = capture(hwnd, folder/f'{name}-resized.png', check=None)
        if button:
            if no_desktop:
                hwnd, choice = wait_controls(proc.pid, button='Create a desktop shortcut')
                click(hwnd, choice)
            report['ready'] = capture(hwnd, folder/f'{name}-ready.png', check=None)
            click(hwnd, button)
        if page:
            hwnd, _ = wait_controls(proc.pid, texts=(page,))
            report['progress'] = capture(hwnd, folder/f'{name}-progress.png', check=None)
        text, button = finish
        hwnd, button = wait_controls(proc.pid, texts=(text,), button=button, timeout=180)
        report['result'] = capture(hwnd, folder/f'{name}-result.png', check=None)
        click(hwnd, button)
        report['exit'] = proc.wait(timeout=20)
        assert report['exit'] == expected, report
        if launch:
            report['launched'] = verify_launch(proc.pid, folder/'launch-preferences')
        return report
    finally:
        if proc.poll() is None:
            # Ask the exact owned wizard to close and let Windows Installer settle.
            for hwnd in windows(proc.pid):
                ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)
            proc.wait(timeout=180)


def verify_launch(parent, prefs):
    path = PROGRAMS/DEV/'VlogCraftStudio.exe'
    project = prefs/'Projects'/'My film.vlogcraft'
    deadline = time.monotonic()+35
    while time.monotonic() < deadline:
        for process in psutil.process_iter(['exe', 'ppid']):
            image = process.info['exe']
            if image and Path(image) == path and process.info['ppid'] == parent and project.is_file():
                found = windows(process.pid)
                if found:
                    for hwnd in found:
                        ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)
                    process.wait(timeout=25)
                    return True
        time.sleep(.1)
    raise AssertionError('Launch Studio did not open the target editor and a disposable project')


def cancel_repair(setup, folder):
    proc = subprocess.Popen([str(setup)], cwd=setup.parent)
    try:
        hwnd, button = wait_controls(proc.pid, texts=('Maintain this installation',), button='Repair')
        click(hwnd, button)
        hwnd, cancel = wait_controls(proc.pid, texts=('Repairing Studio', 'Copying new files'), button='Cancel', timeout=35)
        click(hwnd, cancel)
        hwnd, close = wait_controls(proc.pid, texts=('Operation cancelled', 'original installation state was verified'),
                                    button='Close', timeout=120)
        result = capture(hwnd, folder/'transaction-cancelled.png', check=None)
        click(hwnd, close)
        result['exit'] = proc.wait(timeout=20)
        assert result['exit'] == 1602
        return result
    finally:
        if proc.poll() is None:
            for hwnd in windows(proc.pid):
                ctypes.windll.user32.PostMessageW(hwnd, 0x10, 0, 0)
            proc.wait(timeout=180)


def exercise(setup, package, folder, stage, no_desktop=False):
    assert setup.resolve(strict=True).parent == package.resolve(strict=True).parent
    folder.mkdir(parents=True, exist_ok=False)
    daily = channel_state(DAILY, DAILY_CODE)
    report = {}
    try:
        if stage == 'repair':
            assert_development(package, True)
            original = channel_state(DEV, CODE)
            missing_folder = folder/'missing'
            missing_folder.mkdir()
            missing_setup = Path(shutil.copy2(setup, missing_folder/setup.name)).resolve()
            report['missing_package'] = run_setup(
                missing_setup, folder, 'missing-payload', 'Maintain this installation', 'Repair', None,
                ('Setup cannot find its Windows Installer package', 'Close'), expected=1603, resize=True,
            )
            assert channel_state(DEV, CODE) == original
            # This exact package-owned Development resource is disposable. Repair
            # must reconstruct it from the paired MSI while preserving registration.
            asset = PROGRAMS/DEV/'_internal'/'web'/'branding'/'vlogcraft-32.png'
            before = sha256(asset)
            asset.unlink()
            report['offline_repair'] = run_setup(
                setup, folder, 'repair', 'Maintain this installation', 'Repair', 'Repairing Studio',
                ('Repair complete', 'Done'), expected=0,
            )
            assert sha256(asset) == before and channel_state(DEV, CODE) == original
        elif stage == 'clean':
            assert_development(package, False)
            welcome(setup, package, folder/'welcome')
            report['clean_install'] = run_setup(
                setup, folder, 'clean', 'Welcome to Setup', 'Install', 'Installing Studio',
                ('Installation complete', 'Launch Studio'), expected=0, launch=True, no_desktop=no_desktop,
            )
            assert_development(package, True)
            expected = str(PROGRAMS/DEV/'VlogCraftStudio.exe')
            assert shortcuts(DEV) == [expected, '-' if no_desktop else expected]
            report['desktop_shortcut_created'] = not no_desktop
        elif stage == 'cancel-repair':
            assert_development(package, True)
            original = channel_state(DEV, CODE)
            report['cancel_repair'] = cancel_repair(setup, folder)
            assert channel_state(DEV, CODE) == original
        else:
            raise ValueError('Unknown Setup qualification stage')
    finally:
        report['daily_unchanged'] = channel_state(DAILY, DAILY_CODE) == daily
        (folder/'setup-lifecycle.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        assert report['daily_unchanged']
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('setup', 'msi', 'results'):
        parser.add_argument(argument, type=Path)
    parser.add_argument('--stage', choices=('repair', 'clean', 'cancel-repair'), required=True)
    parser.add_argument('--no-desktop', action='store_true', help='Deselect the desktop shortcut during clean Setup')
    args = parser.parse_args()
    print(json.dumps(exercise(args.setup.resolve(), args.msi.resolve(), args.results.resolve(), args.stage,
                              args.no_desktop), indent=2))
