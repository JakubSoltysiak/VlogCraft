"""Compare a fresh transport start with replay after EOS on the same visible host."""
import argparse
import json
from pathlib import Path
import time

from display_layout import actual_display
from native_playback import SETUP, browser_clock_sample, startup_summary
from phase3b_stall_campaign import conditions
from window_geometry import alignment
from window_visibility import WindowVisibility
from windows_session import session


def measure(exe, media, results):
    results = results.resolve()
    results.mkdir(parents=True, exist_ok=False)
    starts = []
    initial = conditions()
    assert initial['ac'] is True
    with session(exe, results, offline=True) as (page, process, _, errors):
        source = page.evaluate("paths=>request('import','POST',{paths,autoProxy:false})",
                               [str((media/f'h264-4k60-{i}.mp4').resolve()) for i in range(3)])
        assert not source['errors']
        page.evaluate(SETUP, {'assets':source['assets'], 'seconds':4, 'cut':.5})
        page.evaluate("""()=>{state.output.fps='60/1';const res=$('programResolution');
            if(!Array.from(res.options).some(o=>o.value==='3840'))res.add(new Option('Benchmark','3840'));
            res.value='3840';save();return flushSave();}""")
        actual_display(page, process)
        opened = time.perf_counter_ns()
        page.select_option('#playbackEngine','native')
        page.wait_for_function('nativeState.metrics?.completed_frames>0', timeout=30000)
        geometry = alignment(page, process)
        assert max(geometry['absolute_error_pixels'])<=3
        with WindowVisibility(process, 'visible') as visible:
            for kind in ('first-open','replay-after-end'):
                _, before = browser_clock_sample(page, '()=>{nativeState.completionTrace={};return {now:performance.now()}}')
                page.evaluate('nativePlayPause()')
                first_observed = None
                worker = {}
                deadline = time.monotonic()+35
                while time.monotonic()<deadline:
                    state = page.evaluate("""()=>({now:performance.now(),playing:isPlaying,
                        generation:nativeState.generation, metrics:nativeState.metrics,
                        samples:nativeState.ack?.samples,underruns:nativeState.ack?.underruns})""")
                    metrics = state['metrics'] or {}
                    prep = metrics.get('startup_preparation') or {}
                    if prep.get('generation') == state['generation'] and prep.get('frame') == 0:
                        worker = prep
                    same_run = metrics.get('completed_generation') == state['generation']
                    completed_frame = metrics.get('completed_sequence_frame', 0)
                    if first_observed is None and same_run and state['playing'] and 0 < completed_frame < 239:
                        first_observed = state['now']
                    if not state['playing']:
                        break
                    page.wait_for_timeout(40)
                assert state['samples']==192000 and state['underruns']==0 and not state['playing']
                sample, after = browser_clock_sample(page, """()=>({now:performance.now(),
                    trace:nativeState.completionTrace,bench_start_ms:null})""")
                row = startup_summary(sample, before, after, worker, page._vlogcraft_project_ready_ns, opened, {})
                call = sample['trace']['play_call_ms']
                assert first_observed is not None, 'No advancing completed frame observed for this transport'
                starts.append({'start':kind, 'samples':state['samples'], 'underruns':state['underruns'],
                               'first_advancing_status_observed_ms':round(first_observed-call,3),
                               'audio_and_display':row['relative_to_transport_request_ms'],
                               'first_advancing_sequence_frame':row['first_advancing_sequence_frame'],
                               'first_advance_is_next_frame':row['first_advance_is_next_frame'],
                               'through_first_backward_cut_skips':row['through_cut_skips'],
                               'readiness_wait_ms':(row['transport_readiness'] or {}).get('wait_ms'),
                               'calibration_bound_ms':row['browser_qpc_calibration_bound_ms']})
            condition = visible.finish()
            assert condition['condition_held'] and not errors
    owners = json.loads((results/'process-ownership.json').read_bytes())
    assert owners['remaining_owned_processes']==0
    final = conditions()
    assert final == initial
    result = {'starts':starts, 'display_and_power':initial, 'native_surface_px':geometry['actual_client_pixels'][2:],
              'dpi':geometry['window_dpi'], 'visible':condition['condition_held'], 'survivors':0}
    (results/'transport-starts.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ('executable','media','results'):
        parser.add_argument(label,type=Path)
    args = parser.parse_args()
    measure(args.executable,args.media,args.results)
