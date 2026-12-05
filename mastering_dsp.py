"""Compile continuous stereo programme audio on the original sequence sample clock."""

from bisect import bisect_right
from collections import OrderedDict
import json
import math
import os
from pathlib import Path
import re
import subprocess
from threading import Lock
from time import monotonic

import animation
import audio_edit
import mastering_settings
import timeline_transitions
import timing
import worker_process


VERSION = 1
SAMPLE_RATE = 48000
MAX_INPUTS = 64
# The shared WAV readers consume ordinary RIFF, including floating analysis WAVs.
MAX_SAMPLES = (2**32 - 4096) // (2 * 4)
DELIVERY_MARGIN_DB = 1.5
METER_TOLERANCE_DB = .05  # half the displayed step of the independent meter
LIMITER_ATTACK_MS = 5
LIMITER_RELEASE_MS = 80
LIMITER_CONTEXT_SAMPLES = 1024  # 240-sample attack + both 64-tap resamplers
FLOAT_STEREO = 'aformat=sample_fmts=dbl:channel_layouts=stereo'
SAMPLE_CLOCK = 'asettb=1/48000,asetpts=N'
WINDOWS_FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_source_cache = OrderedDict()
_source_cache_lock = Lock()


def _db_gain(db):
    return f'{10**(db/20):.12g}'


def _samples(seconds):
    return timing.nearest(timing.rational(seconds) * SAMPLE_RATE)


def bounds(state):
    """Return the sample endpoint of the visible original edit timeline."""
    fps = timing.rate(state['output']['fps'])
    frames = max((timeline_transitions.clip_frames(clip, fps)[1]
                  for track in state['tracks'] if not track.get('hidden')
                  for clip in track['clips']
                  if clip.get('assetId') or clip.get('kind') in ('title', 'sequence')), default=0)
    return timing.sample_at(frames, fps)


def _check_cancelled(cancelled, activity):
    if cancelled():
        raise RuntimeError(f'{activity} cancelled')


def _capture(args, cancelled, activity, *, timeout=None):
    _check_cancelled(cancelled, activity)
    deadline = None if timeout is None else monotonic() + timeout
    with worker_process.popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, creationflags=WINDOWS_FLAGS) as process:
        try:
            while True:
                _check_cancelled(cancelled, activity)
                try:
                    stdout, stderr = process.communicate(timeout=.1)
                    _check_cancelled(cancelled, activity)
                    return process.returncode, stdout, stderr
                except subprocess.TimeoutExpired:
                    if deadline is not None and monotonic() >= deadline:
                        raise
        finally:
            if process.poll() is None:
                process.kill()


def _audio_stream(path, cancelled):
    args = ['ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_entries',
            'stream=channels,channel_layout', '-of', 'json', *audio_edit.wave_format(path), str(path)]
    try:
        code, stdout, _ = _capture(args, cancelled, 'Audio source inspection', timeout=10)
        if code:
            raise ValueError('ffprobe could not read audio stream metadata')
        stream, = json.loads(stdout)['streams']
        channels = stream['channels']
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError(f'Could not verify the primary audio stream in {path.name}') from error
    layouts = {1: 'mono', 2: 'stereo'}
    if channels not in layouts or stream.get('channel_layout') not in (None, 'unknown', layouts[channels]):
        raise ValueError(f'Mastering supports mono and stereo source audio. Check the audio layout of {path.name}')
    return channels


def source_channels(path, *, cancelled=lambda: False):
    """Read the actual primary stream, including for projects with older import metadata."""
    _check_cancelled(cancelled, 'Audio source inspection')
    path = Path(path)
    try:
        from programme_dependencies import audio_source_identity
        identity=audio_source_identity(path,cancelled=cancelled)
        if identity[1] is None:
            raise FileNotFoundError(path)
    except OSError as error:
        raise ValueError(f'Audio source {path.name} is unavailable') from error
    key = tuple(identity)
    with _source_cache_lock:
        channels = _source_cache.get(key)
        if channels is not None:
            _source_cache.move_to_end(key)
            return channels
    channels = _audio_stream(path, cancelled)
    with _source_cache_lock:
        _source_cache[key] = channels
        _source_cache.move_to_end(key)
        if len(_source_cache) > 256:
            _source_cache.popitem(last=False)
    return channels


