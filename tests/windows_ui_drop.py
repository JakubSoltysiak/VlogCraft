"""Link a real fragmented MP4 across the 4 GiB offset boundary in the installed WebView."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import threading
import time

from windows_installer_welcome import controls, windows
from test_studio import mark_sparse
from project_store import io_path
from windows_workspace import session


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def sparse_camera(folder, *, deep=False):
    seed=folder/'fragments.mp4'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i','testsrc2=s=320x180:r=60:d=2',
                    '-f','lavfi','-i','sine=frequency=600:sample_rate=48000:duration=2',
                    '-c:v','libx264','-preset','ultrafast','-g','60','-sc_threshold','0','-c:a','aac',
                    '-movflags','+empty_moov+default_base_moof+frag_keyframe+skip_trailer','-shortest',str(seed)],check=True)
    data=seed.read_bytes()
    off=0
    fragments=[]
    while off<len(data):
        size,kind=struct.unpack_from('>I4s',data,off)
        assert 8<=size<=len(data)-off,(size,kind)
        if kind==b'moof':
            fragments.append(off)
        off+=size
    assert len(fragments)>=2
    split=fragments[1]
    source=folder
    if deep:
        while len(str(source))<285:
            source=source/'Generated Windows long path segment'
        source=io_path(source)
        source.mkdir(parents=True,exist_ok=False)
    path=folder/'Wide address study.mp4'
    path.touch(exist_ok=False)
    mark_sparse(path)
    gap=(9<<29)+4096
    with path.open('r+b') as out:
        out.write(data[:split])
        out.write(struct.pack('>I4sQ',1,b'free',gap))
        out.seek(split+gap)
        out.write(data[split:])
    if deep:
        path=path.rename(source/path.name)
    return seed,path


def observe_drop_close(process, receipt):
    """Answer only the owned editor's explicit stop-active-jobs question."""
    user=ctypes.WinDLL('user32',use_last_error=True)
    user.GetDlgCtrlID.argtypes=[wintypes.HWND]
    user.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
    deadline=time.monotonic()+18
    while process.poll() is None and time.monotonic()<deadline:
        for hwnd in windows(process.pid):
            title=ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(wintypes.HWND(hwnd),title,256)
            if title.value in ('Save failed','Close project'):
                receipt['unexpected_save_question']=True
                return
            if title.value!='Background work':
                continue
            children=controls(wintypes.HWND(hwnd))
            if not any(text=='Stop active jobs and close this project?' for _,_,text in children):
                continue
            ok=next((handle for handle,kind,_ in children
                     if kind=='Button' and user.GetDlgCtrlID(wintypes.HWND(handle))==1),None)
            if ok:
                receipt['confirmed_stop_active_jobs']=bool(user.PostMessageW(wintypes.HWND(ok),0x00F5,0,0))
                return
        time.sleep(.05)


def run(exe,folder,*,ole=False,deep=False):
    folder=folder.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(folder/'preferences')
    seed,asset=sparse_camera(folder,deep=deep)
    original=digest(asset)
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v','-show_packets',
             '-show_entries','packet=pts_time,pos','-of','json',str(asset)]))
    last=info['packets'][-1]
    assert int(last['pos'])>2**32 and len(info['packets'])==120
    def frame(path):
        return subprocess.check_output(['ffmpeg','-nostdin','-v','error','-i',str(path),'-ss','1.75',
                '-frames:v','1','-pix_fmt','rgb24','-f','rawvideo','-'])
    comparison=frame(seed)
    assert len(comparison)==320*180*3 and frame(asset)==comparison
    project=folder/'Window and drop study.vlogcraft'
    receipt={'confirmed_stop_active_jobs':False,'unexpected_save_question':False}
    with session(exe,folder/'session',project_path=project,offline=True) as (page,process,_,errors):
        if ole:
            from window_geometry import owned_window
            from window_visibility import request_focus
            hwnd=owned_window(process);assert request_focus(hwnd)
            x,y=page.evaluate("""()=>{const r=$('mediaLibrary').getBoundingClientRect();
                 return [(r.left+r.width*.5)/innerWidth,(r.top+r.height*.66)/innerHeight]}""")
            bounds=folder/'WindowsFileDrop.exe'
            compiler=Path(os.environ['WINDIR'])/'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
            subprocess.run([compiler,'/nologo','/target:exe','/reference:System.Windows.Forms.dll',
                            '/reference:System.Drawing.dll','/out:'+str(bounds),
                            Path(__file__).with_name('WindowsFileDrop.cs')],check=True)
            drop_name=os.path.realpath(asset) if not deep else str(asset).removeprefix('\\\\?\\')
            try:
                output=subprocess.run([bounds,str(hwnd),str(x),str(y),drop_name],timeout=12,
                                      capture_output=True,text=True)
            except subprocess.TimeoutExpired as e:
                if b'Owned drag source pressed' in (e.stdout or b'') and ctypes.windll.user32.GetAsyncKeyState(1)&0x8000:
                    ctypes.windll.user32.mouse_event(4,0,0,0,0)
                raise
            receipt['windows_ole']=output.stdout.strip()
            assert output.returncode==0,(output.returncode,output.stdout,output.stderr)
        else:
            dev=page.context.new_cdp_session(page)
            drop=dict(items=[],files=[str(asset)],dragOperationsMask=1)
            for event in ('dragEnter','dragOver','drop'):
                dev.send('Input.dispatchDragEvent',dict(type=event,x=250,y=190,data=drop))
        page.wait_for_function('state.assets.length===1 && !!sel()',timeout=25000)
        linked=page.evaluate('state.assets[0]')
        assert io_path(linked['path']).samefile(asset) and linked['size']==asset.stat().st_size
        if deep:assert len(str(asset))>260
        assert not list((folder/(project.name+'.data')/'media').iterdir())
        page.locator('#previewSource').select_option('original')
        page.evaluate("seek(1.75)")
        page.wait_for_function("""()=>{const v=document.querySelector('#previewLayers video');
          return v?.readyState>=2 && !v.seeking && new URL(v.currentSrc).searchParams.get('proxy')==='0'
            && Math.abs(v.currentTime-1.75)<.05}""",timeout=30000)
        assert not errors,errors
        jobs=page.evaluate("request('jobs')")
        receipt['active_at_last_seek']=sorted(k for k,v in jobs.items()
            if isinstance(v,dict) and v.get('status')=='rendering')
        (folder/'import-and-seek.json').write_text(json.dumps({'bytes':asset.stat().st_size,
            'source_sha256':original,'late_picture_matches':True,'close':receipt}),encoding='utf8')
        def watch():
            try:observe_drop_close(process,receipt)
            except Exception as error:receipt['observer_error']=repr(error)
        observer=threading.Thread(target=watch,daemon=True)
        observer.start()
    observer.join(2)
    assert not observer.is_alive() and 'observer_error' not in receipt and not receipt['unexpected_save_question'],receipt
    assert digest(asset)==original
    report=dict(file_bytes=asset.stat().st_size,source_path_characters=len(str(asset)),last_video_packet_offset=int(last['pos']),pictures=120,
                late_picture_matches=True,source_sha256=original,no_copy=True,close=receipt)
    (folder/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('--ole',action='store_true',help='Use native Windows OLE FileDrop with an owned destination')
    parser.add_argument('--deep',action='store_true',help='Place only the generated source beyond normal MAX_PATH')
    args=parser.parse_args()
    run(args.exe,args.results,ole=args.ole,deep=args.deep)
