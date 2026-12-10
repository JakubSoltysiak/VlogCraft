"""Supplement strict transport receipts with command and capture-clock attribution."""
import argparse
from hashlib import file_digest
from itertools import groupby
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from windows_audio_loopback_signal import (
    EVENT_MS, MIN_CORRELATION, PEAK_TIME_MS, QPC_HZ, RATE, SILENCE, STALE_GRACE_MS,
    Recording, analyze, best_match, decode,
)


QPC_MS = QPC_HZ // 1000
SAMPLE_MS = RATE // 1000
EDGE_PROBE_MS = 5
EDGE_SCAN_MS = 250
POSITION_RADIUS_MS = 250
CORRELATION_MARGIN = .06
SHORT_PAUSE_SCAN_MS = 350
SHORT_PAUSE_TOLERANCE_MS = 10
REPLAY_MINIMUM_MS = 10
LOCAL_MATCH_RADIUS = 4


def millis(ticks):
    return round(ticks / QPC_MS, 3)


def range_from_command(first, last, command):
    """Bounds account for command dispatch anywhere inside its host bracket."""
    return [millis(first-command['qpc_after']), millis(last-command['qpc_before'])]


def command_bracket(row):
    return millis(row['qpc_after']-row['qpc_before'])


def grouped_bins(bins):
    output = []
    for kind, group in groupby(bins, key=lambda row: row[1]):
        values = list(group)
        output.append({'kind':kind, 'first':values[0][0], 'last_exclusive':values[-1][0]+1})
    return output


def clock_issues(recording, begin, end, first_verified):
    """Report where the packet-time evidence fails, without rewriting offsets."""
    packets = [row for row in recording.packets if begin <= row['qpc_100ns'] <= end]
    issues = []

    def record(kind, clock, terminal, **detail):
        issues.append({'kind':kind, 'clock_ms_from_command':millis(clock-begin),
                       'end_ms_from_command':millis(terminal-begin),
                       'before_first_verified_programme':terminal<=first_verified if first_verified is not None else None,
                       **detail})

    for row in packets:
        clock = row['qpc_100ns']
        terminal = clock + round(row['frames']*QPC_HZ/RATE)
        if row['flags'] & 4:
            record('wasapi_timestamp_error',clock,terminal)
        if row['flags'] & 1:
            record('wasapi_discontinuity',clock,terminal)
    for left,right in zip(packets,packets[1:]):
        first, next_start = left['qpc_100ns'], right['qpc_100ns']
        terminal = next_start + round(right['frames']*QPC_HZ/RATE)
        clock_error = next_start - first - left['frames']*QPC_HZ/RATE
        offset_error=right['offset']-left['offset']-left['frames']
        if abs(clock_error)>PEAK_TIME_MS*QPC_MS:
            record('packet_timestamp_step',first,terminal,error_ms=millis(clock_error))
        if offset_error:
            record('capture_sample_offset_step',first,terminal,error_frames=offset_error)
    return sorted(issues,key=lambda item:item['clock_ms_from_command'])


def waveform_status(strict):
    metrics = ('longest_dropout_ms_at_hop_resolution','longest_unresolved_ms_at_hop_resolution',
               'largest_measured_omission_ms','largest_measured_repetition_ms','max_fixed_alignment_residual_ms')
    if not strict.get('matched_probes'):
        return 'unverified'
    if any(strict[key]>=EVENT_MS for key in metrics):
        return 'anomaly_observed'
    if strict.get('matched_duration_seconds',0)<.5:
        return 'short_verified_observation'
    return 'matched_without_detected_discontinuity'


def interval_clock(recording, interval, strict):
    begin,end = interval['start']['qpc_before'],interval['end']
    first = strict.get('first_verified_qpc_100ns')
    issues = clock_issues(recording,begin,end,first)
    strict_clock = strict.get('capture_integrity',{})
    offsets_intact = not any(item['kind']=='capture_sample_offset_step' for item in issues)
    preroll_only = bool(
        issues and offsets_intact and strict_clock.get('clock_covers_interval') and
        all(item['before_first_verified_programme'] is True and
            item['kind'] in ('packet_timestamp_step','wasapi_timestamp_error') for item in issues)
    )
    return {'strict_passed':strict.get('passed'), 'strict_capture_clock_valid':strict_clock.get('valid'),
            'programme_waveform':waveform_status(strict),
            'matched_probes':strict.get('matched_probes'), 'total_probes':strict.get('total_probes'),
            'clock_issues':issues, 'timestamp_errors_confined_to_preroll':preroll_only,
            'capture_sample_offsets_contiguous_in_interval':offsets_intact if strict_clock.get('packet_count') else None}