def _contributors(state, endpoint):
    if any(clip.get('kind') == 'sequence' for track in state['tracks'] for clip in track['clips']):
        raise ValueError('Mastering requires a flat timeline. Move nested sequence contents to top-level tracks.')
    fps = timing.rate(state['output']['fps'])
    expanded = timeline_transitions.audio_state(state, fps)
    solo = any(track.get('solo') for track in expanded['tracks'])
    assets = {asset['id']: asset for asset in expanded['assets']}
    tracks = []
    count = 0
    for track in expanded['tracks']:
        if (track.get('muted') or (solo and not track.get('solo')) or track.get('volume', 1) == 0
                or (track['type'] == 'video' and track.get('hidden'))):
            continue
        clips = []
        for clip in sorted(track['clips'], key=lambda item: item['position']):
            if (not clip.get('assetId') or clip.get('audioDetached')
                    or (clip.get('volume', 1) == 0 and not clip.get('keys', {}).get('volume'))):
                continue
            asset = assets.get(clip['assetId'])
            if asset is None:
                raise ValueError('An audio contributor references an unlinked source')
            if asset['kind'] == 'image' or (asset['kind'] != 'audio' and not asset.get('hasAudio')):
                continue
            first, last = (timing.sample_at(frame, fps)
                           for frame in timeline_transitions.clip_frames(clip, fps))
            if last > first and first < endpoint:
                clips.append((clip, asset, first, last))
        if clips:
            count += len(clips)
            if count > MAX_INPUTS:
                raise ValueError(f'Mastering can open up to {MAX_INPUTS} audible clips in one original timeline. '
                                 'Use a shorter flat sequence with fewer audio clips.')
            tracks.append((track, clips))
    return tracks


def admit(state, *, cancelled=lambda: False):
    """Preflight source layouts and graph limits without modifying the project."""
    _check_cancelled(cancelled, 'Audio mastering preparation')
    endpoint = bounds(state)
    if endpoint > MAX_SAMPLES:
        raise ValueError('Mastering exceeds the sample capacity of the shared audio workspace')
    for _, clips in _contributors(state, endpoint):
        for _, asset, _, _ in clips:
            source_channels(asset['path'], cancelled=cancelled)


def _silence(samples, label):
    return (f'anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=end_sample={samples},'
            f'{FLOAT_STEREO},{SAMPLE_CLOCK}[{label}]')


def _mix(labels, target):
    inputs = ''.join(f'[{label}]' for label in labels)
    return f'{inputs}amix=inputs={len(labels)}:duration=first:normalize=0[{target}]'


def _clip(filters, index, clip, first, last, channels, normalize):
    from render_engine import _atempo

    size = last - first
    source_length = _samples(clip['end']) - _samples(clip['start'])
    speed = clip.get('speed', 1)
    chain = f'[{index}:a:0]aresample={SAMPLE_RATE}:osf=dbl:first_pts=0,atrim=end_sample={source_length}'
    if channels == 1:
        chain += ',pan=stereo|c0=0.7071067811865476*c0|c1=0.7071067811865476*c0'
    chain += f',{FLOAT_STEREO},{SAMPLE_CLOCK}'
    if speed != 1:
        # Give atempo enough zero-valued tail to drain at the authored source out.
        chain += f',apad=pad_len={SAMPLE_RATE},{_atempo(speed)}'
    if normalize:
        chain += f",volume={_db_gain(normalize['gainDb'])}:precision=double"
    chain += audio_edit.filters(clip, mastering_settings.get(clip, 'compressor'))
    chain += f',apad=whole_len={size},atrim=end_sample={size},{SAMPLE_CLOCK}'
    if clip.get('keys', {}).get('volume'):
        gain = animation.expression(clip, 'volume', clip['position'])
        chain += f",asetnsamples=n=256:p=0,volume='{gain}':eval=frame:precision=double"
    elif clip.get('volume', 1) != 1:
        chain += f",volume={clip.get('volume', 1)}:precision=double"
    fade_in = _samples(clip.get('fadeIn', 0))
    fade_out = _samples(clip.get('fadeOut', 0))
    if fade_in:
        chain += f',afade=t=in:ns={fade_in}'
    if fade_out:
        chain += f',afade=t=out:ss={max(0, size-fade_out)}:ns={fade_out}'
    if clip.get('_crossfades'):
        chain += f',asetpts=N+{first}'
        for direction, start, count, curve in clip['_crossfades']:
            chain += f',afade=t={direction}:ss={start}:ns={count}:curve={curve}'
        chain += ',asetpts=N'
    name = f'clip{index}'
    filters.append(f'{chain}[{name}]')
    if not first:
        return name
    # A generated silence prefix avoids adelay's buffer proportional to start time.
    prefix = f'pad{index}'
    delayed = f'placed{index}'
    filters.extend([_silence(first, prefix),
                    f'[{prefix}][{name}]concat=n=2:v=0:a=1,{SAMPLE_CLOCK}[{delayed}]'])
    return delayed


