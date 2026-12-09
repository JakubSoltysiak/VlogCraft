"""Ordinary installed #35 control and integrated practical rendering measurements."""
import argparse
from fractions import Fraction
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import traceback
import numpy as np
import psutil
import grading
import timing
from windows_edit_stability_timing import trial
from windows_managed_rgb_delivery import write_chart
from verify_edit_stability_trials import sha_media


def crossed():
    size=65
    b,g,r=np.indices((size,size,size))
    # Every output changes; the blue face switches with all three cell indices.
    vals=np.stack((.75*r/64+.25*b/64,.75*g/64+.25*r/64,
                   np.where((r+2*g+3*b)%5<2,.0625,.90625)),axis=-1).astype('<f4')
    data=io.StringIO()
    np.savetxt(data,vals.reshape(-1,3),fmt='%.9g',header='LUT_3D_SIZE 65',comments='')
    return grading.import_cube(data.getvalue(),'Cross-channel 65.cube')


def make(doc,mode,charts,camera):
    if mode=='long':
        assert psutil.virtual_memory().available>=5*2**30 and shutil.disk_usage(doc.parent).free>=12*2**30
        s=timing.decode(json.loads(camera.read_bytes()))
        s['output'].update(width=960,height=540)
        s['output']['color']['output']='hdr10'
        c,=[c for t in s['tracks'] for c in t['clips']]
        assert c['kind']=='video' and c['managedGrade']['enabled']
        c['end']=c['start']+6
        assert s['assets'][0]['duration']>=c['end'] and timing.rate(s['output']['fps'])==60
    else:
        s=write_chart(charts/'hdr',doc,'combined' if mode=='cross' else mode,frames=6)
        if mode!='cross':return
        ident,entry=crossed();c=next(c for t in s['tracks'] for c in t['clips'] if c['id']=='subject')
        c['managedGrade']['lut']['id']=ident;s['luts']={ident:entry}
    doc.write_text(json.dumps(timing.encode(s)),encoding='utf8')


def verify(folder,mode):
    d=json.loads((folder/'timing.json').read_bytes());mp4=folder/'short.mp4';count=360 if mode=='long' else 6
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v','-show_entries',
        'stream=width,height,time_base,codec_name,profile,pix_fmt,color_range,color_transfer,color_primaries,color_space:frame=pts',
        '-show_frames','-of','json',mp4]))
    s,=probe['streams'];assert (s['width'],s['height'])==((960,540) if mode=='long' else (3840,2160))
    assert tuple(s[k] for k in ('codec_name','profile','pix_fmt','color_range','color_transfer','color_primaries','color_space'))==('hevc','Main 10','yuv420p10le','tv','smpte2084','bt2020','bt2020nc')
    assert [int(f['pts'])*Fraction(s['time_base']) for f in probe['frames']]==[Fraction(i,60) for i in range(count)]
    audio=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','a:0',
        '-show_entries','stream=codec_name,time_base,start_pts,duration_ts,sample_rate,channels,channel_layout',
        '-of','json',mp4]))['streams'][0]
    endpoint=Fraction(int(audio['duration_ts']))*Fraction(audio['time_base'])*48000
    assert (audio['codec_name'],audio['sample_rate'],audio['channels'],int(audio['start_pts']),endpoint)==('aac','48000',2,0,count*800),audio
    cached,=folder.glob('*.vlogcraft.data/**/'+d['fresh']['key']+'.mp4')
    # The uncompressed picture and PCM hashes are independent of MP4 creation time.
    receipt=dict(mode=mode,pictures=count,audio_endpoint_samples=int(endpoint),preview=sha_media(cached,'0:v:0',['-pix_fmt','rgb24','-fps_mode','passthrough']),
                 pcm=sha_media(mp4,'0:a:0',['-c:a','pcm_s16le']),video=d['decoded_sha256'],reference=d['reference_sha256'])
    (folder/'witness.json').write_text(json.dumps(receipt,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('exe','charts','camera','dest'):p.add_argument(k,type=Path)
    p.add_argument('modes',nargs='+',choices=['combined','sharp','cross','long'])
    a=p.parse_args()
    failed=[]
    for i,m in enumerate(a.modes):
        folder=a.dest.resolve()/f'{i+1}-{m}'
        try:
            trial(a.exe.resolve(),a.charts.resolve(),folder,m,
                  make_project=lambda doc,mode:make(doc,mode,a.charts.resolve(),a.camera.resolve()),
                  preview_timeout=480 if m=='long' else 150,retain_reference=True,observe_late_startup=m=='long')
            verify(folder,m)
        except Exception:
            failed.append(m)
            folder.mkdir(parents=True,exist_ok=True)
            (folder/'attempt-error.log').write_text(traceback.format_exc(),encoding='utf8')
            traceback.print_exc()
    if failed:raise SystemExit('Incomplete fixtures: '+', '.join(failed))
