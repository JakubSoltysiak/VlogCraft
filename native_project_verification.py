"""Independent first-export checks for the bounded Radeon 890M straight-cut subset."""
from fractions import Fraction
from pathlib import Path
import json
import re

import numpy as np

import color_management
import managed_grade_routes
import grading
import hdr10plus_export
from hdr10plus_index import SIDE_DATA
import hdr_render
from native_project_plan import Ineligible, run_capture
import render_engine
import sequences
import timing


READ = re.compile(rb"Read frame with in pts (-?\d+), out pts (-?\d+)")
WRITE = re.compile(rb"Writing frame with pts (-?\d+) to pts (-?\d+)")

# The physical camera-range qualification tool opts in to longer trials.
# Application admission retains the original 120-picture fixture contract.
CAMERA_RANGE_FRAMES = 3600


def eligible(state,program,*,camera_range=False,qualification=False,camera_raster=False):
    managed_grade_routes.refuse(state, "Indexed first export", Ineligible)
    flat=sequences.playback(state)
    output=flat["output"]
    contract=color_management.validate_output(output["color"])
    frame_limit=CAMERA_RANGE_FRAMES if camera_range and qualification else 120
    span_limit=8 if camera_range and qualification and camera_raster else 2
    if ((program.width,program.height,program.fps)!=(3840,2160,60) or
        not 2<=len(program.frames)<=frame_limit or len(program.spans)>span_limit or
        not ("mastering" in contract and "maxCLL" in contract)):
        raise Ineligible("First export requires a short UHD60 project with complete HDR mastering declarations")
    profile=(output.get("preset"),output.get("crf"),output.get("bitrate",0))
    if camera_range and profile!=("slow",20,60):
        raise Ineligible("Camera-range first export requires the saved Slow CRF 20 and 60 Mb/s settings")
    if not camera_range and profile!=("ultrafast",15,0):
        raise Ineligible("First export requires the qualified Ultrafast CRF 15 output profile")
    video=[(track,clip) for track in flat["tracks"] if track["type"]=="video" and not track.get("hidden")
           for clip in track["clips"]]
    if (not 1<=len(video)<=span_limit or len({track["id"] for track,_ in video})!=1 or
        len(video)!=len(program.sources) or any(clip["kind"]=="sequence" for track in state["tracks"]
                                                for clip in track["clips"])):
        raise Ineligible(f"First export supports one picture track with at most {span_limit} straight-cut video clips")
    neutral=hdr10plus_export.NEUTRAL.copy()
    for key in ("position","start","volume","audioDetached","bass","treble","pan","compress","hdrExposure"):
        neutral.pop(key)
    for _,clip in video:
        if grading.creative_active(clip):
            raise Ineligible(grading.MANAGED_ERROR)
        if (clip["kind"]!="video" or clip.get("transitionIn") or
            any(clip.get(name,value)!=value for name,value in neutral.items()) or
            set(clip.get("keys",{}))-{"volume"} or clip.get("hdrExposure",0) not in (0,.2) or
            clip.get("inputColor",{}).get("profile","source")!="source"):
            raise Ineligible("First export supports opaque straight cuts, with the qualified neutral or SDR exposure")
        if camera_raster and clip.get("hdrExposure",0)!=0:
            raise Ineligible("Exact opaque camera raster requires neutral exposure")
    for src in program.sources:
        if src.kind!="video" or src.orientation not in ("","transpose=clock") or src.interpretation[3]!="limited":
            raise Ineligible("First export requires qualified limited-range SDR/PQ video and orientation")
    if any(len(layers)!=1 or weight!=-1 for weight,layers in program.frames):
        raise Ineligible("First export requires continuous opaque pictures")
    return flat,contract


