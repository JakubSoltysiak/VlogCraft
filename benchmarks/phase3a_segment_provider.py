"""Use the qualified mixed raster for independently restartable, original picture spans."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager, suppress
from fractions import Fraction
from hashlib import sha256
from threading import Event, Thread
from time import monotonic, perf_counter

import psutil

from export_raster_options import constant_still, prepare_still_command
from hdr10plus_bitstream import packet_records
from main10_quality import canonical_command, decode_command, main10_errors, quality_report, raw_stream, read_raster_hashes
from mixed_export import camera_clip
import native_project_plan as plan
from native_project_render import ProjectVideo
from native_project_verification import original_seek_window, verify_source_clocks
import render_engine


@contextmanager
def measure_tree(stats, folder=None):
    root = psutil.Process()
    done = Event()
    def observe():
        while not done.is_set():
            rss = 0
            for child in [root, *root.children(recursive=True)]:
                with suppress(psutil.NoSuchProcess, psutil.AccessDenied):
                    rss += child.memory_info().rss
            stats["sampled_peak_tree_bytes"] = max(stats.get("sampled_peak_tree_bytes",0), rss)
            memory = psutil.virtual_memory().available
            stats['minimum_available_memory_bytes'] = min(stats.get('minimum_available_memory_bytes',memory),memory)
            if folder is not None:
                scratch = 0
                with suppress(OSError):
                    for path in folder.rglob('*'):
                        with suppress(OSError):
                            if path.is_file():
                                scratch += path.stat().st_size
                stats['sampled_peak_scratch_bytes'] = max(stats.get('sampled_peak_scratch_bytes',0),scratch)
            done.wait(.35)
    thread = Thread(target=observe, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()


def source_clock(program, clocks, cancelled):
    base, origin, stamps, selected = clocks[0]
    pts = [stamps[index] for index in selected]
    missing = set(pts)
    decode = {}
    source = program.sources[0]
    with packet_records(source.path, 'v:0') as packets:
        for packet in packets:
            if cancelled():
                raise RuntimeError('Source packet verification cancelled')
            stamp = int(packet[b'pts'])
            if stamp in missing:
                decode[stamp] = int(packet[b'dts'])
                missing.remove(stamp)
                if not missing:
                    break
    if missing:
        raise ValueError('The indexed selection has no matching original decode timestamps')
    anchor, skip = program.source_contexts.get((0,0), (source.requests[0],0))
    seek, prefix = original_seek_window(anchor,skip,program.fps,base,origin,stamps[-1])
    return dict(source_dimensions=list(source.size), source_orientation=source.orientation,
                source_color=list(source.interpretation), source_time_base=str(base), format_start=str(origin),
                first_request=str(source.requests[0]), source_pts=pts, source_dts=[decode[stamp] for stamp in pts],
                original_anchor=str(anchor), original_prefix_frames=skip, independent_seek=str(seek),
                independent_prefix_frames=prefix,
                repeated_selections=sum(left == right for left, right in zip(pts, pts[1:])))


def encode(state, span, command, work, worker, runtime, timeout, cancelled, *, qualified_only=False):
    assets = {asset["id"]:asset for asset in state["assets"]}
    bounds = (span.first,span.last)
    if camera_clip(state,assets,*bounds,span.rate,[]) is None:
        prepared = prepare_still_command(command,state,*span.seconds,work)
        if qualified_only and not constant_still(state,*bounds,span.rate):
            raise plan.Ineligible('This span requires the established managed reference renderer')
        _, logs = plan.run_capture(prepared,cwd=work,timeout=timeout,cancelled=cancelled)
        provider = 'prepared-still' if prepared!=command else 'managed-still' if qualified_only else 'managed'
        return logs, {'provider': provider}
    started = perf_counter()
    program = plan.compile_project(state,work,camera_raster=True,camera_spans=[bounds])
    plan.write_plan(work/"plan.bin",program)
    clocks = plan.write_sources(work/"sources.bin",program,cancelled,first_time=True,camera_range=True,
                               keyframe_seek=True,camera_raster=True)
    prepared = perf_counter()
    with ProjectVideo(program,work,worker,runtime,timeout,cancelled,"gpu32-camera-raster",None,
                      direct_pipe=True,fast_raster=True) as owned:
        owned(command,work)
        result = owned.receipt()
        if result.get("adapter") != "AMD Radeon(TM) 890M Graphics":
            raise ValueError("This camera segment was not rendered on the qualified adapter")
    encoded = perf_counter()
    checked = verify_source_clocks(program,clocks,cancelled,camera_raster=True)
    return (work/"encoder-0.log").read_bytes(), {
        "provider":"indexed-camera", "verified_source_pictures":checked,
        "peak_gpu_local_bytes":result["gpu_local_bytes"], "peak_worker_bytes":result["peak_rss_bytes"],
        "peak_gpu_shared_bytes":result["gpu_nonlocal_bytes"],
        "planning_seconds":prepared-started, "encoder_feed_and_wait_seconds":owned.encoder_seconds,
        "encoder_cpu_seconds":owned.encoder_cpu_seconds, "source_clock_check_seconds":perf_counter()-encoded,
        **({"source_clock": source_clock(program,clocks,cancelled), "native": result} if qualified_only else {})}


def audit_original(state, span, candidate, work, timeout, cancelled, *, clock=None, parallel=False):
    """Independently verify the original raster and every reconstructed picture."""
    output = state['output']
    width,height = output['width'],output['height']
    input_hashes = None
    origin = seek = None
    if clock:
        origin = span.first-clock['independent_prefix_frames']
        seek = Fraction(clock['independent_seek'])
        input_hashes = read_raster_hashes(work/'raster-0.sha256',span.pictures)
    letterboxed_camera = bool(clock and clock['source_orientation']
                              and clock['source_dimensions'][0]*height != clock['source_dimensions'][1]*width)
    upright_camera = bool(clock and not clock['source_orientation'])
    opaque_camera = letterboxed_camera or upright_camera
    split = span.pictures//2
    # The second window must start on a real selected picture, since an
    # exhausted source can only be held if its last picture was decoded.
    # The serial UHD audit used about 1.5 GiB and we keep spare memory for two.
    two_windows = (parallel and letterboxed_camera and span.pictures >= 120
                   and clock['independent_prefix_frames'] <= split
                   and clock['source_pts'][split] != clock['source_pts'][split-1]
                   and psutil.virtual_memory().available >= 4*1024**3)
    started = perf_counter()
    deadline = monotonic()+timeout
    peer_stop = Event()

    def stopping():
        return cancelled() or peer_stop.is_set() or monotonic()>=deadline

    def compare(first,last):
        # Both windows retain the original independent source seek and fps
        # origin. Only their trim on that timeline changes.
        raw = canonical_command(state,span.first+first,span.first+last,span.rate,work,
                                origin=origin,seek=seek,opaque_camera=opaque_camera)
        decode = decode_command(candidate)
        if first or last != span.pictures:
            trim = f'trim=start_frame={first}'
            if last != span.pictures:
                trim += f':end_frame={last}'
            insert = decode.index('-fps_mode')
            decode[insert:insert] = ['-vf',trim]
        expected = input_hashes[first:last] if input_hashes is not None else None
        with (raw_stream(raw,work,stopping) as original,
              raw_stream(decode,work,stopping) as decoded):
            return main10_errors(original,decoded,width,height,last-first,None,
                                 input_hashes=expected,cancelled=stopping)

    if two_windows:
        with ThreadPoolExecutor(max_workers=2) as pool:
            try:
                jobs = [pool.submit(compare,first,last) for first,last in ((0,split),(split,span.pictures))]
                for job in as_completed(jobs):
                    job.result()
            finally:
                peer_stop.set()
        (early_errors, early_hashes), (late_errors, late_hashes) = [job.result() for job in jobs]
        errors, hashes = early_errors+late_errors, early_hashes+late_hashes
    else:
        errors, hashes = compare(0,span.pictures)
    quality = quality_report(errors,width,height,[(0,span.pictures)])
    quality['raster_and_decode_audit_seconds'] = perf_counter()-started
    quality['canonical_raster'] = ('opaque-upright-camera' if upright_camera else
                                   'opaque-camera' if letterboxed_camera else 'full-graph')
    quality['canonical_audit_windows'] = 2 if two_windows else 1
    quality['minimum_absolute_frame'] = span.first+quality['minimum_psnr_frame']
    quality['encoder_input_hashes_checked'] = len(input_hashes or ())
    if input_hashes:
        quality['encoder_input_hash_chain'] = sha256(b''.join(map(bytes.fromhex,input_hashes))).hexdigest()
    return quality, [item.hex() for item in hashes]
