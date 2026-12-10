"""Capture the built Setup welcome at the active Windows scale and cancel with Escape."""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import time

from PIL import ImageGrab

from windows_release import msi_properties, related_products

user = ctypes.WinDLL('user32', use_last_error=True)
user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
user.SendMessageTimeoutW.argtypes = (
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT,
    wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
)
user.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user.GetDpiForWindow.argtypes = (wintypes.HWND,)
user.GetForegroundWindow.restype = wintypes.HWND
CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


def controls(hwnd):
    found = []
    def child(handle, _):
        if user.IsWindowVisible(handle):
            value = ctypes.create_unicode_buffer(4096)
            result = ctypes.c_size_t()
            user.SendMessageTimeoutW(handle, 0xD, len(value), ctypes.addressof(value), 2, 200, ctypes.byref(result))
            kind = ctypes.create_unicode_buffer(96)
            user.GetClassNameW(handle, kind, len(kind))
            found.append((handle, kind.value, value.value.replace('&', '').strip()))
        return True
    user.EnumChildWindows(hwnd, CALLBACK(child), 0)
    return found


def windows(pid):
    found = []
    def visit(hwnd, _):
        owner = wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True
    user.EnumWindows(CALLBACK(visit), 0)
    return found


def focus(hwnd):
    if user.GetForegroundWindow() == hwnd:
        return
    user.keybd_event(0x12, 0, 0, 0)
    user.SetForegroundWindow(hwnd)
    user.keybd_event(0x12, 0, 2, 0)
    assert user.GetForegroundWindow() == hwnd, 'The built Setup window did not receive foreground focus'


def key(hwnd, code):
    focus(hwnd)
    user.keybd_event(code, 0, 0, 0)
    user.keybd_event(code, 0, 2, 0)


def click(hwnd, handle):
    focus(hwnd)
    rect = wintypes.RECT()
    assert user.GetWindowRect(handle, ctypes.byref(rect))
    assert user.SetCursorPos((rect.left + rect.right)//2, (rect.top + rect.bottom)//2)
    user.mouse_event(0x2, 0, 0, 0, 0)
    user.mouse_event(0x4, 0, 0, 0, 0)


def painted_welcome(image):
    """Require a black workspace, colored approved mark and painted readable content."""
    small = image.convert('RGB').resize((240, 190))
    client = small.crop((8, 24, 232, 179)).get_flattened_data()
    brand = small.crop((4, 2, 35, 38)).get_flattened_data()
    body = small.crop((8, 40, 232, 137)).get_flattened_data()
    return (sum(max(px) < 40 for px in client) > len(client) * .75
            and sum(max(px) - min(px) > 40 for px in brand) > 15
            and sum(min(px) > 90 for px in body) > 50
            and sum(min(px) > 210 for px in client) < len(client) * .12)


def wait_controls(pid, *, texts=(), button=None, timeout=40):
    deadline = time.monotonic() + timeout
    last = []
    while time.monotonic() < deadline:
        for hwnd in windows(pid):
            items = controls(hwnd)
            last = [text for _, _, text in items if text]
            control = next((h for h, kind, text in items if text == button and 'button' in kind.lower()
                            and user.IsWindowEnabled(h)), None)
            if all(any(expected in text for text in last) for expected in texts) and (not button or control):
                return hwnd, control
        time.sleep(.06)
    raise AssertionError(f'No painted Setup page with {texts}, {button}. Visible controls {last}')


def capture(hwnd, path, *, check=painted_welcome):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        user.RedrawWindow(hwnd, None, None, 0x0181)
        frame = ImageGrab.grab(window=hwnd)
        if check is None or check(frame):
            frame.save(path)
            return {'dpi': user.GetDpiForWindow(hwnd), 'width': frame.width, 'height': frame.height}
        time.sleep(.13)
    raise AssertionError('The built Setup did not paint its expected black theme, mark and text')


def run(setup, package, folder):
    setup = setup.resolve(strict=True)
    package = package.resolve(strict=True)
    identity = msi_properties(package)
    code = identity['UpgradeCode']
    assert identity['ProductName'] in ('VlogCraft Studio Development', 'VlogCraft Studio')
    assert not related_products(code), 'Welcome check requires an uninstalled target channel'
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    proc = subprocess.Popen([str(setup)], cwd=setup.parent)
    try:
        hwnd, _ = wait_controls(proc.pid, texts=('Welcome to Setup', 'Installation folder', 'Create a desktop shortcut'), button='Install')
        report = capture(hwnd, folder/'welcome.png')
        key(hwnd, 0x09)
        report['keyboard_tab'] = True
        key(hwnd, 0x1B)
        report['exit_code'] = proc.wait(timeout=20)
        assert report['exit_code'] == 1602, report
    finally:
        if proc.poll() is None:
            # Install was never invoked. Retire only the exact test-owned Setup PID.
            proc.terminate()
            proc.wait(timeout=10)
    assert not related_products(code)
    (folder/'welcome.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('Black Setup welcome captured; Escape returned 1602 and the target channel is absent.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('setup', type=Path)
    parser.add_argument('msi', type=Path)
    parser.add_argument('folder', type=Path)
    args = parser.parse_args()
    run(args.setup, args.msi, args.folder)
