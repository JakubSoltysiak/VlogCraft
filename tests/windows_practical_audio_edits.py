"""Exercise an installed mastering edit across the former cumulative input limit."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sys
import time

from windows_audio_mastering import command, session


def browser_clock_proof(page):
    return page.evaluate("""async () => {
      const rate=48000, starts=[0,1601,3203], seek=97;
      const output=new OfflineAudioContext(2,5120,rate);
      const clock=new ProgrammeAudioTransport(output,output.destination);
      const pattern=(sample,channel)=>((sample*13+channel*23)%199-99)/128;
      const ranges=[0,1].map(i=>{
        const first=starts[i],last=starts[i+1];
        const pcm=output.createBuffer(2,last-first,rate);
        for(let ch=0;ch<2;ch++){
          const samples=pcm.getChannelData(ch);
          for(let index=first;index<last;index++)samples[index-first]=pattern(index,ch);
        }
        return {firstSample:first,lastSample:last,start:first/rate,end:last/rate,pcm};
      });
      clock.start(ranges[0],seek/rate);
      if(!clock.append(ranges[1]))throw Error('The Web Audio transport skipped a ready range');
      const delay=Math.round(clock.scheduled[0].when*rate);
      const result=await output.startRendering();
      let differences=0;
      for(let channel=0;channel<2;channel++){
        const samples=result.getChannelData(channel);
        for(let index=0;index<samples.length;index++){
          const original=index-delay+seek;
          const expected=index<delay||original>=starts[2]?0:pattern(original,channel);
          if(samples[index]!==expected)differences++;
        }
      }
      return {rate,samplesPerChannel:starts[2]-seek,differences};
    }""")


def dense_delivery(page,root):
    from hdr10plus_bitstream import probe_streams
    from mastering_dsp import verify_peak
    from original_timeline_audio import verify_aac
    from timing import rate, sample_at
    from verify_practical_audio_delivery import execute

    path=root/'dense-edit.mp4'
    frames, fps = page.evaluate('[frameIndex(duration()), state.output.fps]')
    assert frames==3720
    response=page.evaluate("path => request('export','POST',{path})", str(path))
    assert response['started'],response
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        status=page.evaluate("request('jobs').then(j=>j.export)")
        if status['status']!='rendering':
            break
        page.wait_for_timeout(120)
    assert status['status']=='done' and path.is_file() and not status.get('cleanupWarning'),status
    streams=probe_streams(path)['streams']
    picture=next(stream for stream in streams if stream['codec_type']=='video')
    audio=next(stream for stream in streams if stream['codec_type']=='audio')
    assert int(picture['nb_frames'])==frames
    count=sample_at(frames,rate(fps))
    pcm=verify_aac(path,audio,count,root/'dense-decoded.wav',execute,lambda:False)
    meter=verify_peak(path,-1)
    return {'frames':frames,'samples_per_channel':count,'decoded_pcm_sha256':pcm['decoded_pcm_sha256'],**meter}


def study(exe,fixture,root,*,verify_delivery=False):
    root.mkdir(exist_ok=False,parents=True)
    os.environ['VLOGCRAFT_PREFERENCES_DIR']=str(root/'prefs')
    study=root/'Boundary.vlogcraft'
    src=fixture/'Native.vlogcraft'
    digest=sha256(src.read_bytes()).digest()
    shutil.copyfile(src,study)
    def playable(page):
        page.evaluate('flushSave()')
        page.locator('#masteringAdmission').wait_for(state='hidden')
    with session(exe,root/'edit',project_path=study,offline=True) as (page,_,__,errors):
        playable(page)
        page.evaluate("()=>{select(state.tracks[3].clips.at(-1).id);seek(atFrame(3690));}")
        before=page.evaluate('JSON.stringify(state.tracks)')
        command(page,'Edit','Split at playhead')
        playable(page)
        split=page.evaluate('JSON.stringify(state.tracks)')
        command(page,'Edit','Undo')
        playable(page)
        assert page.evaluate('JSON.stringify(state.tracks)')==before
        command(page,'Edit','Redo')
        playable(page)
        assert page.evaluate('JSON.stringify(state.tracks)')==split
        mute=page.locator('[data-track-action="muted"][data-track="air"]')
        mute.click()
        playable(page)
        mute.click()
        playable(page)
        assert page.evaluate('JSON.stringify(state.tracks)')==split
        page.evaluate('openExport()')
        assert page.locator('#exportMasteringAdmission').is_hidden()
        page.locator('[data-close="exportModal"]').first.click()
        assert not errors,errors
    with session(exe,root/'reopen',project_path=study,offline=True) as (page,_,__,errors):
        playable(page)
        assert page.evaluate("typeof ProgrammeAudioTransport==='function'"), 'Packaged programme audio script was not served'
        assert page.evaluate("state.tracks[3].clips.length")==63
        assert page.evaluate("hasMastering()&&state.tracks[2].clips[0].keys.volume.length===2")
        page.select_option('#playbackEngine','rendered')
        page.evaluate('seek(atFrame(3700))')
        page.wait_for_function('renderedCurrent?.firstFrame===3600 && renderedCurrent?.pcm?.length>0')
        assert page.input_value('#playbackEngine')=='rendered'
        clock=browser_clock_proof(page)
        assert clock['differences']==0,clock
        page.select_option('#playbackEngine','native')
        page.wait_for_function('nativeState.prepared && !nativeState.seeking && nativeState.ack?.queued>0')
        assert page.input_value('#playbackEngine')=='native'
        delivery=None
        if verify_delivery:
            page.evaluate('nativeStop()')
            delivery=dense_delivery(page,root)
            assert not list(root.glob('.vlogcraft_*')), 'Dense delivery retained worker or publication scratch'
            assert not list((root/'Boundary.vlogcraft.data'/'export-ownership').iterdir()), 'Dense delivery retained a lease or catalog entry'
        assert not errors,errors
    assert sha256(src.read_bytes()).digest()==digest
    print(json.dumps(dict(edit_64_to_65=True,reopen=True,undo_redo=True,mute_unmute=True,
                          native_pcm=True,composited_pcm=True,export_admitted=True,original_intact=True,
                          browser_clock=clock,delivery=delivery)))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('exe','fixture','root'):
        parser.add_argument(name,type=Path)
    parser.add_argument('--verify-delivery',action='store_true',help='Render and check the full 65-contributor edit')
    args=parser.parse_args()
    study(args.exe.resolve(),args.fixture.resolve(),args.root.resolve(),verify_delivery=args.verify_delivery)
