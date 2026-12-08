"""Link a real fragmented MP4 across the 4 GiB offset boundary in the installed WebView."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess


from test_studio import mark_sparse
from windows_workspace import session


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def sparse_camera(folder):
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
    path=folder/'Wide address study.mp4'
    path.touch(exist_ok=False)
    mark_sparse(path)
    gap=(9<<29)+4096
    with path.open('r+b') as out:
        out.write(data[:split])
        out.write(struct.pack('>I4sQ',1,b'free',gap))
        out.seek(split+gap)
        out.write(data[split:])
    return seed,path


def run(exe,folder):
    folder=folder.resolve()
    folder.mkdir(parents=True,exist_ok=False)
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(folder/'preferences')
    seed,asset=sparse_camera(folder)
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
    with session(exe,folder/'session',project_path=project,offline=True) as (page,_,__,errors):
        dev=page.context.new_cdp_session(page)
        drop=dict(items=[],files=[str(asset)],dragOperationsMask=1)
        for event in ('dragEnter','dragOver','drop'):
            dev.send('Input.dispatchDragEvent',dict(type=event,x=250,y=190,data=drop))
        page.wait_for_function('state.assets.length===1 && !!sel()',timeout=25000)
        linked=page.evaluate('state.assets[0]')
        assert Path(linked['path'])==asset and linked['size']==asset.stat().st_size
        assert not list((folder/(project.name+'.data')/'media').iterdir())
        page.locator('#previewSource').select_option('original')
        page.evaluate("seek(1.75)")
        page.wait_for_function("""()=>{const v=document.querySelector('#previewLayers video');
          return v?.readyState>=2 && !v.seeking && new URL(v.currentSrc).searchParams.get('proxy')==='0'
            && Math.abs(v.currentTime-1.75)<.05}""",timeout=30000)
        assert not errors,errors
    assert digest(asset)==original
    report=dict(file_bytes=asset.stat().st_size,last_video_packet_offset=int(last['pos']),pictures=120,
                late_picture_matches=True,source_sha256=original,no_copy=True)
    (folder/'results.json').write_text(json.dumps(report,indent=2),encoding='utf8')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('results',type=Path)
    args=parser.parse_args()
    run(args.exe,args.results)