def target_for_interval(interval):
    return round(interval['target_seconds']*RATE)


def seek_edge(recording, reference, interval, strict):
    command = interval['start']
    previous = command.get('previous',{})
    if not previous.get('playing'):
        return None
    before_position = round(previous['seconds']*RATE)
    target = target_for_interval(interval)
    radius = POSITION_RADIUS_MS*SAMPLE_MS
    if abs(before_position-target)<=2*radius:
        # Close seeks and resume commands can share the same local waveform.
        return None
    first_verified = strict.get('first_verified_qpc_100ns')
    reply = command['qpc_after']
    end = min(interval['end'],reply+EDGE_SCAN_MS*QPC_MS)
    if first_verified is not None:
        end = min(end,first_verified)
    probe_width = EDGE_PROBE_MS*SAMPLE_MS
    bins = []
    scores = []
    for tick in range(reply,end-QPC_MS+1,QPC_MS):
        step=(tick-reply)//QPC_MS
        at=recording.sample(tick)
        if at+probe_width>len(recording.samples):
            break
        if recording.level(at,SAMPLE_MS)<SILENCE:
            bins.append((step,'quiet_before_requested_programme'))
            continue
        probe=recording.samples[at:at+probe_width]
        _,prior_score=best_match(probe,reference,before_position-radius,before_position+radius)
        _,target_score=best_match(probe,reference,target-radius,target+radius)
        kind='audible_position_unresolved'
        if prior_score>=MIN_CORRELATION and prior_score-target_score>=CORRELATION_MARGIN:
            kind='prior_position_audio'
            scores.append(prior_score)
        elif target_score>=MIN_CORRELATION and target_score-prior_score>=CORRELATION_MARGIN:
            kind='requested_position_audio'
        bins.append((step,kind))
    runs=grouped_bins(bins)
    prior=[row for row in runs if row['kind']=='prior_position_audio']
    last=prior[-1]['last_exclusive'] if prior else None
    return {'capture_clock_valid_at_edge':recording.integrity(command['qpc_before'],end)['valid'],
            'command_bracket_ms':command_bracket(command), 'prior_command_was_pending':previous.get('pending'),
            'first_strict_verified_programme_ms_after_reply':millis(first_verified-reply) if first_verified else None,
            'observed_edge_length_ms':len(bins),'edge_runs_ms_after_reply':runs,
            'last_prior_position_audio_ms_after_reply':last-1 if last is not None else None,
            'last_prior_position_audio_command_delay_bounds_ms':range_from_command(
                reply+(last-1)*QPC_MS,reply+last*QPC_MS,command) if last is not None else None,
            'prior_position_ms_after_strict_grace':sum(max(0,row['last_exclusive']-
                max(row['first'],STALE_GRACE_MS)) for row in prior),
            'maximum_prior_correlation':round(max(scores),4) if scores else None,
            'last_prior_position_correlation':round(scores[-1],4) if scores else None}


