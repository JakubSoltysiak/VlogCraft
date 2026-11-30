"""Check original HDR picture dispatch without a workstation GPU."""
from bisect import bisect_right
from fractions import Fraction
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from benchmarks.phase3a_segment_provider import audit_original
from benchmarks.phase3a_segment_resume import Span
import hdr10plus_master
import hdr_render
import mixed_continuous
import mixed_export
from main10_quality import canonical_command
import native_project_plan
from native_project_render import camera_raster_input, export_native
from native_project_verification import verify_audio, verify_source_clocks
import render_engine
import server
from test_hdr_color import project


class MixedExportTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def asset(self, kind, filename, **properties):
        return {"id":filename, "kind":kind, "path":str(self.root/filename),
                "name":filename, "duration":1, **properties}

    def state(self, width, height):
        camera = self.asset("video", "camera.mp4", width=width, height=height, codec="h264",
                            colorPrimaries="bt709", colorTransfer="bt709", colorSpace="bt709",
                            colorRange="tv", pixelFormat="yuv420p", sampleAspectRatio="unknown")
        photo = self.asset("image", "photo.jpg")
        pixels = Image.new("RGB", (24,40), "#345678")
        pixels.paste("white", (8,4,14,22))
        exif = pixels.getexif()
        exif[274] = 6
        pixels.save(photo["path"], exif=exif)
        audio = self.asset("audio", "tone.wav")
        state = project([], width=width, height=height)
        state["output"].update(fps=60, preset="slow", crf=20, bitrate=60)
        state["assets"] = [camera, photo, audio]
        first = server.default_clip(camera)
        first.update(end=4/60, inputColor={"profile":"source", "range":"auto", "pixelAspect":"square"})
        still = server.default_clip(photo,4/60)
        still.update(end=5/60, opacity=.6, scale=1.2, x=.1)
        last = server.default_clip(camera,9/60)
        last.update(start=.1, end=.1+4/60, inputColor=first["inputColor"])
        sound = server.default_clip(audio,2/60)
        sound.update(end=9/60, volume=.33)
        state["tracks"] = [
            {"id":"video", "type":"video", "clips":[first,still,last]},
            {"id":"audio", "type":"audio", "clips":[sound]},
        ]
        return state

    def test_sources_and_ranges_compact_only_native_camera_instructions(self):
        state = self.state(3840,2160)
        Path(state["assets"][0]["path"]).touch()
        plan = mixed_export.compile_mixed(state,self.root)
        self.assertEqual(plan.spans, ((0,2),(2,4),(4,9),(9,11),(11,13)))
        self.assertEqual(plan.routes, ("camera","camera","managed","camera","camera"))
        self.assertEqual(plan.camera.spans, [(0,2),(2,4),(4,6),(6,8)])
        self.assertEqual(set(plan.camera.sources[0].requests), {0,1,2,3})
        self.assertEqual(plan.camera.sources[0].requests[2], Fraction(16667,500000))
        self.assertEqual(plan.camera.sources[1].requests[6], Fraction(66667,500000))
        first = state["tracks"][0]["clips"][0]
        first["opacity"] = .9
        self.assertEqual(mixed_export.compile_mixed(state,self.root).routes,
                         ("managed","managed","managed","camera","camera"))

    def test_wrong_renderer_range_cannot_advance_either_provider(self):
        state = self.state(3840,2160)
        Path(state["assets"][0]["path"]).touch()
        plan = mixed_export.compile_mixed(state,self.root)
        native = Mock()
        dispatch = mixed_export.MixedVideo(state,plan,native)
        with self.assertRaisesRegex(native_project_plan.Ineligible,"changed an original mixed span"):
            dispatch([],str(self.root),1,3)
        native.assert_not_called()
        native.run.assert_not_called()
        with self.assertRaisesRegex(native_project_plan.Ineligible,"complete every"):
            dispatch.receipt()

    def test_source_alias_is_refused_before_fallback(self):
        state = self.state(3840,2160)
        original = Path(state["assets"][0]["path"])
        original.write_bytes(b"original")
        alias = self.root/"alias.mp4"
        os.link(original,alias)
        fallback = Mock()
        with self.assertRaisesRegex(ValueError,"different from source media"):
            export_native(state,alias,None,self.root/"worker",None,first_time=True,camera_range=True,
                          qualification=True,camera_raster=True,mixed=True,diagnostics=self.root/"logs",
                          fallback=fallback,publish=os.replace)
        fallback.assert_not_called()
        self.assertEqual(original.read_bytes(),b"original")

    def recorded_fixture(self):
        state = self.state(128,72)
        camera, _, audio = state["assets"]
        camera_tags = ["-color_primaries","bt709","-color_trc","bt709","-colorspace","bt709","-color_range","tv"]
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=teal:s=128x72:r=60:d=1",
                        "-f","lavfi","-i","sine=frequency=240:sample_rate=48000:duration=1",
                        "-c:v","libx264","-x264-params","colorprim=bt709:transfer=bt709:colormatrix=bt709:fullrange=off",
                        "-pix_fmt","yuv420p","-chroma_sample_location","left",
                        *camera_tags,"-c:a","aac",camera["path"]], check=True)
        camera["hasAudio"] = True
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",
                        "sine=frequency=600:sample_rate=48000:duration=1",audio["path"]], check=True)
        spans = tuple(render_engine.frame_spans(state,Fraction(60)))
        routes = ("camera","camera","managed","camera","camera")
        indexed = native_project_plan.compile_project(
            state,self.root,camera_raster=True,camera_spans=[span for span,route in zip(spans,routes) if route=="camera"])
        plan = mixed_export.MixedPlan(128,72,Fraction(60),spans,routes,indexed)
        raw = subprocess.run(["ffmpeg","-v","error","-i",camera["path"],"-frames:v","1","-pix_fmt","nv12",
                              "-f","rawvideo","-"], check=True, capture_output=True).stdout
        return state,plan,raw

    def test_neutral_camera_audit_matches_full_managed_raster(self):
        state = self.state(128,72)
        camera = state["assets"][0]
        for transfer, encoder in (("bt709", "libx264"), ("smpte2084", "libx265")):
            pq = transfer == "smpte2084"
            primaries = "bt2020" if pq else "bt709"
            matrix = "bt2020nc" if pq else "bt709"
            pixel_format = "yuv420p10le" if pq else "yuv420p"
            camera.update(codec="hevc" if pq else "h264", colorPrimaries=primaries,
                          colorTransfer=transfer, colorSpace=matrix, pixelFormat=pixel_format)
            encoder_options = ["-x265-params","pools=1:frame-threads=1"] if pq else []
            subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","testsrc2=s=128x72:r=60:d=1",
                            "-vf","setpts=4*floor(N/3)+mod(N\\,3)","-fps_mode","vfr",
                            "-c:v",encoder,"-preset","ultrafast","-threads:v","1",*encoder_options,
                            "-pix_fmt",pixel_format,"-chroma_sample_location","left",
                            "-color_primaries",primaries,"-color_trc",transfer,"-colorspace",matrix,
                            "-color_range","tv",camera["path"]],check=True,capture_output=True)
            for rotation in (0, -90):
                for origin, seek in ((None, None), (0, Fraction(0))):
                    with self.subTest(transfer=transfer,rotation=rotation,origin=origin):
                        def raster(opaque):
                            command = canonical_command(state,2,4,Fraction(60),self.root,
                                                        origin=origin,seek=seek,opaque_camera=opaque)
                            return subprocess.run(command,check=True,capture_output=True).stdout

                        baseline = raster(False)
                        self.assertEqual(len(baseline),128*72*3*2)
                        self.assertEqual(raster(True),baseline)

        state["tracks"][0]["clips"][0]["opacity"] = .75
        with self.assertRaisesRegex(ValueError,"opaque neutral camera"):
            canonical_command(state,0,2,Fraction(60),self.root,opaque_camera=True)

    def test_portrait_camera_audit_keeps_the_final_picture_hold(self):
        state, _, _ = self.recorded_fixture()
        state["assets"][0]["rotation"] = -90
        clip = state["tracks"][0]["clips"][0]
        clip["end"] = 1.2
        state["tracks"][0]["clips"] = [clip]
        frames = []
        for opaque in (False,True):
            command = canonical_command(state,54,72,Fraction(60),self.root,
                                        origin=0,seek=Fraction(0),opaque_camera=opaque)
            frames.append(subprocess.run(command,check=True,capture_output=True).stdout)

        self.assertEqual(len(frames[0]),128*72*3*18)
        self.assertEqual(frames[0],frames[1])

    def test_upright_audit_keeps_black_at_source_exhaustion(self):
        state, _, _ = self.recorded_fixture()
        clip = state["tracks"][0]["clips"][0]
        clip["end"] = 1.2
        state["tracks"][0]["clips"] = [clip]
        size = 128*72*3
        rasters = []
        for opaque in (False,True):
            command = canonical_command(state,54,72,Fraction(60),self.root,
                                        origin=0,seek=Fraction(0),opaque_camera=opaque)
            graph = Path(command[command.index("-/filter_complex")+1]).read_text("utf8")
            self.assertEqual("blend=all_mode=normal:all_opacity=0" in graph,opaque)
            rasters.append(subprocess.run(command,check=True,capture_output=True).stdout)

        self.assertEqual(len(rasters[0]),18*size)
        self.assertEqual(rasters[0],rasters[1])
        black = b"\x40\x00"*(128*72)+b"\x00\x02"*(128*72//2)
        self.assertEqual(rasters[1][-size:],black)
        self.assertNotEqual(rasters[1][:size],black)

    def test_parallel_audit_preserves_vfr_prefix_and_terminal_hold(self):
        state = self.state(128,72)
        camera = state["assets"][0]
        camera["rotation"] = -90
        clip = state["tracks"][0]["clips"][0]
        clip["end"] = 2.2
        state["tracks"][0]["clips"] = [clip]
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=s=128x72:r=50:d=2",
                        "-vf","setpts=N+floor(N/20)","-fps_mode","vfr",
                        "-c:v","libx264","-threads:v","1","-pix_fmt","yuv420p",
                        "-chroma_sample_location","left",camera["path"]],check=True,capture_output=True)
        span = Span(10,130,10,Fraction(60))
        command = canonical_command(state,span.first,span.last,span.rate,self.root,
                                    origin=0,seek=Fraction(0),opaque_camera=True)
        original = subprocess.run(command,check=True,capture_output=True).stdout
        size = 128*72*3
        self.assertEqual(len(original),size*span.pictures)
        self.assertEqual(original[-size:],original[-2*size:-size])
        self.assertNotEqual(original[size*59:size*60],original[size*60:size*61])
        attestation = self.root/"raster-0.sha256"
        stamps = [f"{index},{sha256(original[at:at+size]).hexdigest()}"
                  for index,at in enumerate(range(0,len(original),size))]
        attestation.write_text("\n".join(stamps),"ascii")
        candidate = self.root/"candidate.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","rawvideo","-pix_fmt","yuv420p10le",
                        "-video_size","128x72","-framerate","60","-i","pipe:0","-c:v","libx265",
                        "-preset","ultrafast","-x265-params","pools=1:frame-threads=1:lossless=1",
                        str(candidate)],input=original,check=True,capture_output=True)
        source_ticks = [index+index//20 for index in range(100)]
        selected = [source_ticks[bisect_right(source_ticks, frame*Fraction(5,6))-1] for frame in range(10,130)]
        clock = dict(independent_prefix_frames=10, independent_seek="0", source_orientation="transpose=clock",
                     source_dimensions=[72,128], source_pts=selected)
        with patch("benchmarks.phase3a_segment_provider.psutil.virtual_memory",return_value=SimpleNamespace(available=8*1024**3)):
            serial, serial_hashes = audit_original(state,span,candidate,self.root,30,lambda:False,clock=clock)
            parallel, parallel_hashes = audit_original(state,span,candidate,self.root,30,lambda:False,clock=clock,parallel=True)
            self.assertEqual(serial["canonical_audit_windows"],1)
            self.assertEqual(parallel["canonical_audit_windows"],2)
            self.assertEqual(parallel["encoder_input_hash_chain"],serial["encoder_input_hash_chain"])
            self.assertEqual(parallel["per_frame_squared_error"],[0]*span.pictures)
            self.assertEqual(parallel_hashes,serial_hashes)
            stamps[-1] = "119,"+"0"*64
            attestation.write_text("\n".join(stamps),"ascii")
            with self.assertRaisesRegex(ValueError,"indexed encoder raster differs"):
                audit_original(state,span,candidate,self.root,30,lambda:False,clock=clock,parallel=True)

    def test_shared_encoder_boundaries_preserve_camera_still_and_audio(self):
        state,plan,raw = self.recorded_fixture()
        indexed = plan.camera
        camera_spans = iter(indexed.spans)

        class CameraPipe:
            @staticmethod
            def cancelled():
                return False

            def check(self):
                pass

            def run(self, command, cwd):
                render_engine._run(command,cwd)

            def __call__(self, command, cwd):
                first,last = next(camera_spans)
                raster, frame_bytes = camera_raster_input(indexed,first,last)
                self_test.assertEqual(len(raw),frame_bytes)
                raster += command[command.index("-an",command.index("-/filter_complex")):]
                subprocess.run(raster,cwd=cwd,input=raw*(last-first),check=True,capture_output=True)

        self_test = self
        provider = CameraPipe()
        dispatch = mixed_export.MixedVideo(state,plan,provider)
        candidate, reference = self.root/"candidate.mp4", self.root/"reference.mp4"
        render_engine.render(state,candidate,self.root/"mixed",popen=provider.run,picture_runner=dispatch)
        render_engine.render(state,reference,self.root/"managed")
        self.assertEqual((dispatch.receipt()["camera_pictures"],dispatch.receipt()["managed_pictures"]), (8,5))

        def decoded(path):
            return subprocess.run(["ffmpeg","-v","error","-i",str(path),"-map","0:v:0","-map","0:a:0",
                                   "-f","framemd5","-"], check=True,capture_output=True).stdout

        self.assertEqual(decoded(candidate),decoded(reference))
        self.assertTrue(verify_audio(state,candidate,plan,self.root,provider.run,provider.cancelled))
        clocks = native_project_plan.write_sources(self.root/"fixture-sources.bin",indexed,
                                                  camera_range=True,first_time=True,
                                                  keyframe_seek=True,camera_raster=True)
        self.assertEqual(verify_source_clocks(indexed,clocks,provider.cancelled,camera_raster=True),8)
        samples = mixed_export.compare_mixed_samples(state,candidate,plan,self.root,provider.cancelled,clocks)
        self.assertEqual([score["frame"] for score in samples], [0,1,2,3,4,6,8,9,10,11,12])

    def test_continuous_export_matches_a_separately_rendered_full_encoder_context(self):
        state,plan,raw = self.recorded_fixture()
        reference_work = self.root/"continuous-reference"
        reference_work.mkdir()
        reference = reference_work/"reference.mp4"
        source_planes = self.root/"decoder-fixture.bin"
        source_planes.write_bytes(raw*len(plan.camera.frames))
        oracle = bytearray()
        for first,last in plan.spans:
            managed = hdr_render.command(state,float(first/plan.fps),float(last/plan.fps),
                                         reference_work/f"source-{first}.mov",reference_work)
            command = managed[:managed.index("-c:v")]+["-c:v","rawvideo","-threads:v","1","-f","rawvideo","-"]
            oracle.extend(subprocess.run(command,check=True,capture_output=True).stdout)
        reference_video = reference_work/"continuous.mov"
        encoder = mixed_continuous.encoder_command(managed,plan,reference_video,2)
        subprocess.run(encoder,input=oracle,check=True,capture_output=True)
        static = reference_work/"static.mp4"
        mixed_continuous.mux_audio(state,plan,reference_video,static,reference_work,render_engine._run)
        hdr10plus_master.author(static,reference,reference_work,plan.fps,len(plan.frames),
                               render_engine._run,lambda *_:None,lambda:False)

        worker = SimpleNamespace(environment=dict(os.environ),command=[
            sys.executable,"-c",
            "import shutil, sys; shutil.copyfileobj(open(sys.argv[1], 'rb'), sys.stdout.buffer)",
            str(source_planes),
        ])
        output = self.root/"mixed-continuous.mp4"
        with (patch.object(mixed_continuous,"compile_mixed",return_value=plan),
              patch.object(mixed_continuous,"ProjectVideo",return_value=worker),
              patch.object(mixed_continuous,"collect",return_value={"frames":len(plan.camera.frames)})):
            receipt = mixed_continuous.export_continuous(
                state,output,self.root/"candidate-work",None,None,reference=reference,
                reference_sha256=sha256(reference.read_bytes()).hexdigest(),
                prepared_main10_sha256=sha256(oracle).hexdigest())
        self.assertTrue(output.is_file())
        self.assertTrue(receipt["passed"])
        self.assertTrue(receipt["spans"][2]["held"])
        self.assertEqual(receipt["equal_coded_pictures"],len(plan.frames))
        self.assertEqual(receipt["independent"]["exact_decoded_pictures"],len(plan.frames))
        self.assertTrue(receipt["independent"]["exact_decoded_pcm"])
        self.assertEqual(receipt["independent"]["hdr10plus_records_matching_reference"],len(plan.frames))
