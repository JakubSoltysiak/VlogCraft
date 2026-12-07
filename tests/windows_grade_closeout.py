"""One fresh installed 48-picture export. The coordinator declares pairing and installation order."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

import psutil

from windows_grade_workload import (prepare_preview, probe_streams, sample_memory, save, server, session,
                                   study, timing, trial_state, wait_for_startup)
from original_timeline_audio import verify_aac


def file_hash(path):
    with path.open('rb') as handle:
        return hashlib.file_digest(handle, 'sha256').hexdigest()


def submission_workers(host):
    started = time.perf_counter_ns()
    workers = []
    for process in psutil.Process(host).children(recursive=True):
        try:
            name = process.name().lower()
            if name in {'ffmpeg.exe', 'ffprobe.exe', 'vlogcraftproject.exe', 'vlogcraftnative.exe'}:
                workers.append({'name': name, 'pid': process.pid})
        except psutil.NoSuchProcess:
            continue
    return {'scan_ns': time.perf_counter_ns()-started, 'media': workers}


def observe_export(page, output, poll_ms):
    submitted_utc = time.time_ns()
    submitted = time.perf_counter_ns()
    reply = page.evaluate("p=>request('export','POST',{path:p})", str(output))
    accepted = time.perf_counter_ns()
    assert reply['started'], reply
    observations = []
    count = 0
    last_rendering = None
    status_key = None
    while time.perf_counter_ns()-submitted < 120_000_000_000:
        request_ns = time.perf_counter_ns()
        job = page.evaluate("request('jobs').then(j=>j.export)")
        observed = time.perf_counter_ns()
        observed_utc = time.time_ns()
        count += 1
        key = (job.get('stage'), job['status'], bool(job.get('frames') or job.get('encodedSeconds')))
        if key != status_key:
            observations.append({'stage': key[0], 'status': key[1], 'positive_counter': key[2],
                                 'request_ms': (request_ns-submitted)/1e6, 'observed_ms': (observed-submitted)/1e6})
            status_key = key
        if job['status'] != 'rendering':
            assert job['status'] == 'done', job
            return {'submit_ns': submitted, 'observed_ns': observed, 'submit_utc_ns': submitted_utc,
                    'observed_utc_ns': observed_utc, 'accepted_ms': (accepted-submitted)/1e6,
                    'client_ms': (observed-submitted)/1e6, 'poll_ms': poll_ms, 'count': count,
                    'last_rendering_ms': last_rendering, 'changes': observations}
        last_rendering = (observed-submitted)/1e6
        time.sleep(poll_ms/1000)
    raise TimeoutError('No terminal export status within 120 seconds')


def receipt_metrics(record, output, client, status_path):
    started, updated = (datetime.fromisoformat(record[key]).timestamp() for key in ('started_utc', 'updated_utc'))
    info = output.stat()
    return {'job_id': record['job_id'], 'receipt_ms': (updated-started)*1000,
            'post_to_receipt_order_ms': (record['start_order_ns']-client['submit_ns'])/1e6,
            'receipt_timestamp_to_client_done_ms': (client['observed_utc_ns']/1e9-updated)*1000,
            'receipt_start_to_mp4_creation_ms': (info.st_ctime-started)*1000,
            'mp4_write_ms': (info.st_mtime-info.st_ctime)*1000,
            'mp4_last_write_to_receipt_ms': (updated-info.st_mtime)*1000,
            'terminal_receipt_last_write_to_client_done_ms': (client['observed_utc_ns']-status_path.stat().st_mtime_ns)/1e6}


def run_media(command, cwd):
    subprocess.run(command, cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=120)


def check_delivery(output, expected):
    streams = probe_streams(output)['streams']
    video, audio = streams
    assert (video['codec_name'], video['width'], video['height'], int(video['nb_frames']),
            timing.rate(video['avg_frame_rate'])) == ('h264', 3840, 2160, 48, 60), video
    digest = subprocess.check_output(['ffmpeg','-v','error','-i',output,'-map','0:v:0','-c:v','rawvideo',
                                      '-f','hash','-hash','SHA256','-'], text=True).strip().split('=')[-1]
    result = verify_aac(output, audio, 38400, output.parent/'checked.wav', run_media, lambda: False)
    assert digest == expected['decoded_video_sha256']
    assert result['decoded_pcm_sha256'] == expected['decoded_audio_sha256']
    return {'video_sha256': digest, 'audio': result, 'pictures': 48, 'fps': '60/1'}


def run(args, row):
    case = args.results.resolve()
    fixture = args.fixture.resolve()
    baseline = json.loads((Path(__file__).resolve().parents[1]/'docs/benchmarks/grading-curves-workload.json').read_bytes())
    expected = next(r for rows in baseline['corrected_runs'].values() for r in rows if r['mode']==args.grade)
    source = fixture/'pattern.mp4'
    assert source.is_file() and file_hash(source)==expected['source_sha256'], 'Protected fixture mismatch'
    state, ident, _ = study(fixture)
    project = case/'Grade profile.vlogcraft'
    save(project, timing.encode(trial_state(state,ident,args.grade)), server.validate_document)
    output = case/'output.mp4'
    observer = None
    if args.observe:
        from grade_export_observer import GradeExportObserver
        observer = GradeExportObserver()
    with session(args.exe,case/'session',project_path=project,offline=True,process_observer=observer) as (page,host,_,errors):
        row['host_pid'] = host.pid
        row['project_ready_ms'] = (page._vlogcraft_project_ready_ns-page._vlogcraft_launch_started_ns)/1e6
        started = time.perf_counter()
        if args.startup=='settled':
            wait_for_startup(page,host.pid)
        row['additional_wait_ms'] = (time.perf_counter()-started)*1000 if args.startup=='settled' else 0
        stop, peaks = threading.Event(), []
        sampler = threading.Thread(target=sample_memory,args=(host.pid,stop,peaks))
        sampler.start()
        try:
            prepare_preview(page,row)
            row['ac_start'] = psutil.sensors_battery().power_plugged
            row['available_mib'] = round(psutil.virtual_memory().available/2**20)
            cpu0 = psutil.cpu_times()
            row['submission_workers'] = submission_workers(host.pid)
            client = observe_export(page, output, args.poll_ms)
            cpu1 = psutil.cpu_times()
            cpu_delta = sum(cpu1[:3])-sum(cpu0[:3])
            row['system_busy_pct'] = round(100*(1-(cpu1.idle-cpu0.idle)/cpu_delta),2) if cpu_delta else None
            row['ac_end'] = psutil.sensors_battery().power_plugged
            row['client'] = client
            assert not errors, errors
        finally:
            stop.set()
            sampler.join()
        row['peak_private_mib'] = round(max(peaks)/2**20,2)
    status_path, = case.glob('*.vlogcraft.data/export-jobs/*/status.json')
    receipt = json.loads(status_path.read_bytes())
    assert receipt['status']['status']=='done' and Path(receipt['destination']).resolve()==output
    row.update(receipt_metrics(receipt,output,client,status_path))
    if observer:
        row['export_observer'] = observer.export_trace(job_id=receipt['job_id'],output=output,
            submitted_ns=client['submit_ns'],completed_ns=client['observed_ns'],receipt_started_ns=receipt['start_order_ns'])
    row['delivery'] = check_delivery(output,expected)
    row['source_sha256'] = file_hash(source)
    owned = json.loads((case/'session/process-ownership.json').read_bytes())
    row['owned_remaining'] = [owned['job_members_at_cleanup'],owned['remaining_owned_processes']]
    assert row['source_sha256']==expected['source_sha256'] and row['owned_remaining']==[0,0]
    assert row['ac_start'] and row['ac_end'], 'Power changed during export'
    row['valid'] = True


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe',type=Path)
    parser.add_argument('fixture',type=Path)
    parser.add_argument('results',type=Path)
    parser.add_argument('startup',choices=['immediate','settled'])
    parser.add_argument('grade',choices=['neutral','legacy'])
    parser.add_argument('--poll-ms',type=int,default=25)
    parser.add_argument('--observe',action='store_true')
    args=parser.parse_args()
    if args.poll_ms<=0:parser.error('Completion polling cadence must be positive')
    args.results.mkdir(parents=True,exist_ok=False)
    row={'startup':args.startup,'grade':args.grade,'external_observer':args.observe,'valid':False}
    try:
        run(args,row)
    except Exception as error:
        row['error_type']=type(error).__name__
        raise
    finally:
        (args.results/'measurement.json').write_text(json.dumps(row,indent=2),encoding='utf-8')
    print('passed',row['job_id'],round(row['receipt_ms'],1),round(row['client']['client_ms'],1),flush=True)
