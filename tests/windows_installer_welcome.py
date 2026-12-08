"""Capture the development MSI's actual welcome window; cancel before any install action."""
import argparse
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import time

from PIL import ImageGrab
from windows_release import msi_properties
from windows_development_install import CODE, DEV, related_products

user = ctypes.windll.user32
CALLBACK = ctypes.WINFUNCTYPE(wintypes.BOOL,wintypes.HWND,wintypes.LPARAM)


def windows(pid, include_owned_dialogs=False):
    found=[]
    def visit(hwnd,_):
        owner=wintypes.DWORD()
        user.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
        if owner.value==pid and user.IsWindowVisible(hwnd):
            title=ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd,title,256)
            if DEV in title.value or include_owned_dialogs:
                found.append(hwnd)
        return True
    user.EnumWindows(CALLBACK(visit),0)
    return found


def controls(hwnd):
    found=[]
    def child(handle,_):
        if user.IsWindowVisible(handle):
            title=ctypes.create_unicode_buffer(512);kind=ctypes.create_unicode_buffer(90)
            user.GetWindowTextW(handle,title,len(title));user.GetClassNameW(handle,kind,len(kind))
            found.append((handle,kind.value,title.value.replace('&','').strip()))
        return True
    user.EnumChildWindows(hwnd,CALLBACK(child),0)
    return found


def painted_welcome(image):
    """Require the branded rail, colored mark, light body and painted body text."""
    small=image.convert('RGB').resize((160,110))
    rail=list(small.crop((5,8,47,89)).getdata())
    body=list(small.crop((55,8,150,86)).getdata())
    return (sum(max(px)<42 for px in rail)>len(rail)*.45
            and sum(max(px)-min(px)>55 for px in rail)>25
            and sum(min(px)>212 for px in body)>len(body)*.50
            and sum(max(px)<145 for px in body)>55)


def run(package,folder):
    package=package.resolve(strict=True)
    identity=msi_properties(package)
    assert identity['ProductName']==DEV and identity['UpgradeCode'].upper()==CODE and not related_products(CODE)
    folder=folder.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    exe=Path(os.environ['SystemRoot'])/'System32/msiexec.exe'
    proc=subprocess.Popen([str(exe),'/i',str(package),'REBOOT=ReallySuppress','/l*v',str(folder/'wizard.private.log')])
    deadline=time.monotonic()+35
    captured=False
    previous=None
    try:
        while time.monotonic()<deadline and proc.poll() is None:
            for hwnd in windows(proc.pid,captured):
                items=controls(hwnd)
                visible=tuple((t,bool(user.IsWindowEnabled(wintypes.HWND(h)))) for h,k,t in items if k=='Button')
                if visible!=previous:
                    print('Wizard controls',visible,flush=True)
                    previous=visible
                def button(words):
                    return next((h for h,k,t in items if k=='Button' and t.lower() in words and user.IsWindowEnabled(wintypes.HWND(h))),None)
                cancel=button({'cancel','anuluj'})
                if not captured and cancel and button({'next','next >','dalej','dalej >'}):
                    # The welcome controls can be enabled before Windows has painted
                    # the bitmap and text. Wait for content before dismissing the page.
                    user.RedrawWindow(wintypes.HWND(hwnd),None,None,0x0181)
                    frame=ImageGrab.grab(window=hwnd)
                    if not painted_welcome(frame):
                        continue
                    frame.save(folder/'welcome.png')
                    captured=True
                    # Deliver the standard button command to the MSI dialog after it is ready.
                    # WM_CLOSE can hide the installer frame without cancelling its action.
                    parent=user.GetParent(wintypes.HWND(cancel))
                    control_id=user.GetDlgCtrlID(wintypes.HWND(cancel))
                    assert user.PostMessageW(wintypes.HWND(parent),0x0111,control_id,wintypes.HWND(cancel))
                elif captured and button({'yes','tak'}):
                    user.PostMessageW(wintypes.HWND(button({'yes','tak'})),0x00f5,0,0)
                elif captured and button({'finish','zakończ'}):
                    user.PostMessageW(wintypes.HWND(button({'finish','zakończ'})),0x00f5,0,0)
            time.sleep(.15)
        assert captured and proc.poll()==1602,(captured,proc.poll())
    finally:
        if proc.poll() is None:
            # This client has never received Next/Install. Terminate only its exact PID.
            proc.terminate();proc.wait(timeout=10)
    assert not related_products(CODE)
    print('Welcome captured; Cancel returned 1602 and the development product is absent.')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('msi',type=Path)
    parser.add_argument('folder',type=Path)
    args=parser.parse_args()
    run(args.msi,args.folder)
