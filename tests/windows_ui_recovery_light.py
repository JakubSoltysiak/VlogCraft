"""Sample the owned empty editor during a real renderer restart; validate the pixel reader."""
import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import threading
import time

import psutil

from windows_workspace import session
from windows_recovery import get
from window_geometry import owned_window


user=ctypes.windll.user32
gdi=ctypes.windll.gdi32
user.FindWindowW.restype=wintypes.HWND
user.WindowFromPoint.argtypes=[wintypes.POINT]
user.WindowFromPoint.restype=wintypes.HWND
user.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
user.GetAncestor.restype=wintypes.HWND
user.GetDC.restype=wintypes.HDC
user.SetThreadDpiAwarenessContext.argtypes=[ctypes.c_void_p]
user.SetThreadDpiAwarenessContext.restype=ctypes.c_void_p
gdi.GetPixel.argtypes=[wintypes.HDC,ctypes.c_int,ctypes.c_int]
gdi.GetPixel.restype=wintypes.DWORD
gdi.CreateCompatibleDC.argtypes=[wintypes.HDC]
gdi.CreateCompatibleDC.restype=wintypes.HDC
gdi.CreateCompatibleBitmap.argtypes=[wintypes.HDC,ctypes.c_int,ctypes.c_int]
gdi.CreateCompatibleBitmap.restype=wintypes.HBITMAP
gdi.SelectObject.argtypes=[wintypes.HDC,wintypes.HGDIOBJ]
gdi.SelectObject.restype=wintypes.HGDIOBJ
gdi.BitBlt.argtypes=[wintypes.HDC,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,
                     wintypes.HDC,ctypes.c_int,ctypes.c_int,wintypes.DWORD]
gdi.DeleteDC.argtypes=[wintypes.HDC]
gdi.DeleteObject.argtypes=[wintypes.HGDIOBJ]


def read_grid(hwnd, fractions):
    # Read only points whose top-level visible owner is the study window.
    previous=user.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    bounds=wintypes.RECT()
    origin=wintypes.POINT()
    dc=user.GetDC(None)
    try:
        if not user.GetClientRect(wintypes.HWND(hwnd),ctypes.byref(bounds)) or not user.ClientToScreen(wintypes.HWND(hwnd),ctypes.byref(origin)):
            return None
        points=[wintypes.POINT(origin.x+round(bounds.right*fx),origin.y+round(bounds.bottom*fy))
                for fy in fractions for fx in fractions]
        if any(user.GetAncestor(user.WindowFromPoint(point),2)!=hwnd for point in points):
            return None
        first,last=points[0],points[-1]
        width,height=last.x-first.x+1,last.y-first.y+1
        memory=gdi.CreateCompatibleDC(dc)
        bitmap=gdi.CreateCompatibleBitmap(dc,width,height)
        old=gdi.SelectObject(memory,bitmap)
        try:
            if not gdi.BitBlt(memory,0,0,width,height,dc,first.x,first.y,0x00CC0020):
                return None
            values=[]
            for point in points:
                color=gdi.GetPixel(memory,point.x-first.x,point.y-first.y)
                if color==0xffffffff:
                    return None
                values.append((color&255,(color>>8)&255,(color>>16)&255))
            return values
        finally:
            gdi.SelectObject(memory,old)
            gdi.DeleteObject(bitmap)
            gdi.DeleteDC(memory)
    finally:
        user.ReleaseDC(None,wintypes.HDC(dc))
        if previous:
            user.SetThreadDpiAwarenessContext(ctypes.c_void_p(previous))


def watch(exe,project,start,stop,rows):
    title='VlogCraft Studio Development • '+project.stem
    while not stop.is_set():
        hwnd=user.FindWindowW(None,title)
        if hwnd:
            pid=wintypes.DWORD()
            user.GetWindowThreadProcessId(wintypes.HWND(hwnd),ctypes.byref(pid))
            try:
                if Path(psutil.Process(pid.value).exe())==exe:
                    values=read_grid(hwnd,(.36,.43,.50,.57,.64))
                    if values:
                        bright=sum(min(rgb)>=220 for rgb in values)/len(values)
                        rows.append([round(time.monotonic()-start,3),bright])
            except (OSError,psutil.NoSuchProcess):
                pass
        stop.wait(.025)


def run(exe, results):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR'] = str(results/'preferences')
    project = results/'Recovery lighting study.vlogcraft'
    startup=[]
    started=time.monotonic()
    stop=threading.Event()
    sampler=threading.Thread(target=watch,args=(exe.resolve(),project,started,stop,startup),daemon=True)
    sampler.start()
    try:
        with session(exe, results/'session', project_path=project, offline=True) as (page, process, _, errors):
            stop.set()
            sampler.join(timeout=10)
            origin = page.url.rstrip('/')
            browser_type = page.context.browser.browser_type
            endpoint = page._vlogcraft_cdp_endpoint
            hwnd = owned_window(process)
            epoch = get(origin, 'desktop/recovery')['epoch']
            # A small stationary calibration patch validates actual screen sampling.
            # Its RGB must be observed before any dark readings are treated as evidence.
            page.evaluate("""() => {const e=document.createElement('div');e.id='qaCalibration';
              e.style.cssText='position:fixed;left:45%;top:45%;width:10%;height:10%;background:#c8c8c8;z-index:2147483647';
              document.body.append(e)}""")
            pixel = None
            deadline = time.monotonic()+3
            while time.monotonic()<deadline:
                reading=read_grid(hwnd, (.5,))
                pixel=reading[0] if reading else (0,0,0)
                if all(abs(c-200)<=4 for c in pixel):
                    break
                time.sleep(.04)
            assert all(abs(c-200)<=4 for c in pixel), ('Window capture calibration', pixel)
            page.evaluate("document.getElementById('qaCalibration').remove()")
            page.evaluate('() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))')
            roles=[]
            for child in psutil.Process(process.pid).children(recursive=True):
                try:
                    if child.name().lower()=='msedgewebview2.exe' and '--type=renderer' in child.cmdline():
                        roles.append(child)
                except psutil.NoSuchProcess:
                    pass
            assert len(roles)==1
            samples=[]
            stop=threading.Event()
            sampler=threading.Thread(target=watch,args=(exe.resolve(),project,time.monotonic(),stop,samples),daemon=True)
            page._vlogcraft_intentional_detach=True
            sampler.start()
            try:
                roles[0].terminate()
                deadline=time.monotonic()+35
                while time.monotonic()<deadline:
                    status=get(origin,'desktop/recovery')
                    if status['epoch']>epoch and status['phase']=='ready':
                        break
                    time.sleep(.08)
                assert status['epoch']>epoch and status['phase']=='ready',status['phase']
                browser=browser_type.connect_over_cdp(endpoint,no_defaults=True)
                recovered=next(p for p in browser.contexts[0].pages if p.url.startswith(origin))
                recovered.wait_for_function("state?.desktop && state.assets.length===0")
            finally:
                stop.set()
                sampler.join(timeout=10)
            assert not errors,errors
    finally:
        stop.set()
        sampler.join(timeout=10)
    evidence={'calibration_rgb':pixel,'startup_bright_fraction_by_second':startup,'restart_bright_fraction_by_second':samples,'recovered':True}
    (results/'results.json').write_text(json.dumps(evidence,indent=2),encoding='utf8')
    for series in (startup,samples):
        assert len(series)>=3 and max(value for _,value in series)<.8,series


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    run(args.exe,args.results)
