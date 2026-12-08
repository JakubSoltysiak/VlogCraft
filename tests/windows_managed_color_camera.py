"""Bounded original-media smoke in the isolated editor. Retain only aggregate results."""
import argparse
from fractions import Fraction
import json
import os
import subprocess
from pathlib import Path
import tempfile
from unittest.mock import patch

import numpy as np

from windows_managed_color_delivery import (CURVE, SIDE_DATA, digest, probe_streams, project, run_media, save,
                                            server, session, settings, timed, timing, verify_aac,
                                            wait_for_startup)
from windows_grade_editor import decoded, image, ref
import color_management


def measure(exe, original, root, *, grade=None, library=None):
    root.mkdir(parents=True, exist_ok=False)
    initial = digest(original)
    asset = dict(id='original', name='Camera excerpt', kind='video', path=str(original), **server.probe(original))
    state = project([asset],640,360)
    rate = Fraction(60)
    pictures = 12
    state['name'] = 'Camera excerpt'
    state['output'].update(fps=str(rate), encoder='libx265', crf=15, preset='ultrafast')
    state['output']['color']['output'] = 'sdr'
    clip = state['tracks'][0]['clips'][0]
    clip.update(start=1, end=1+float(pictures/rate))
    reported_aspect = asset.get('sampleAspectRatio')
    if reported_aspect=='unknown':
        # The source has no SAR declaration. Select the editor's explicit
        # square-pixel interpretation for this disposable smoke project.
        clip['inputColor'] = {'profile':'source','range':'auto','pixelAspect':'square'}
    profile = color_management.interpretation(asset,clip)[-1]
    result = {'input_profile':profile,'source_dynamic_record_observed':asset['colorMetadata']['dynamicHDR10PlusDetected'],'source_sar':reported_aspect,'test_pixel_aspect':'square','source_size':[asset['width'],asset['height']],'pictures':pictures}
    presentations, audio = [], []
    for mode in ('neutral','active'):
        clip['managedGrade'] = {**(grade or settings(CURVE)), 'enabled':mode=='active'}
        if library:
            state['luts'] = library
        document = root/(mode+'.vlogcraft')
        save(document,timing.encode(state),server.validate_document)
        with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(root/(mode+'-preferences'))}):
            with session(exe,root/(mode+'-session'),offline=True,project_path=document) as (page,host,_,errors):
                wait_for_startup(page,host.pid)
                reference = image(ref(page,6))
                presentations.append(reference)
                result[mode] = timed(page,host,root,mode,'render')
                assert not errors,errors
        delivered = root/(mode+'.mp4')
        video,sound = probe_streams(delivered)['streams']
        assert int(video['nb_frames'])==pictures and Fraction(video['avg_frame_rate'])==rate
        assert video['codec_name']=='hevc' and video['pix_fmt']=='yuv420p'
        assert [video[k] for k in ('color_primaries','color_space','color_transfer')]==['bt709']*3
        frames=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0',
                          '-show_frames','-of','json',delivered]))['frames']
        assert len(frames)==pictures and all(
            item.get('side_data_type')!=SIDE_DATA for frame in frames for item in frame.get('side_data_list',[]))
        assert [int(frame['pts'])*Fraction(video['time_base']) for frame in frames]==[i/rate for i in range(pictures)]
        with tempfile.TemporaryDirectory(dir=root) as scratch:
            audio.append(verify_aac(delivered,sound,timing.sample_at(pictures,rate),
                                    Path(scratch)/'checked.wav',run_media,lambda:False))
        received = decoded(delivered,6,(reference.shape[1],reference.shape[0]))
        error = float(np.abs(received.astype(float)-reference).mean())
        assert error<7,error
        result[mode]['reference_export_mae_rgb8'] = error
        receipt=json.loads((root/(mode+'-session')/'process-ownership.json').read_bytes())
        assert receipt['remaining_owned_processes']==receipt['job_members_at_cleanup']==0
    assert digest(original)==initial and audio[0]==audio[1]
    delta = float(np.abs(presentations[0].astype(float)-presentations[1]).mean())
    assert delta>0,delta
    result.update(active_neutral_mean_difference=delta,original_unchanged=True,
                  audio_endpoint_samples=audio[0]['audio_endpoint_samples'],identical_aac_and_presented_pcm=True)
    (root/'summary.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result),flush=True)


if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    for name in ('exe','original','results'):
        args.add_argument(name,type=Path)
    p=args.parse_args()
    measure(p.exe.resolve(),p.original.resolve(),p.results.resolve())
