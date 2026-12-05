"""Generated 124.124 s stereo editing study; all media stays in the output directory."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import wave

import numpy as np

ROOT = Path(os.environ.get('VLOGCRAFT_STUDY_SOURCE', Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT))
import mastering_analysis
import server
import timing

RATE = timing.rate('30000/1001')
FRAMES = 3720


def seconds(frame):
    return float(frame / RATE)


def generate_media(folder, speech):
    # Non-repeating stereo broadband texture provides a continuous correlation reference.
    for name, hz in [('Ambience',48000), ('Music',44100)]:
        rng = np.random.default_rng(4137)
        with wave.open(str(folder/(name+'.wav')), 'wb') as out:
            out.setparams((2,2,hz,0,'NONE','PCM'))
            for sec in range(125):
                t = sec + np.arange(hz)/hz
                if name == 'Ambience':
                    values = rng.normal(0,.04,(hz,2))
                else:
                    notes = np.array([220,277.18,329.63,246.94])[np.floor(t/2).astype(int)%4]
                    values = np.column_stack([.13*np.sin(2*np.pi*t*notes) + .05*np.sin(2*np.pi*t*330),
                                              .12*np.sin(2*np.pi*t*notes) + .05*np.sin(2*np.pi*t*440)])
                values[(t>=seconds(1770))&(t<seconds(1785))] = 0
                out.writeframes(np.rint(values*32767).astype('<i2').tobytes())
    subprocess.run(['ffmpeg','-nostdin','-v','error','-f','lavfi','-i',
        'color=c=olive:s=320x180:r=30000/1001','-frames:v',str(FRAMES+4),'-c:v','libx264',
        '-threads','2','-preset','ultrafast','-g','60',folder/'Picture.mp4'],check=True)
    subprocess.run(['ffmpeg','-v','error','-stream_loop','-1','-i',speech,'-t','14','-af',
        'aresample=44100','-ac','1',folder/'Foreground.wav'],check=True)


def analyze(state, scope, target, mode, options):
    jobs = mastering_analysis.Jobs()
    try:
        context = ('practical-fixture',0)
        receipt = jobs.start(state,dict(scope=scope,target=target,mode=mode,options=options),context)
        job = jobs.find(receipt['id'],context)
        if job.thread:
            job.thread.join(180)
        result = job.snapshot()
        if result['status'] != 'complete':
            raise RuntimeError(result['message'])
        return result['result']['recipe']
    finally:
        jobs.close()


def make(folder, speech):
    folder.mkdir(parents=True,exist_ok=False)
    if speech is None:
        speech=folder/'Narration.wav'
        env={**os.environ,'VLOGCRAFT_STUDY_NARRATION':str(speech)}
        command = """Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
    $voice.SetOutputToWaveFile($env:VLOGCRAFT_STUDY_NARRATION)
    $voice.Speak('The morning ferry passes the lighthouse. We pause on the beach, then follow the path toward the hillside. In the distance, waves break on the rocks.')
} finally { $voice.Dispose() }"""
        subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',command],env=env,check=True)
    generate_media(folder,speech)
    state=server.default_state()
    state['name']='Audio practical study'
    state['output'].update(width=320,height=180,fps='30000/1001',encoder='libx264',preset='ultrafast')
    assets={}
    for name,ext in [('Picture','mp4'),('Music','wav'),('Foreground','wav'),('Ambience','wav')]:
        path=folder/(name+'.'+ext)
        assets[name]=dict(id=name,name=path.name,path=str(path),kind='video' if ext=='mp4' else 'audio',
                          **server.probe(path))
    state['assets']=list(assets.values())
    _,picture,music,voice=state['tracks']
    air={**deepcopy(music),'id':'air','name':'Ambience','clips':[]}
    state['tracks'].append(air)
    def add(track, asset, at, frames, source=0, **extra):
        clip=server.default_clip(assets[asset],seconds(at))
        clip.update(id=f'{asset}{at}',position=seconds(at),start=seconds(source),end=seconds(source+frames),**extra)
        track['clips'].append(clip)
        return clip
    add(picture,'Picture',0,FRAMES)
    bed=add(music,'Music',0,FRAMES,volume=.72,fadeIn=.25,fadeOut=.5,
            keys={'volume':[dict(time=0,value=.65,mode='linear'),dict(time=85,value=.92,mode='linear')]})
    add(air,'Ambience',0,FRAMES)
    for i in range(62):
        source=10+(i*29)%280
        c=add(voice,'Foreground',60*i,60,source,fadeIn=.02,fadeOut=.04)
        if i==29:  # silence in all stems in the deliberate gap, keeping this clip as a contributor
            c['end']=seconds(source+30)
        c['mastering']={'version':1,'compressor':dict(thresholdDb=-21,ratio=2.5,attackMs=15,
                          releaseMs=180,kneeDb=6,makeupDb=0)}
        if i==56:
            c['transitionIn']=dict(kind='equal-power',frames=12,**{'from':voice['clips'][-2]['id']})
    bed['mastering']={'version':1,'normalization':analyze(state,'clip',bed['id'],'normalization',
                        dict(targetLufs=-18,peakLimitDbtp=-2,maxGainDb=9))}
    music['mastering']={'version':1,'duck':analyze(state,'track',music['id'],'duck',
          dict(sourceId=voice['id'],depthDb=9,thresholdDb=-32,attackMs=60,holdMs=80,releaseMs=200))}
    state['output']['mastering']={'version':1,'limiter':{'ceilingDbtp':-1}}
    from project_store import save
    def write(label, project):
        save(folder/(label+'.vlogcraft'),timing.encode(project),server.validate_document)
    write('Admitted',state)
    native=deepcopy(state)
    native['tracks'][3]['clips'][56].pop('transitionIn')
    write('Native',native)
    # A split increases graph inputs by one without adding a simultaneous voice.
    boundary=deepcopy(state)
    original=boundary['tracks'][3]['clips'][-1]
    tail=deepcopy(original)
    tail.update(id='foreground-tail',position=seconds(FRAMES-30),start=original['start']+seconds(30))
    original['end']=tail['start']
    boundary['tracks'][3]['clips'].append(tail)
    write('Over-limit',boundary)
    files=[*folder.glob('*.wav'),*folder.glob('*.mp4'),*folder.glob('*.vlogcraft')]
    (folder/'hashes.json').write_text(json.dumps({p.name:sha256(p.read_bytes()).hexdigest() for p in files},indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    parser.add_argument('speech',nargs='?',type=Path,help='Local offline-generated or licensed speech WAV')
    args=parser.parse_args()
    make(args.out.resolve(),args.speech.resolve() if args.speech else None)
