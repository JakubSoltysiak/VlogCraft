"""Independent comparison of canonical Main10 input with decoded HEVC."""
from contextlib import contextmanager, suppress
from hashlib import sha256
import math
from pathlib import Path
import subprocess
import worker_process
import tempfile
from threading import Event, Thread

import numpy as np

import hdr_render


PEAK_CODE = 1023
PSNR_FLOOR_DB = 50
CHUNK_SAMPLES = 1024*1024
CREATE_FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def read_picture(stream, buffer, frame, label):
    position = 0
    while position < len(buffer):
        length = stream.readinto(buffer[position:])
        if not length:
            raise ValueError(f"The {label} ended before a complete picture {frame}")
        position += length


def main10_errors(raw, decoded, width, height, count, expected_sha256, *, input_hashes=None,
                  cancelled=lambda: False, expect_decoded_end=True):
    """Measure integer Y/U/V squared error and hash decoded pictures in order."""
    if min(width,height,count) < 1 or width%2 or height%2:
        raise ValueError("Main10 4:2:0 audit requires positive even picture dimensions")
    frame_bytes = width*height*3
    reference = memoryview(bytearray(frame_bytes))
    candidate = memoryview(bytearray(frame_bytes))
    original_values = np.frombuffer(reference,dtype="<u2")
    decoded_values = np.frombuffer(candidate,dtype="<u2")
    delta_buffer = np.empty(min(len(original_values),CHUNK_SAMPLES),dtype=np.int32)
    raw_digest = sha256()
    errors, hashes = [], []
    for frame in range(count):
        if cancelled():
            raise RuntimeError('Main10 quality audit cancelled')
        read_picture(raw,reference,frame,"prepared Main10 input")
        read_picture(decoded,candidate,frame,"decoded master")
        if expected_sha256 is not None:
            raw_digest.update(reference)
        if input_hashes is not None and sha256(reference).hexdigest() != input_hashes[frame]:
            raise ValueError(f'The indexed encoder raster differs from the managed original at local picture {frame}')
        hashes.append(sha256(candidate).digest())
        if max(original_values.max(),decoded_values.max()) > PEAK_CODE:
            raise ValueError("The Main10 audit received a sample outside the ten-bit code range")
        squared = 0
        for offset in range(0,len(original_values),len(delta_buffer)):
            stop_at = offset+len(delta_buffer)
            original_chunk = original_values[offset:stop_at]
            delta = delta_buffer[:len(original_chunk)]
            np.subtract(original_chunk,decoded_values[offset:stop_at],out=delta,dtype=np.int32)
            np.square(delta,out=delta)
            squared += int(np.sum(delta,dtype=np.uint64))
        errors.append(squared)
    if raw.read(1) or (expect_decoded_end and decoded.read(1)):
        raise ValueError("The Main10 audit received extra bytes after the final picture")
    if expected_sha256 is not None and raw_digest.hexdigest() != expected_sha256:
        raise ValueError("The prepared Main10 input changed before or during the audit")
    return errors, hashes


def quality_report(errors, width, height, spans):
    """Report overall PSNR from total sample error and enforce the floor without rounding."""
    count = len(errors)
    samples = width*height*3//2
    peak_sum = samples*PEAK_CODE**2
    total_error = sum(errors)

    def psnr(signal, error):
        return 10*math.log10(signal/error) if error else "inf"

    scores = [psnr(peak_sum,error) for error in errors]
    below = [frame for frame,error in enumerate(errors) if error*10**(PSNR_FLOOR_DB//10) > peak_sum]
    minimum = max(range(count),key=errors.__getitem__)
    seams = [{"boundary_frame":first,"previous_frame":first-1,
              "previous_psnr_db":scores[first-1],"first_psnr_db":scores[first]}
             for first,_ in spans[1:]]
    return {
        "passed":not below,
        "quality_floor_db":PSNR_FLOOR_DB,
        "sample_peak":PEAK_CODE,
        "samples_per_picture":samples,
        "frames":count,
        "exact_raw_pictures":errors.count(0),
        "minimum_psnr_db":scores[minimum],
        "minimum_psnr_frame":minimum,
        "overall_psnr_db":psnr(count*peak_sum,total_error),
        "per_frame_psnr_db":scores,
        "per_frame_squared_error":errors,
        "pictures_below_floor":len(below),
        "frames_below_floor":below,
        "seams":seams,
    }


@contextmanager
def raw_stream(command, work, cancelled):
    """Drain a supervised raw decoder or raster without a sequence-sized buffer."""
    done = Event()
    with (tempfile.TemporaryFile() as errors,
          worker_process.popen([str(value) for value in command], cwd=work, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=errors, creationflags=CREATE_FLAGS) as process):
        def watch():
            while not done.wait(.1):
                if cancelled():
                    with suppress(ProcessLookupError):
                        process.kill()
                    return

        watcher = Thread(target=watch, daemon=True)
        watcher.start()
        try:
            yield process.stdout
            if process.wait() or errors.seek(0,2):
                errors.seek(0)
                reason = errors.read(8192).decode('utf8',errors='replace').strip()
                raise ValueError('Independent Main10 raster or decode failed' + (f' ({reason})' if reason else ''))
        finally:
            done.set()
            if process.poll() is None:
                process.kill()
            watcher.join()


def decode_command(candidate):
    return ['ffmpeg','-v','error','-nostdin','-xerror','-noauto_conversion_filters','-threads','2',
            '-i',candidate,'-map','0:v:0','-an','-sn','-dn','-fps_mode','passthrough',
            '-c:v','rawvideo','-pix_fmt','yuv420p10le','-threads:v','1','-f','rawvideo','pipe:1']


def canonical_command(state, first, last, rate, work, *, origin=None, seek=None, opaque_camera=False):
    command = hdr_render.command(state,float(first/rate),float(last/rate),work/f'original-{first}.mov',work,
                                 camera_context=origin,camera_seek=seek,opaque_camera=opaque_camera)
    return [command[0],'-xerror',*command[1:command.index('-c:v')],'-c:v','rawvideo',
            '-threads:v','1','-pix_fmt','yuv420p10le','-f','rawvideo','pipe:1']


def read_raster_hashes(path, pictures):
    lines = Path(path).read_text('ascii').splitlines()
    hashes = [line.rsplit(',',1)[1].strip() for line in lines if line and not line.startswith('#')]
    if len(hashes) != pictures:
        raise ValueError('The indexed encoder did not attest every Main10 input picture')
    return hashes


def compare_mixed_raw(flat, candidate, plan, work, cancelled):
    """Verify each delivery picture against an independent managed raster."""
    errors = []
    index = 0
    with raw_stream(decode_command(candidate),work,cancelled) as decoded:
        for (first,last),route in zip(plan.spans,plan.routes,strict=True):
            count = last-first
            hashes = None
            if route == 'camera':
                hashes = read_raster_hashes(work/f'raster-{index}.sha256',count)
                index += 1
            command = canonical_command(flat,first,last,plan.fps,work,opaque_camera=route=='camera')
            with raw_stream(command,work,cancelled) as raw:
                scores, _ = main10_errors(raw,decoded,plan.width,plan.height,count,None,input_hashes=hashes,
                                          cancelled=cancelled,expect_decoded_end=last==len(plan.frames))
            errors.extend(scores)
    return quality_report(errors,plan.width,plan.height,plan.spans)