def source_ids(src,seek,rate,count,base,origin,cancelled=lambda:False,*,terminal_pts=None):
    command=["ffmpeg","-hide_banner","-loglevel","debug","-nostdin","-xerror","-noautorotate"]
    render_engine._media_input(command,src.path,"video",float(seek),1,count/rate,rate,"video")
    command+=["-map","0:v:0","-vf",f"setpts=PTS/1,fps={rate}:start_time=0:round=up",
              "-frames:v",str(count),"-f","null","-"]
    _,logs=run_capture(command,timeout=max(120,count//4),cancelled=cancelled)
    offset=timing.nearest((origin+seek)/base)
    seen,selected={},{}
    for line in logs.splitlines():
        if event:=READ.search(line):
            seen[int(event[2])]=int(event[1])+offset
        if event:=WRITE.search(line):
            chosen=seen.get(int(event[1]))
            if chosen is None:
                raise Ineligible("The independent source clock returned an incomplete picture")
            selected[int(event[2])]=chosen
    # The reference's framesync repeats the last opaque picture when the
    # camera video ends just before its edit. Reject holes or unproven tails.
    n=len(selected)
    if (terminal_pts is not None and 0<count-n<=6 and set(selected)==set(range(n))
        and n and selected[n-1]==terminal_pts and max(seen.values())==terminal_pts):
        selected.update(dict.fromkeys(range(n,count),terminal_pts))
    if any(index not in selected for index in range(count)):
        raise Ineligible("The independent source clock returned too few pictures")
    return [selected[index] for index in range(count)]


def original_seek_window(anchor, skip, rate, base, origin, last_pts):
    """Seek directly when whole output frames preserve the FFmpeg source-tick phase."""
    if skip:
        elapsed = Fraction(skip, 1)/rate
        ticks = elapsed/base
        local = Fraction(render_engine.media_seek_microseconds(float(anchor+elapsed)), 1_000_000)
        if (ticks.denominator == 1 and local+origin < last_pts*base and
                timing.nearest((local+origin)/base) == timing.nearest((anchor+origin)/base)+ticks):
            return local, 0
    return anchor, skip


def verify_source_clocks(program,clocks,cancelled,*,camera_raster=False):
    checked=0
    for slot,(base,origin,stamps,selected) in clocks.items():
        src=program.sources[slot]
        for first,last in program.spans:
            indices=[index for index in range(first,last) if selected[index]>=0]
            if not indices:
                continue
            if len(indices)!=last-first:
                raise Ineligible("Video selection changed inside a straight-cut span")
            opts={}
            if camera_raster and src.requests[last-1]+origin>=stamps[-1]*base:
                opts["terminal_pts"]=stamps[-1]
            seek,skip=program.source_contexts.get((slot,first),(src.requests[first],0))
            seek,skip=original_seek_window(seek,skip,program.fps,base,origin,stamps[-1])
            expected=source_ids(src,seek,program.fps,skip+last-first,base,origin,cancelled,**opts)[skip:]
            if any(stamps[selected[index]]!=pts for index,pts in zip(indices,expected,strict=True)):
                raise Ineligible("The independent decoder selected a different presentation timestamp")
            checked+=len(expected)
    if checked!=len(program.frames):
        raise Ineligible("The independent decoder did not verify every source picture selection")
    return checked


def source_snapshot(flat,*,include_hidden_audio=False):
    ids={clip.get("assetId") for track in flat["tracks"] if not track.get("hidden") for clip in track["clips"]}
    if include_hidden_audio:
        _,audio=render_engine.active_clips(flat,0,render_engine.sequence_duration(flat))
        ids.update(clip.get("assetId") for _,clip in audio)
    paths=sorted({Path(asset["path"]).resolve(strict=True) for asset in flat["assets"] if asset["id"] in ids})
    result={}
    for path in paths:
        stat=path.stat()
        result[path]=(stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
    return result


def verify_static(frames,contract):
    mastering=contract["mastering"]
    expected={}
    for label,point in zip(("red","green","blue","white_point"),[*mastering["primaries"],mastering["whitePoint"]],strict=True):
        for axis,value in zip(("x","y"),point,strict=True):
            expected[f"{label}_{axis}"]=Fraction(round(value*50000),50000)
    for label,key in (("min_luminance","minLuminance"),("max_luminance","maxLuminance")):
        expected[label]=Fraction(round(mastering[key]*10000),10000)
    master_count=light_count=0
    for frame in frames:
        for row in hdr10plus_export.static_metadata(frame):
            if row["side_data_type"]=="Mastering display metadata":
                if any(key not in row or Fraction(row[key])!=value for key,value in expected.items()):
                    return False
                master_count+=1
            else:
                if (row.get("max_content"),row.get("max_average"))!=(contract["maxCLL"],contract["maxFALL"]):
                    return False
                light_count+=1
    return bool(master_count and light_count)


def verify_audio(flat,candidate,program,work,runner,cancelled):
    entries=[]
    for number,(first,last) in enumerate(program.spans):
        start,end=float(first/program.fps),float(last/program.fps)
        target=work/f"audio-{number}.wav"
        runner(render_engine.segment_command(flat,start,end,target,work,"final","audio"),str(work))
        elapsed=round(end*1_000_000)-round(start*1_000_000)
        entries.append(f"file '{target.name}'\nduration {elapsed/1e6:.6f}\n")
    playlist=work/"audio-only.txt"
    playlist.write_text("".join(entries),encoding="utf8")
    isolated=work/"audio-only.m4a"
    runner(["ffmpeg","-v","error","-nostdin","-f","concat","-safe","0","-i",str(playlist),
            "-c:a","aac","-b:a","192k","-movie_timescale","120000","-movflags","+faststart",str(isolated)],str(work))
    def decoded(path):
        return run_capture(["ffmpeg","-v","error","-threads","2","-i",path,"-map","0:a:0","-f","s16le","-"],
                           cancelled=cancelled)[0]
    return decoded(candidate)==decoded(isolated)


def sample_reference(command,cancelled,*,frames=None,timeout=90):
    if frames is not None:
        # The original managed graph owns cadence, geometry and animation.
        # Sample its completed PQ raster at the full span's original clock.
        script=Path(command[command.index("-/filter_complex")+1])
        graph=script.read_text(encoding="utf8").strip()
        selection="+".join(f"eq(n,{frame})" for frame in frames)
        script.write_text(graph+f";\n[finished]select='{selection}'[audit]\n",encoding="utf8")
        command[command.index("[finished]")]="[audit]"
        command[command.index("-frames:v")+1]=str(len(frames))
        rate=command.index("-r")
        command[rate:rate+2]=["-fps_mode","passthrough"]
    return run_capture([*command[:command.index("-c:v")],"-c:v","rawvideo","-threads:v","1","-f","rawvideo","-"],
                       cancelled=cancelled,timeout=timeout)[0]


def camera_sample_reference(flat,index,picture,program,work,cancelled,clocks):
    fps=program.fps
    command=hdr_render.command(flat,float(index/fps),float((index+1)/fps),work/f"sample-{index}.mov",work)
    if clocks is not None:
        slot=program.frames[picture][1][0][0][8]
        src=program.sources[slot]
        base,origin,stamps,selected=clocks[slot]
        tick=stamps[selected[picture]]
        plane=work/"sample-source.yuv"
        video=src.asset
        # Seek the independently verified source PTS, including terminal holds.
        run_capture(["ffmpeg","-v","error","-nostdin","-y","-ss",f"{max(0.,float(tick*base-origin)-2):.9f}",
                     "-copyts","-noaccurate_seek","-noautorotate","-threads","1","-i",src.path,
                     "-map","0:v:0","-vf",f"settb={base},select=eq(pts\\,{tick})","-frames:v","1","-an",
                     "-pix_fmt",video["pixelFormat"],"-c:v","rawvideo","-threads:v","1","-f","rawvideo",plane],
                    cancelled=cancelled)
        first=command.index("-noautorotate")
        last=command.index("-i",first)+1
        if Path(command[last]).resolve()!=src.path.resolve():
            raise Ineligible("The exact sample does not match the managed camera input")
        command[first:last+1]=["-f","rawvideo","-chroma_sample_location","left","-pixel_format",video["pixelFormat"],"-video_size",
                               f"{video['width']}x{video['height']}","-framerate",str(fps),"-i",str(plane)]
    return sample_reference(command,cancelled)


def sample_score(index,actual,desired):
    if desired.shape!=actual.shape:
        raise Ineligible("The independent renderer did not return exactly one sample picture")
    error=actual.astype(np.float32)-desired
    mse=np.mean(error**2,dtype=np.float64)
    score=float(10*np.log10(1023**2/mse)) if mse else None
    return {"frame":index,"decoded_to_managed_raw_psnr_db":score}


def compare_samples(flat,candidate,program,work,cancelled,clocks=None):
    samples=sorted({index for first,last in program.spans for index in (first,(first+last-1)//2,last-1)})
    filters="select='"+"+".join(f"eq(n,{frame})" for frame in samples)+"'"
    data=run_capture(["ffmpeg","-v","error","-threads","2","-i",candidate,"-vf",filters,
                      "-an","-fps_mode","passthrough","-c:v","rawvideo","-threads:v","1","-f","rawvideo","-"],
                     timeout=max(90,len(program.frames)//4),cancelled=cancelled)[0]
    values=np.frombuffer(data,dtype="<u2").reshape(len(samples),program.width*program.height*3//2)
    return [sample_score(index,actual,np.frombuffer(
        camera_sample_reference(flat,index,index,program,work,cancelled,clocks),dtype="<u2"))
        for index,actual in zip(samples,values,strict=True)]


def verify_delivery(flat,contract,candidate,program,clocks,receipt,work,runner,cancelled,*,
                    camera_raster=False,selection_program=None,sample_pictures=None,full_picture_quality=False):
    if receipt.get("adapter")!="AMD Radeon(TM) 890M Graphics":
        raise Ineligible("First-export delivery is qualified only on the Radeon 890M adapter")
    clip_clocks=verify_source_clocks(selection_program or program,clocks,cancelled,camera_raster=camera_raster)
    video,audio=hdr10plus_export.media(candidate)
    frames=json.loads(run_capture(["ffprobe","-v","error","-select_streams","v:0","-show_frames",
                                   "-show_entries","frame=pts:frame_side_data","-of","json",candidate],
                                  timeout=max(90,len(program.frames)//4),cancelled=cancelled)[0])["frames"]
    count=len(program.frames)
    end=timing.sample_at(count,program.fps)
    if ((video["width"],video["height"],video["time_base"],video["duration_ts"])!=
        (program.width,program.height,"1/120000",int(count*120000/program.fps)) or
        Fraction(video["avg_frame_rate"])!=program.fps or len(frames)!=count or
        any(int(frame["pts"])*program.fps!=index*120000 for index,frame in enumerate(frames)) or
        (audio["time_base"],audio["start_pts"],audio["duration_ts"],audio["channels"],audio["channel_layout"])!=
        ("1/48000",0,end,2,"stereo") or audio["sample_rate"]!="48000" or not verify_static(frames,contract)):
        raise Ineligible("The first-export delivery declarations or clocks did not match the project")
    if any(sum(row.get("side_data_type")==SIDE_DATA for row in frame.get("side_data_list",()))!=1 for frame in frames):
        raise Ineligible("The first-export HDR10+ metadata count did not match the picture clock")
    if full_picture_quality:
        from hdr10plus_bitstream import probe_streams
        from main10_quality import compare_mixed_raw
        from mixed_project_delivery import packet_timeline
        from original_timeline_audio import encode_aac, render_pcm, verify_aac

        timeline = packet_timeline(candidate,video,program.fps,count,cancelled)
        if video.get('chroma_location') != 'left' or not verify_static(frames[:1],contract):
            raise Ineligible('First-export chroma or initial static HDR metadata is incomplete')
        pcm = work/'original.wav'
        render_pcm(flat,0,count,pcm,work,runner,cancelled)
        comparison = work/'original.m4a'
        encode_aac(pcm,comparison,runner,work)
        stream, = probe_streams(comparison)['streams']
        expected = verify_aac(comparison,stream,end,work/'original-decoded.wav',runner,cancelled)
        audio_exact = verify_aac(candidate,audio,end,work/'delivery-decoded.wav',runner,cancelled) == expected
        quality = compare_mixed_raw(flat,candidate,program,work,cancelled)
        return dict(passed=audio_exact and quality['passed'],verified_source_pictures=clip_clocks,
                    exact_video_pts=True,exact_decoded_pcm=audio_exact,audio_endpoint_samples=end,
                    static_hdr_matches=True,hdr10plus_picture_associations=len(timeline),
                    raw_input_quality=quality,unsampled_pictures=0)
    audio_exact=verify_audio(flat,candidate,program,work,runner,cancelled)
    sampled=(sample_pictures(flat,candidate,program,work,cancelled,clocks) if sample_pictures else
             compare_samples(flat,candidate,program,work,cancelled,clocks if camera_raster else None))
    quality=all(row["decoded_to_managed_raw_psnr_db"] is None or row["decoded_to_managed_raw_psnr_db"]>=50 for row in sampled)
    return dict(passed=audio_exact and quality,verified_source_pictures=clip_clocks,exact_video_pts=True,
                exact_decoded_pcm=audio_exact,audio_endpoint_samples=end,static_hdr_matches=True,
                hdr10plus_picture_associations=count,visual_checks=sampled,unsampled_pictures=count-len(sampled))
