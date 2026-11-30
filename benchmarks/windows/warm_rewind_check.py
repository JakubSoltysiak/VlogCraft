"""Verify exact cache admission and compare real NV12/P010 compositor readbacks."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from phase3b_stall_campaign import ROOT, WARM_REWIND_PATCH, digest, isolated_native_source, save, serial


def check(media, output):
    output.mkdir(parents=True, exist_ok=False)
    tools = ROOT / "build/tools/architecture"
    zig = tools / "zig/zig-x86_64-windows-0.17.1/zig.exe"
    sdk = tools / "ffmpeg-shared/ffmpeg-9.0.2-full_build-shared"
    env = dict(os.environ, PATH=str(sdk / "bin") + os.pathsep + os.environ["PATH"])
    worker = output / "warm-rewind-check.exe"
    with isolated_native_source(WARM_REWIND_PATCH.read_bytes()) as source:
        subprocess.run([zig, "c++", "-std=c++17", "-O2", "-target", "x86_64-windows-gnu",
                        ROOT / "tests/native_warm_rewind.cpp", "-I" + str(source / "native"),
                        "-I" + str(sdk / "include"), "-L" + str(sdk / "lib"),
                        "-lavformat", "-lavcodec", "-lavutil", "-lswscale", "-ld3d11", "-ldxgi", "-o", worker],
                       check=True, timeout=120)
    cases = []
    for label, file in (("nv12", "h264-4k60-0.mp4"), ("p010", "hevc10-4k5994.mp4")):
        source = (media / file).resolve()
        stream = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=color_transfer", "-of", "json", source], timeout=20))["streams"][0]
        color = "PQ" if stream.get("color_transfer") == "smpte2084" else "SDR"
        plan = output / f"{label}.plan"
        plan.write_bytes((f"VLOGCRAFT_NATIVE 1\nRATE 60 1\nCANVAS 320 180\nEND 16\nCOLOR {color}\n"
                          f"SOURCE a\t{source}\nCLIP outgoing a 0 8 0 1 60 1 1 0 0 1 0 1 0 0 0 0 8\n"
                          "CLIP incoming a 8 16 0 1 60 1 1 0 0 1 0 1 0 0 0 0 8\n").encode("utf-8"))
        subprocess.run([worker, plan, output / label, label], env=env, check=True, timeout=30)
        live, warm = (output / f"{label}-{kind}.rgba16f" for kind in ("live", "warm"))
        if live.stat().st_size != 320 * 180 * 8 or live.read_bytes() != warm.read_bytes():
            raise RuntimeError(f"{label} warm/live composite readbacks differ")
        cases.append({"format": label, "color": color, "source_sha256": digest(source), "picture_sha256": digest(live),
                      "bytes": live.stat().st_size, "exact_warm_hit": True,
                      "different_successor_clip_and_generation_rejected": True})
    return {"candidate_patch_sha256": digest(WARM_REWIND_PATCH), "probe_sha256": digest(worker), "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("media", type=Path)
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    with serial():
        result = check(options.media, options.output.resolve())
        save(options.output / "qualification.json", result)
        print(json.dumps(result))
