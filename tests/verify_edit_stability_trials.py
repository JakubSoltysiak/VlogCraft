"""Verify retained ordinary installed P/C/C/P results without rerunning the renders."""
import json, subprocess, sys
from datetime import datetime
from fractions import Fraction
from pathlib import Path


def sha_media(path, stream, codec):
    args=['ffmpeg','-nostdin','-v','error','-i',str(path),'-map',stream,*codec,
          '-f','hash','-hash','sha256','-']
    return subprocess.check_output(args).decode().strip().split('=')[-1]


def collect(root, candidate_prefix='final'):
    all_rows=[]
    for group in ('p1',candidate_prefix+'-c1',candidate_prefix+'-c2','p2'):
        for folder in sorted((root/group).glob('*')):
            d=json.loads((folder/'timing.json').read_bytes())
            assert d['end_power']==d['start_power']=='AC'
            assert not d['fresh']['hit'] and d['cached']['hit']
            mp4=folder/'short.mp4'
            data=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                '-show_entries','stream=codec_name,profile,width,height,time_base,color_transfer,color_primaries,color_space,pix_fmt:frame=pts',
                '-show_frames','-of','json',str(mp4)]))
            s,=data['streams']
            assert (s['codec_name'],s['profile'],s['width'],s['height'],s['color_transfer'],s['color_primaries'],s['color_space'],s['pix_fmt'])==('hevc','Main 10',3840,2160,'smpte2084','bt2020','bt2020nc','yuv420p10le')
            assert [int(f['pts'])*Fraction(s['time_base']) for f in data['frames']]==[Fraction(i,60) for i in range(6)]
            status,=list(folder.glob('*.vlogcraft.data/**/status.json'))
            ticket=json.loads(status.read_bytes())
            assert ticket['status']['status']=='done'
            application=(datetime.fromisoformat(ticket['updated_utc'])-datetime.fromisoformat(ticket['started_utc'])).total_seconds()
            preview,=list(folder.glob('*.vlogcraft.data/**/'+d['fresh']['key']+'.mp4'))
            witness=dict(preview=sha_media(preview,'0:v:0',['-pix_fmt','rgb24','-fps_mode','passthrough']),
                         reference=d['reference_sha256'],video=d['decoded_sha256'],
                         audio=sha_media(mp4,'0:a:0',['-c:a','pcm_s16le']))
            all_rows.append(dict(group=group,mode=d['mode'],background_cpu=d['idle_sample_cpu_percent'],window=d['window_seconds'],
                            readiness=d['startup_media_seconds'],paused=d['reference_seconds'],fresh=d['fresh']['seconds'],
                            cached=d['cached']['seconds'],export=d['client_seconds'],application=application,
                            peak_private_mib=d['peak_private_mib'],processes=d['processes'],hashes=witness))
    assert len(all_rows)==8
    return all_rows


def require_identical(all_rows):
    for mode in ('combined','sharp'):
        rows=[r for r in all_rows if r['mode']==mode]
        assert len(rows)==4
        for key in ('preview','reference','video','audio'):
            assert len({r['hashes'][key] for r in rows}) == 1, (mode,key,'varies across trials')


if __name__=='__main__':
    rows=collect(Path(sys.argv[1]).resolve(), *sys.argv[3:]);Path(sys.argv[2]).write_text(json.dumps(rows,indent=2))
    require_identical(rows)