def quiet_edge(recording, interval, command):
    begin,end = interval['begin'],interval['end']
    after=[index for index in range(int((end-begin)//QPC_MS))
           if recording.level(recording.sample(begin+index*QPC_MS),SAMPLE_MS)>=SILENCE]
    last=max(after,default=None)
    return {'observed_ms':int((end-begin)//QPC_MS), 'capture_clock_valid':recording.integrity(begin,end)['valid'],
            'audible_in_preceding_25_ms':sum(recording.level(recording.sample(begin-index*QPC_MS),SAMPLE_MS)>=SILENCE
                                             for index in range(1,26)),
            'last_audible_ms_after_reply':last, 'audible_ms_after_strict_grace':sum(ms>=STALE_GRACE_MS for ms in after),
            'last_audible_command_delay_bounds_ms':range_from_command(
                begin+last*QPC_MS,begin+(last+1)*QPC_MS,command) if command and last is not None else None,
            'command_bracket_ms':command_bracket(command) if command else None}


def repeated_pause_programme(recording, reference, before, after, source_start, source_end):
    width = source_end - source_start
    radius = LOCAL_MATCH_RADIUS
    if width < REPLAY_MINIMUM_MS*SAMPLE_MS or not (radius <= before and after+width+radius <= len(recording.samples)):
        return None
    old = recording.samples[before:before+width]
    new = recording.samples[after:after+width]
    _,old_score = best_match(old,reference,source_start-radius,source_start+radius)
    _,new_score = best_match(new,reference,source_start-radius,source_start+radius)
    _,pair_score = best_match(old,recording.samples,after-radius,after+radius)
    if min(old_score,new_score,pair_score) < MIN_CORRELATION:
        return None
    return {'matched_window_ms':round(width/SAMPLE_MS,3),
            'reference_window_ms':[round(source_start/SAMPLE_MS,3),round(source_end/SAMPLE_MS,3)],
            'before_reference_correlation':round(old_score,4),
            'after_reference_correlation':round(new_score,4),
            'capture_pair_correlation':round(pair_score,4)}


def rapid_pause(recording, reference, reference_average, pause, interval):
    resume=interval['start']
    pause_request=[millis(resume['qpc_before']-pause['qpc_after']),
                   millis(resume['qpc_after']-pause['qpc_before'])]
    first=recording.sample(pause['qpc_after'])
    last=recording.sample(min(interval['end'],resume['qpc_after']+SHORT_PAUSE_SCAN_MS*QPC_MS))
    bins=[(index,'quiet' if recording.level(first+index*SAMPLE_MS,SAMPLE_MS)<SILENCE else 'audible')
          for index in range((last-first)//SAMPLE_MS)]
    candidates=[row for row in grouped_bins(bins) if row['kind']=='quiet' and
                row['first']>=5 and row['last_exclusive']<=len(bins)-5]
    if not candidates:
        return {'classification':'no_separately_verified_pause_silence', 'command_spacing_bounds_ms':pause_request}
    quiet=max(candidates,key=lambda row:row['last_exclusive']-row['first'])
    left=first+quiet['first']*SAMPLE_MS
    right=first+quiet['last_exclusive']*SAMPLE_MS
    observed=quiet['last_exclusive']-quiet['first']
    target=target_for_interval(interval)
    radius=POSITION_RADIUS_MS*SAMPLE_MS
    margin=5*SAMPLE_MS
    width=20*SAMPLE_MS
    old_at=max(0,left-margin-width)
    new_at=right+margin
    old_pos,old_score=best_match(recording.samples[old_at:left-margin],
                                 reference,target-radius,target+radius)
    new_pos,new_score=best_match(recording.samples[new_at:new_at+width],
                                 reference,target-radius,target+radius)
    matches=old_score>=MIN_CORRELATION and new_score>=MIN_CORRELATION
    plausible=pause_request[0]-SHORT_PAUSE_TOLERANCE_MS<=observed<=pause_request[1]+SHORT_PAUSE_TOLERANCE_MS
    valid=recording.integrity(recording.qpc(left),recording.qpc(right))['valid']
    classified=matches and plausible and valid and pause.get('next',{}).get('playing') is False
    report={'classification':'intentional_pause_silence' if classified else 'ambiguous_quiet_interval',
            'command_spacing_bounds_ms':pause_request,'observed_quiet_ms':observed,
            'quiet_begins_from_pause_command_ms':range_from_command(recording.qpc(left),recording.qpc(left+SAMPLE_MS),pause),
            'quiet_ends_from_resume_command_ms':range_from_command(recording.qpc(right-SAMPLE_MS),recording.qpc(right),resume),
            'local_capture_clock_valid':valid,'edge_correlations':[round(old_score,4),round(new_score,4)]}
    if matches and recording.integrity(recording.qpc(old_at),recording.qpc(new_at+width))['valid']:
        old_edge = old_pos + left-old_at
        new_edge = new_pos - margin
        report['edge_sequence_jump_ms'] = round((new_edge-old_edge)/SAMPLE_MS,3)
        replay_start = new_pos
        replay_end = old_edge - margin
        before = old_at + replay_start-old_pos
        if replay_end > replay_start and recording.integrity(recording.qpc(max(0,before)),
                                                              recording.qpc(new_at+replay_end-replay_start))['valid']:
            repeated = repeated_pause_programme(recording,reference,before,new_at,replay_start,replay_end)
            if repeated:
                report['repeated_programme'] = repeated
    if classified:
        begin=recording.qpc(new_at)
        steady=analyze(recording,reference,{'qpc_before':begin,'qpc_after':begin},
                       interval['end'],interval['target_seconds'],reference_average=reference_average)
        report['following_programme']={'waveform':waveform_status(steady),
             'capture_clock_valid':steady['capture_integrity']['valid'],
             'matched_duration_seconds':steady.get('matched_duration_seconds'),
             'longest_dropout_ms':steady.get('longest_dropout_ms_at_hop_resolution'),
             'longest_unresolved_ms':steady.get('longest_unresolved_ms_at_hop_resolution'),
             'drift_ms':steady.get('drift_ms'),
             'edge_sequence_jump_ms':report.get('edge_sequence_jump_ms')}
    return report


def endpoint_contract(events):
    endpoint=events.get('default_render_endpoint_during_calibration',{})
    identity=endpoint.get('id')
    scope=events.get('requested_capture_scope')
    if not identity or not endpoint.get('endpoint_mix_format') or not scope:
        return None
    return (identity,scope,endpoint['endpoint_mix_format'],endpoint.get('muted'),
            endpoint.get('gain'),endpoint.get('disable_sysfx'))


def control_edges(source, recording, metadata, primary_contract):
    if primary_contract is None or endpoint_contract(metadata)!=primary_contract:
        return []
    commands={item['name']:item for item in metadata['commands']}
    controls=[]
    for interval in metadata['quiet']:
        name=interval['name']
        if name.startswith(('raw_web_audio_stop_','raw_worklet_stop_')):
            edge=quiet_edge(recording,interval,commands.get(name))
            controls.append({'control':name,'same_capture_as_editor':source,**edge})
    return controls


def control_comparison(editor, controls):
    bounds=editor['last_audible_command_delay_bounds_ms']
    matched=[row['last_audible_command_delay_bounds_ms'] for row in controls
             if row['capture_clock_valid'] and row['audible_in_preceding_25_ms'] and row['last_audible_command_delay_bounds_ms']]
    if not bounds or not editor['capture_clock_valid'] or not matched:
        return {'classification':'insufficient_matched_control_evidence','valid_controls':len(matched)}
    lo,hi=min(row[0] for row in matched),max(row[1] for row in matched)
    classification=('editor_tail_after_observed_control_range' if bounds[0]>hi else
                    'editor_tail_before_observed_control_range' if bounds[-1]<lo else
                    'editor_and_direct_control_timing_overlap')
    return {'classification':classification,'valid_controls':len(matched),'direct_control_delay_envelope_ms':[lo,hi]}


def request_evidence(events,interval):
    """Request and response timestamps are host observations, not audio adoption."""
    route=events.get('route',{})
    if not route.get('fps'):
        return {}
    frame=round(interval['target_seconds']*route['fps'])
    command=interval['start']
    start,end=command['qpc_before'],interval['end']
    native=route.get('name')=='native'
    matching={}
    receipt={}
    for row in events.get('requests',[]):
        if not start<=row['qpc']<=end:
            continue
        url=urlsplit(row['path'])
        if native and url.path=='native/audio':
            query=parse_qs(url.query)
            if query.get('frame')==[str(frame)]:
                token=(url.path,url.query)
                if row['phase']=='request':
                    matching[token]=row['qpc']
                elif row.get('status')==200 and token in matching:
                    receipt={'matching_pcm_request_delay_bounds_ms':range_from_command(matching[token],matching[token],command),
                             'matching_pcm_response_header_delay_bounds_ms':range_from_command(row['qpc'],row['qpc'],command)}
                    break
        elif not native and url.path=='preview' and row['phase']=='request':
            body=row.get('payload') or {}
            if body.get('frame')==frame and body.get('foreground') and body.get('mode') not in ('picture','statistics'):
                receipt={'matching_composited_range_request_delay_bounds_ms':range_from_command(row['qpc'],row['qpc'],command)}
                break
    return receipt


def rendered_adoption(events,interval):
    """Relate a sampled decoded range to the command using the capture bracket."""
    route=events.get('route',{})
    command=interval['start']
    if route.get('name')=='native' or not route.get('fps') or command.get('browser_ms') is None:
        return None
    expected=round(interval['target_seconds']*route['fps'])
    observed_play_limit=millis(interval['end']-command['qpc_before'])
    for row in events.get('renderer_trace',[]):
        delay=row['browser_ms']-command['browser_ms']
        media=row.get('program')
        if delay<0 or delay>observed_play_limit or not media:
            continue
        if ((media.get('decoded_ready_state') or 0)<2 or media.get('media_hidden') is not False or
                not media['start']<=expected<media['end']):
            continue
        return {'observed_browser_ms_after_command':round(delay,3),
                'estimated_sample_delay_after_reply_bounds_ms':[round(delay-command_bracket(command),3),round(delay,3)],
                'nominal_renderer_sample_period_ms':100,'range_first_frame':media['start'],
                'range_exclusive_end_frame':media['end'],
                'pcm_first_sample':media.get('first_sample'),'pcm_exclusive_end_sample':media.get('last_sample'),
                'pcm_frames_in_buffer':media.get('pcm'),
                'scheduled_audio':row.get('scheduled_audio'),
                'published_worker_stage_ms':media.get('worker_stage_ms')}
    return None


def read(path):
    return json.loads(path.read_bytes())


def inspect_route(folder, reference_path, control_folders=()):
    events=read(folder/'events.json')
    strict_path=folder/'comparison.json'
    strict=read(strict_path)
    recording=Recording(folder,'difference',1)
    reference=decode(reference_path,'difference',1)
    contract=endpoint_contract(events)
    controls=control_edges(True,recording,events,contract)
    unmatched=0
    for location in control_folders:
        other=read(location/'events.json')
        if contract is None or endpoint_contract(other)!=contract:
            unmatched+=1
            continue
        controls.extend(control_edges(False,Recording(location,'difference',1),other,contract))
    control_type='raw_worklet_stop_' if events.get('route',{}).get('name')=='native' else 'raw_web_audio_stop_'
    comparable=[item for item in controls if item['control'].startswith(control_type)]
    command={row['name']:row for row in events['commands']}
    quiet_commands={'paused':'pause','paused_after_recovery':'pause_after_recovery','stopped':'stop_during_preparation',
                    'cold_play_cancelled':'cancel_cold_play','rapid_resume_stopped':'stop_after_rapid_resume'}
    report={'analysis':'command-state/1','strict_passed':strict.get('passed'),
            'route':events.get('route',{}).get('name'),'intervals':{},'quiet':{},
            'thresholds':{'edge_probe_ms':EDGE_PROBE_MS,'edge_step_ms':1,'edge_scan_ms':EDGE_SCAN_MS,
              'old_position_score_margin':CORRELATION_MARGIN,'short_pause_duration_tolerance_ms':SHORT_PAUSE_TOLERANCE_MS,
              'minimum_replay_window_ms':REPLAY_MINIMUM_MS,'replay_match_radius_samples':LOCAL_MATCH_RADIUS},
            'direct_controls':controls,'endpoint_contract_mismatch_count':unmatched}
    for interval in events['intervals']:
        name=interval['name']
        result=strict['intervals'].get(name,{})
        report['intervals'][name]=interval_clock(recording,interval,result)
        if name=='calibration':
            continue
        report['intervals'][name]['request_observations']=request_evidence(events,interval)
        adoption=rendered_adoption(events,interval)
        if adoption is not None:
            report['intervals'][name]['sampled_decoded_range_adoption']=adoption
        edge=seek_edge(recording,reference,interval,result)
        if edge:
            report['intervals'][name]['seek_edge']=edge
        if name=='rapid_resume' and 'rapid_pause' in command:
            report['intervals'][name]['rapid_pause']=rapid_pause(
                recording,reference,decode(reference_path,'average',1),command['rapid_pause'],interval)
    for interval in events['quiet']:
        name=interval['name']
        edge=quiet_edge(recording,interval,command.get(quiet_commands.get(name,name)))
        edge['strict_passed']=strict.get('quiet',{}).get(name,{}).get('passed')
        if name in quiet_commands:
            edge['matched_control_comparison']=control_comparison(edge,comparable)
        report['quiet'][name]=edge
    with strict_path.open('rb') as stream:
        report['strict_comparison_sha256']=file_digest(stream,'sha256').hexdigest()
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('route',type=Path)
    parser.add_argument('reference',type=Path)
    parser.add_argument('--control',action='append',type=Path,default=[])
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    result=json.dumps(inspect_route(args.route,args.reference,args.control),indent=2)+'\n'
    if args.output:
        args.output.write_text(result,encoding='utf-8')
    else:
        print(result,end='')