def _duck_expression(points):
    segments = [(points[0][0], str(points[0][1]))]
    for (first, a), (last, b) in zip(points, points[1:]):
        value = str(a) if a == b else f'({a}+(n-{first})*({b-a:.12g})/{last-first})'
        segments.append((last, value))
    segments.append((None, str(points[-1][1])))

    def tree(items):
        if len(items) == 1:
            return items[0][1]
        middle = len(items)//2
        return f'if(lt(n,{items[middle-1][0]}),{tree(items[:middle])},{tree(items[middle:])})'

    return f"aeval=exprs='val(ch)*pow(10,({tree(segments)})/20)':channel_layout=same"


def command(state, first_sample, last_sample, target, *, floating=False, pipe=False, graph_path=None,
            timeline_end=None, cancelled=lambda: False):
    """Render a half-open range after continuous processing, on the 48 kHz edit clock.

    With pipe=True, emit raw stereo PCM to stdout. Otherwise write a WAV. A
    caller-supplied graph_path belongs to the caller's scratch directory.
    Isolated analysis taps may extend timeline_end to include silent gaps.
    """
    _check_cancelled(cancelled, 'Audio mastering preparation')
    endpoint = bounds(state)
    if timeline_end is not None:
        if type(timeline_end) is not int or timeline_end < endpoint:
            raise ValueError('The analysis timeline cannot truncate original audio')
        endpoint = timeline_end
    if (type(first_sample) is not int or type(last_sample) is not int
            or not 0 <= first_sample < last_sample <= endpoint <= MAX_SAMPLES):
        raise ValueError('Select a valid half-open mastering interval on the original sample timeline')
    if target is None and not pipe:
        raise ValueError('Mastering WAV output requires a destination')
    limiter = mastering_settings.get(state['output'], 'limiter')
    processing_end = last_sample + (LIMITER_CONTEXT_SAMPLES if limiter else 0)
    tracks = _contributors(state, min(endpoint, processing_end))
    args = ['ffmpeg', '-hide_banner', '-nostdin', '-v', 'error', '-xerror',
            '-filter_complex_threads', '1', '-y']
    filters = [_silence(processing_end, 'clock')]
    programme = ['clock']
    index = 0
    for track_index, (track, clips) in enumerate(tracks):
        normalization = mastering_settings.get(track, 'normalization')
        duck = mastering_settings.get(track, 'duck')
        track_end = min(endpoint, processing_end, max(clip[3] for clip in clips))
        track_clock = f'trackClock{track_index}'
        labels = [track_clock]
        filters.append(_silence(track_end, track_clock))
        for clip, asset, first, last in clips:
            channels = source_channels(asset['path'], cancelled=cancelled)
            source_start = _samples(clip['start'])
            # Keep each input seek fixed at its authored source trim for every range.
            if source_start:
                args += ['-ss', f'{source_start/SAMPLE_RATE:.9f}']
            args += ['-threads', '1', '-vn', '-sn', '-dn', *audio_edit.wave_format(asset['path']), '-i', str(asset['path'])]
            clip_gain = None if normalization else mastering_settings.get(clip, 'normalization')
            labels.append(_clip(filters, index, clip, first, last, channels, clip_gain))
            index += 1
        track_mix = f'trackMix{track_index}'
        track_label = f'track{track_index}'
        filters.append(_mix(labels, track_mix))
        track_gain = track.get('volume', 1)
        if normalization:
            track_gain *= float(_db_gain(normalization['gainDb']))
        chain = f'[{track_mix}]volume={track_gain:.12g}:precision=double'
        if duck:
            points = duck['points']
            relevant = bisect_right(points, track_end, key=lambda point: point[0])
            chain += ',' + _duck_expression(points[:relevant+1])
        filters.append(f'{chain}[{track_label}]')
        programme.append(track_label)
    if len(programme) > 1:
        filters.append(_mix(programme, 'programme'))
    else:
        filters.append('[clock]anull[programme]')
    chain = '[programme]'
    if limiter:
        limit = _db_gain(limiter['ceilingDbtp'] - DELIVERY_MARGIN_DB)
        chain += (f'aresample=192000:filter_size=64,alimiter=limit={limit}:'
                  f'attack={LIMITER_ATTACK_MS}:release={LIMITER_RELEASE_MS}:level=0:latency=1,'
                  f'aresample={SAMPLE_RATE}:filter_size=64,')
    filters.append(f'{chain}atrim=start_sample={first_sample}:end_sample={last_sample},'
                   f'{SAMPLE_CLOCK}[master]')
    _check_cancelled(cancelled, 'Audio mastering preparation')
    script = ';\n'.join(filters)
    if graph_path is None:
        args += ['-filter_complex', script]
    else:
        Path(graph_path).write_text(script + '\n', encoding='utf-8')
        args += ['-/filter_complex', str(graph_path)]
    args += ['-map', '[master]', '-c:a', 'pcm_f32le' if floating else 'pcm_s16le',
             '-f', ('f32le' if floating else 's16le') if pipe else 'wav', 'pipe:1' if pipe else str(target)]
    if os.name == 'nt' and len(subprocess.list2cmdline(args).encode('utf-16-le')) // 2 >= 32767:
        raise ValueError('Mastering graph exceeds the Windows command length. Use a smaller sequence or a graph scratch file.')
    return args


