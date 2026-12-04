"""Verify exact cache admission and compare real NV12/P010 compositor readbacks."""

import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from phase3b_stall_campaign import ROOT, WARM_REWIND_PATCH, digest, isolated_native_source, native_build_digest, save, serial


def repeated_key_source(output):
    duplicate = output / "duplicate.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-n", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=60:duration=1",
        "-vf", "setpts=floor(N/2)*2", "-fps_mode", "passthrough", "-c:v", "libx264", "-g", "1",
        "-bf", "0", "-threads", "1", duplicate], check=True, timeout=30)
    decoded = subprocess.check_output(["ffmpeg", "-v", "error", "-i", duplicate, "-frames:v", "2",
        "-fps_mode", "passthrough", "-f", "framemd5", "-"], text=True, timeout=30)
    first, second = [line.split(",") for line in decoded.splitlines() if not line.startswith("#")]
    if first[2] != second[2] or first[-1] == second[-1]:
        raise ValueError("The collision control requires two different decoded images at the same timestamp")
    return duplicate


def check(media, output, current=False):
    output.mkdir(parents=True, exist_ok=False)
    tools = ROOT / "build/tools/architecture"
    zig = tools / "zig/zig-x86_64-windows-0.17.1/zig.exe"
    sdk = tools / "ffmpeg-shared/ffmpeg-9.0.2-full_build-shared"
    env = dict(os.environ, PATH=str(sdk / "bin") + os.pathsep + os.environ["PATH"])
    worker = output / "warm-rewind-check.exe"
    with nullcontext(ROOT) if current else isolated_native_source(WARM_REWIND_PATCH.read_bytes()) as source:
        inputs = native_build_digest(source)
        subprocess.run([zig, "c++", "-std=c++17", "-O2", "-target", "x86_64-windows-gnu",
                        ROOT / "tests/native_warm_rewind.cpp", "-I" + str(source / "native"),
                        "-I" + str(sdk / "include"), "-L" + str(sdk / "lib"),
                        "-lavformat", "-lavcodec", "-lavutil", "-lswscale", "-ld3d11", "-ldxgi", "-o", worker],
                       check=True, timeout=120)
    cases = []
    fixtures = [("nv12", media / "h264-4k60-0.mp4"), ("p010", media / "hevc10-4k5994.mp4")]
    if current:
        fixtures.append(("duplicate", repeated_key_source(output)))
    for label, file in fixtures:
        source = file.resolve()
        stream = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=color_transfer", "-of", "json", source], timeout=20))["streams"][0]
        color = "PQ" if stream.get("color_transfer") == "smpte2084" else "SDR"
        plan = output / f"{label}.plan"
        plan.write_bytes((f"VLOGCRAFT_NATIVE 1\nRATE 60 1\nCANVAS 320 180\nEND 16\nCOLOR {color}\n"
                          f"SOURCE a\t{source}\nCLIP outgoing a 0 8 0 1 60 1 1 0 0 1 0 1 0 0 0 0 8\n"
                          "CLIP incoming a 8 16 0 1 60 1 1 0 0 1 0 1 0 0 0 0 8\n").encode("utf-8"))
        mode = ["duplicate" if label == "duplicate" else "packet"] if current else []
        subprocess.run([worker, plan, output / label, "p010" if label == "p010" else "nv12", *mode],
                       env=env, check=True, timeout=30)
        live, warm = (output / f"{label}-{kind}.rgba16f" for kind in ("live", "warm"))
        if live.stat().st_size != 320 * 180 * 8 or live.read_bytes() != warm.read_bytes():
            raise RuntimeError(f"{label} warm/live composite readbacks differ")
        cases.append({"fixture": label, "format": "p010" if label == "p010" else "nv12", "color": color,
                      "source_sha256": digest(source), "picture_sha256": digest(live),
                      "bytes": live.stat().st_size, "exact_warm_hit": label != "duplicate",
                      "different_successor_clip_and_generation_rejected": True})
    return {"native_inputs": inputs, "candidate_patch_sha256": None if current else digest(WARM_REWIND_PATCH),
            "probe_sha256": digest(worker), "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--current", action="store_true", help="Exercise current checkout, packet binding and repeated keyframe PTS")
    options = parser.parse_args()
    with serial():
        result = check(options.media, options.output.resolve(), options.current)
        save(options.output / "qualification.json", result)
        print(json.dumps(result))
