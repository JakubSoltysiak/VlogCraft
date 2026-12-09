"""Verify late SDR pictures and AAC from the original timeline and write owner audition WAVs."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import wave

from measure_practical_audio import load
from original_timeline_audio import encode_aac, render_pcm, verify_aac
from hdr10plus_bitstream import probe_streams
import mastering_dsp
import preview_dependencies
import render_engine
import timing


def execute(command,cwd):
    subprocess.run(command,cwd=cwd,check=True,stdin=subprocess.DEVNULL,stderr=subprocess.PIPE)


def verify(fixture,reference,root,*,dense_tail=False):
    root.mkdir(parents=True,exist_ok=False)
    state=load(fixture/('Over-limit.vlogcraft' if dense_tail else 'Admitted.vlogcraft'))
    rate=timing.rate(state['output']['fps'])
    first,last=(3640,3720) if dense_tail else (3240,3480)
    a,b=timing.sample_at(first,rate),timing.sample_at(last,rate)
    pcm=root/'late.wav'
    receipt=render_pcm(state,first,last,pcm,root,execute,lambda:False)
    if dense_tail:
        from unittest.mock import patch
        reference=root/'unpartitioned.wav'
        with patch.object(mastering_dsp,'PARTITION_INPUTS',80):
            execute(mastering_dsp.command(state,0,mastering_dsp.bounds(state),reference,
                                          graph_path=root/'unpartitioned.ffgraph'),root)
    with wave.open(str(reference),'rb') as original,wave.open(str(pcm),'rb') as rendered:
        original.setpos(a)
        assert original.readframes(b-a)==rendered.readframes(b-a)
    _,picture=preview_dependencies.project(state,first,last,640)
    clip=root/'pictures.mp4'
    render_engine.render_range(picture,float(first/rate),float(last/rate),clip,root,'preview',
                               runner=execute,picture_only=True)
    audio=root/'sound.m4a'
    encode_aac(pcm,audio,execute,root)
    out=root/'late.mp4'
    execute(['ffmpeg','-v','error','-i',clip,'-i',audio,'-map','0:v','-map','1:a',
             '-c','copy','-video_track_timescale','120000','-movie_timescale','120000',out],root)
    streams=probe_streams(out)['streams']
    video=next(x for x in streams if x['codec_type']=='video')
    assert int(video['nb_frames'])==last-first
    delivery=verify_aac(out,next(x for x in streams if x['codec_type']=='audio'),b-a,
                        root/'decoded.wav',execute,lambda:False)
    meters=[mastering_dsp.verify_peak(p,-1) for p in (pcm,out)]
    assert receipt['samples_per_channel']==delivery['audio_endpoint_samples']==b-a
    original_hashes=json.loads((fixture/'hashes.json').read_bytes())
    assert all(sha256((fixture/n).read_bytes()).hexdigest()==v for n,v in original_hashes.items())
    result=dict(frames=last-first,samples_per_channel=b-a,canonical_sha256=receipt['pcm_sha256'],
                decoded_sha256=delivery.get('decoded_pcm_sha256'),canonical=meters[0],decoded=meters[1],
                original_hashes=len(original_hashes))
    if dense_tail:
        print(json.dumps({**result,'audible_clips':65,'range':[first,last]}))
        return
    # Short listening pair shares the exact edit, source material and manual gain.
    unprocessed=deepcopy(state)
    unprocessed['output'].pop('mastering')
    for track in unprocessed['tracks']:
        track.pop('mastering',None)
        for c in track['clips']:
            c.pop('mastering',None)
    stop=timing.sample_at(360,rate)
    execute(mastering_dsp.command(unprocessed,0,stop,root/'Before.wav',
                                  graph_path=root/'before.ffgraph'),root)
    with wave.open(str(reference),'rb') as src,wave.open(str(root/'After.wav'),'wb') as dst:
        dst.setparams(src.getparams())
        dst.writeframes(src.readframes(stop))
    print(json.dumps({**result,'audition_seconds':stop/48000}))


def location_listening(fixture, camera, root, *, offset=2):
    """Make a local audition pair using an owner-supplied location recording, offline."""
    from practical_audio_fixture import analyze
    import server
    streams = probe_streams(camera)['streams']
    if not any(s.get('codec_type') == 'audio' and s.get('channels') in (1, 2) for s in streams):
        raise ValueError('The selected listening recording needs a mono or stereo audio stream')
    audio = next(s for s in streams if s.get('codec_type') == 'audio' and s.get('channels') in (1, 2))
    root.mkdir(exist_ok=False)
    def digest():
        with camera.open('rb') as original:
            from hashlib import file_digest
            return file_digest(original, 'sha256').digest()
    before = digest()
    location = root/'location.wav'
    execute(['ffmpeg','-nostdin','-v','error','-ss',str(offset),'-i',camera,'-t','13',
             '-map',f"0:{audio['index']}",'-vn','-sn','-dn','-map_metadata','-1','-c:a','pcm_s16le',location],root)
    state=load(fixture/'Admitted.vlogcraft')
    _,picture,music,voice,air=state['tracks']
    picture['clips']=[]
    rate=timing.rate(state['output']['fps'])
    frames=360
    endpoint=timing.sample_at(frames,rate)
    seconds=float(frames/rate)
    voice['clips']=voice['clips'][:6]
    for track in (music,air):
        track['clips'][0]['end']=seconds
    asset=dict(id='field-sound',name='Location audio',path=str(location),kind='audio',**server.probe(location))
    if asset.get('audioChannels') not in (1,2) or asset['duration']<seconds:
        raise ValueError('The listening example needs at least twelve seconds of mono or stereo location audio')
    field_meter=mastering_dsp.verify_peak(location,24)
    if field_meter['truePeakDbtp'] is None:
        raise ValueError('The selected location audio is silent')
    state['assets'].append(asset)
    air['clips'][0].update(assetId=asset['id'],volume=.48)
    bed=music['clips'][0]
    bed['mastering']['normalization']=analyze(state,'clip',bed['id'],'normalization',
                                              dict(targetLufs=-18,peakLimitDbtp=-2,maxGainDb=9))
    opts=dict(sourceId=voice['id'],depthDb=9,thresholdDb=-32,attackMs=60,holdMs=80,releaseMs=200)
    music['mastering']['duck']=analyze(state,'track',music['id'],'duck',opts)
    untouched=deepcopy(music['clips'][0]['keys'])
    neutral=deepcopy(state)
    neutral['output'].pop('mastering')
    for track in neutral['tracks']:
        track.pop('mastering',None)
        for c in track['clips']:
            c.pop('mastering',None)
    readings={}
    for name, mix in [('Before',neutral),('After',state)]:
        path=root/(name+'.wav')
        execute(mastering_dsp.command(mix,0,endpoint,path,graph_path=root/(name+'.ffgraph')),root)
        readings[name]=mastering_dsp.verify_peak(path,-1 if name=='After' else 24)
        with wave.open(str(path),'rb') as out:
            assert out.getnframes()==endpoint
    assert untouched==neutral['tracks'][2]['clips'][0]['keys'] and before==digest()
    print(json.dumps(dict(listening_readings=readings,field_meter=field_meter,duck_regions=music['mastering']['duck']['regions'],
                          preserved_original=True,samples_per_channel=endpoint,human_listening=False)))


def check_installed_monitor(capture,reference):
    with wave.open(str(reference),'rb') as continuous:
        for route in ('original','proxy'):
            folder=capture/route
            observed=json.loads((folder/'events.json').read_bytes())['renderer_trace']
            ranges={row['program']['id']:row['program'] for row in observed if row.get('program')}
            results=[]
            for key,window in ranges.items():
                path=folder/'p.vlogcraft.data'/'preview-cache'/(key+'.mp4')
                if not path.is_file():
                    results.append(dict(first=window['start'],last=window['end'],evicted=True))
                    continue
                a,b=(timing.sample_at(window[k],timing.rate('30000/1001')) for k in ('start','end'))
                pcm=subprocess.check_output(['ffmpeg','-v','error','-i',path,'-map','0:a:0','-f','s16le','-'])
                continuous.setpos(a)
                assert len(pcm)==(b-a)*4 and pcm==continuous.readframes(b-a),(route,window['start'],window['end'])
                if window.get('pcm'):
                    with wave.open(str(path.with_suffix('.wav')),'rb') as scheduled:
                        assert scheduled.getnframes()==window['pcm']==b-a and scheduled.readframes(b-a)==pcm
                results.append(dict(first=window['start'],last=window['end'],samples=b-a,sha256=sha256(pcm).hexdigest()))
            assert any(r.get('samples') for r in results)
            print(json.dumps(dict(route=route,installed_monitor_ranges=results)))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ['fixture','reference','output']:
        p.add_argument(name,type=Path)
    p.add_argument('--location-audio',type=Path)
    p.add_argument('--captured-session',type=Path)
    p.add_argument('--dense-tail',action='store_true',help='Verify the tail crossing the 65-contributor edit')
    args=p.parse_args()
    verify(args.fixture.resolve(),args.reference.resolve(),args.output.resolve(),dense_tail=args.dense_tail)
    if args.location_audio:
        location_listening(args.fixture.resolve(),args.location_audio.resolve(),args.output.resolve()/'private-listening')
    if args.captured_session:
        check_installed_monitor(args.captured_session.resolve(),args.reference.resolve())