def measure_command(path, *, first_sample=None, last_sample=None, gain_db=None):
    """Measure decoded primary audio; preserve the real duration for integrated LUFS."""
    effects = []
    if first_sample is not None or last_sample is not None:
        if type(first_sample) is not int or type(last_sample) is not int or not 0 <= first_sample < last_sample:
            raise ValueError('Select a valid 48 kHz PCM interval for measurement')
        effects.append(f'atrim=start_sample={first_sample}:end_sample={last_sample}')
    if gain_db is not None:
        if not math.isfinite(gain_db):
            raise ValueError('Measurement gain must be finite')
        effects.append(f'volume={_db_gain(gain_db)}:precision=double')
    effects.append('asetpts=N/SR/TB')
    # A separate branch feeds the peak meter enough zero tail for its resampler.
    graph = (f"[0:a:0]{','.join(effects)},asplit[loud][peak];"
             "[loud]ebur128@loudness=framelog=verbose[measure];"
             "[peak]apad=pad_len=64,ebur128@peaks=peak=sample+true:framelog=verbose,anullsink")
    return ['ffmpeg', '-hide_banner', '-nostdin', '-nostats', '-v', 'info', '-xerror',
            '-threads', '1', '-vn', '-sn', '-dn', *audio_edit.wave_format(path), '-i', str(path), '-filter_complex_threads', '1',
            '-filter_complex', graph, '-map', '[measure]', '-stats_period', '10', '-progress', 'pipe:1',
            '-f', 'null', '-']


def parse_measurement(stderr):
    if isinstance(stderr, bytes):
        stderr = stderr.decode('utf-8', 'replace')
    loudness = re.findall(r'\[ebur128@loudness @ [^\]]+\] Summary:(.*?)(?=\[|\Z)', stderr, re.S)
    peaks = re.findall(r'\[ebur128@peaks @ [^\]]+\] Summary:(.*?)(?=\[|\Z)', stderr, re.S)
    if len(loudness) != 1 or len(peaks) != 1:
        raise ValueError('The independent loudness meter did not report complete results')

    def metric(summary, label, unit, silent=False):
        match = re.search(rf'{label}\s*:\s*(-inf|[+-]?\d+(?:\.\d+)?)\s+{unit}\b', summary)
        if match and match[1] == '-inf' and silent:
            return None
        if not match or not math.isfinite(float(match[1])):
            raise ValueError('The independent loudness meter reported an invalid measurement')
        return float(match[1])

    return {'lufs': metric(loudness[0], 'I', 'LUFS'), 'lra': metric(loudness[0], 'LRA', 'LU'),
            'samplePeakDbfs': metric(peaks[0], r'Sample peak:\s+Peak', 'dBFS', silent=True),
            'truePeakDbtp': metric(peaks[0], r'True peak:\s+Peak', 'dBFS', silent=True)}


def verify_peak(path, ceiling_dbtp, *, cancelled=lambda: False):
    """Fail closed before publication if independently decoded peaks exceed the ceiling."""
    if not math.isfinite(ceiling_dbtp):
        raise ValueError('True-peak ceiling must be finite')
    _check_cancelled(cancelled, 'Audio peak verification')
    source_channels(path, cancelled=cancelled)
    code, stdout, stderr = _capture(measure_command(path), cancelled, 'Audio peak verification')
    clocks = re.findall(rb'^out_time_us=(\d+)\r?$', stdout, re.M)
    if code or b'progress=end' not in stdout or not clocks or int(clocks[-1]) <= 0:
        raise ValueError('The independent true-peak meter could not read the delivery audio')
    result = parse_measurement(stderr)
    peak = result['truePeakDbtp']
    sample_peak = result['samplePeakDbfs']
    if (peak is None) != (sample_peak is None):
        raise ValueError('The independent meter could not verify the true peak')
    if peak is not None and max(peak, sample_peak) > ceiling_dbtp + METER_TOLERANCE_DB:
        raise ValueError(f'Independent measurement reached {max(peak, sample_peak):.1f} dBTP '
                         f'with a {ceiling_dbtp:g} dBTP ceiling')
    return result
