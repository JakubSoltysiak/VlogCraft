"""Qualify installed Windows audio transport with process-tree WASAPI loopback.

Run using the same Python environment as tests/windows_audio_mastering.py.
Choose an unused short results path under the local, ignored build directory.
The project files and canonical 48 kHz stereo s16 PCM references come from
the practical audio fixture. Each route owns one isolated application instance.
Capture WAVs, references, and event traces stay in the local results directory.
"""

import argparse
import base64
from contextlib import contextmanager
from hashlib import file_digest
import json
from pathlib import Path
from queue import Empty, Queue
import shutil
import subprocess
import sys
import threading
from urllib.parse import parse_qs, urlsplit

import psutil
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from windows_audio_loopback_signal import TOLERANCES, calibration_wave, inspect_route
from windows_audio_loopback_wasapi import default_render_endpoint, qpc_100ns


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from windows_session import session


ROUTES = ("original", "proxy", "native")
TIMEOUT = 45_000
TRACE = """() => {
    const audio = typeof renderedSound === 'undefined' ? null : renderedSound;
    const program = item => item && {id: item.id, master: item.mastered,
        start: item.firstFrame, end: item.lastFrame, pcm: item.pcm?.length || 0,
        first_sample: item.firstSample, last_sample: item.lastSample,
        decoded_ready_state: item.media?.readyState ?? null, media_hidden: item.media?.hidden ?? null,
        worker_stage_ms: item.timingsMs || null};
    return {
    playing: isPlaying, frame: frameIndex(playhead), seconds: playhead,
    engine: $('playbackEngine').value, monitor: $('programPreviewStatus').textContent,
    contextHz: typeof mixer === 'undefined' ? null : mixer?.sampleRate,
    pending: renderedEnabled() ? renderedLoading : !!(nativeState.seeking || nativeState.seekAudio),
    program: program(renderedCurrent),
    prepared_successor: typeof renderedNext === 'undefined' ? null : program(renderedNext),
    scheduled_audio: audio ? {count: audio.scheduled?.length || 0,
        remaining_ms: audio.scheduled?.length ? Math.max(0,(audio.scheduled.at(-1).until-audio.context.currentTime)*1000) : 0} : null,
    generation: nativeSelected() ? nativeState.generation : null,
    sent: nativeSelected() ? nativeState.sent : null,
    waiting: nativeSelected() ? nativeState.ack?.waiting : null
};}"""


def save_json(path, content):
    path.write_text(json.dumps(content, indent=2), encoding="utf-8")


@contextmanager
def recorder(pid, folder, buffer_ms):
    # A stdin stop signal gives the recorder time to drain and finalize its WAV.
    with (folder / "recorder.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, "-u", str(Path(__file__).with_name(
            "windows_audio_loopback_wasapi.py")), str(pid), str(folder), str(buffer_ms)],
            text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
            creationflags=subprocess.CREATE_NO_WINDOW)
        messages = Queue()
        threading.Thread(target=lambda: messages.put(process.stdout.readline()), daemon=True).start()
        try:
            try:
                ready = json.loads(messages.get(timeout=15))
            except (Empty, ValueError) as error:
                raise RuntimeError(f"Capture recorder failed to start, see {folder / 'recorder.log'}") from error
            ready.update(recorder_launcher_pid=process.pid, windows_build=sys.getwindowsversion().build)
            save_json(folder / "recorder.json", ready)
            yield
        finally:
            try:
                if process.poll() is None:
                    process.communicate("q", timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise
            finally:
                process.stdin.close()
                process.stdout.close()
            if process.returncode:
                raise RuntimeError(f"Capture recorder exited {process.returncode}, see {folder / 'recorder.log'}")


def process_tree(pid):
    root = psutil.Process(pid)
    rows = []
    for process in [root, *root.children(recursive=True)]:
        try:
            command = process.cmdline()
            kinds = [item for item in command if item.startswith(("--type=", "--utility-sub-type="))]
            rows.append(dict(pid=process.pid, parent_pid=process.ppid(), image=process.name(), role=" ".join(kinds)))
        except psutil.NoSuchProcess:
            continue
    return rows


def monitored_boundaries(events, comparisons):
    if "route" not in events:
        return {}
    route = events["route"]
    fps = route["fps"]
    if route["name"] == "native":
        windows = []
        for row in events["requests"]:
            if row.get("status") == 200 and row.get("end_frame"):
                query = parse_qs(urlsplit(row["path"]).query)
                windows.append((row["qpc"], int(query["generation"][0]),
                                int(query["frame"][0]), int(row["end_frame"])))
    else:
        blocks = {row["program"]["start"] for row in events["renderer_trace"]
                  if (row["program"] and row["program"]["master"] and "start" in row["program"])}
        boundaries = blocks - {0}
    crossed = {}
    for name, result in comparisons.items():
        if name == "calibration" or "first_sequence_ms" not in result:
            continue
        begin, end = result["first_sequence_ms"], result["last_sequence_ms"]
        if route["name"] == "native":
            # Other seeks can prepare overlapping ranges at different frame offsets.
            start_frame = int(begin * fps / 1000)
            candidates = [w for w in windows if w[0] <= result["first_verified_qpc_100ns"]
                          and w[2] <= start_frame < w[3]]
            generation = max(candidates)[1] if candidates else None
            active = [w for w in windows if w[1] == generation and w[0] <= result["last_verified_qpc_100ns"]]
            boundaries = {w[2] for w in active} & {w[3] for w in active}
        crossed[name] = {"audio_window_boundaries": [frame for frame in sorted(boundaries)
                                                      if begin < frame / fps * 1000 < end],
                         "ordinary_cut_count": sum(begin < frame / fps * 1000 < end
                                                   for frame in range(60, route["frames"], 60))}
    return crossed


class Transport:
    def __init__(self, page, folder):
        self.page, self.folder = page, folder
        self.events = {"commands": [], "intervals": [], "quiet": [], "requests": [], "wait_failures": []}
        page.on("request", self.request)
        page.on("response", self.response)
        page.evaluate("""snapshot => {
            const read = new Function('return (' + snapshot + ')()');
            window.loopbackTrace = [];
            window.loopbackTraceTimer = setInterval(() => {
                const row = read();
                row.browser_ms = performance.now();
                window.loopbackTrace.push(row);
            }, 100);
        }""", TRACE)

    def request(self, request):
        path = request.url.split("/api/")[-1]
        if path.startswith("native/audio?") or path == "preview" and request.method == "POST":
            self.events["requests"].append(dict(phase="request", qpc=qpc_100ns(), path=path,
                                                payload=request.post_data_json))

    def response(self, response):
        path = response.url.split("/api/")[-1]
        if path.startswith("native/audio?"):
            self.events["requests"].append(dict(phase="response", qpc=qpc_100ns(), path=path,
                                                status=response.status, end_frame=response.headers.get("x-end-frame")))

    def persist(self):
        save_json(self.folder / "events.json", self.events)

    def command(self, name, script):
        before = qpc_100ns()
        state = self.page.evaluate("""([script, snapshot]) => {
            const read = new Function('return (' + snapshot + ')()');
            const previous = read();
            const browser_ms = performance.now();
            new Function(script)();
            return {previous, next: read(), browser_ms};
        }""", [script, TRACE])
        after = qpc_100ns()
        event = dict(name=name, qpc_before=before, qpc_after=after, **state)
        self.events["commands"].append(event)
        self.persist()
        return event

    def seek(self, name, frame):
        return self.command(name, f"seek(atFrame({int(frame)}))")

    def finish(self, name, start, end, target, *, expected_end=None, editor_end_observed=None):
        self.events["intervals"].append(dict(name=name, start=start, end=end,
                                             target_seconds=target, expected_end=expected_end,
                                             editor_end_observed_qpc_100ns=editor_end_observed))
        self.persist()

    def quiet(self, name, begin):
        self.events["quiet"].append(dict(name=name, begin=begin, end=qpc_100ns()))
        self.persist()

    def wait(self, condition, argument, description, timeout=TIMEOUT):
        try:
            self.page.wait_for_function(condition, arg=argument, timeout=timeout)
            return True
        except PlaywrightTimeoutError:
            self.events["wait_failures"].append({"target": description, "qpc": qpc_100ns(),
                                                 "state": self.page.evaluate(TRACE)})
            self.persist()
            return False

    def reached(self, frame, engine):
        return self.wait(
            """([frame, engine]) => isPlaying && $('playbackEngine').value === engine &&
                   (engine === 'native' ? nativeState.prepared && !nativeState.seeking : renderedCurrent?.mastered) &&
                   frameIndex(playhead) >= frame""", [frame, engine], f"{engine} frame {frame}")

    def prepare_calibration(self, *, stereo):
        rendered = calibration_wave(stereo=stereo)
        (self.folder / "calibration.wav").write_bytes(rendered)
        self.page.evaluate("""async payload => {
            const context = new AudioContext({sampleRate: 48000});
            const source = context.createBufferSource();
            const meter = context.createAnalyser();
            const bytes = Uint8Array.from(atob(payload), c => c.charCodeAt(0));
            source.buffer = await context.decodeAudioData(bytes.buffer);
            source.connect(meter);
            meter.connect(context.destination);
            const button = document.createElement('button');
            button.id = 'loopbackCalibration';
            button.textContent = 'Play loopback calibration';
            Object.assign(button.style, {position:'fixed', top:'4px', left:'4px', zIndex: '2147483647'});
            button.onclick = async () => {
                if (button.dataset.ready !== 'true') {
                    await context.resume();
                    button.dataset.ready = 'true';
                    return;
                }
                source.start(context.currentTime + 0.1);
                button.dataset.playing = 'true';
            };
            window.loopbackCalibration = {context, source, meter};
            document.body.append(button);
        }""", base64.b64encode(rendered).decode("ascii"))
        self.page.click("#loopbackCalibration", timeout=5000)
        self.page.wait_for_selector("#loopbackCalibration[data-ready=true]", timeout=5000)

    def audio_service(self, app_pid):
        for _ in range(30):
            family = process_tree(app_pid)
            utility = [row for row in family if "audio.mojom.AudioService" in row["role"]]
            if len(utility) == 1:
                return utility[0]["pid"]
            self.page.wait_for_timeout(100)
        raise RuntimeError("Owned WebView2 AudioService PID was not uniquely enumerated")

    def calibrate(self, app_pid, *, stop_control=False, worklet_stop_control=False):
        start = {"name": "calibration", "qpc_before": qpc_100ns()}
        self.page.click("#loopbackCalibration", timeout=5000)
        start["qpc_after"] = qpc_100ns()
        self.page.wait_for_selector("#loopbackCalibration[data-playing=true]", timeout=5000)
        self.page.wait_for_timeout(500)
        self.events["calibration_web_audio"] = self.page.evaluate("""() => {
            const {context, source, meter} = window.loopbackCalibration;
            const frames = new Float32Array(meter.fftSize);
            meter.getFloatTimeDomainData(frames);
            return {state: context.state, contextTime: context.currentTime,
                    duration: source.buffer.duration, sampleRate: context.sampleRate,
                    sourcePeak: frames.reduce((p, x) => Math.max(p, Math.abs(x)), 0)};
        }""")
        family = process_tree(app_pid)
        self.events["calibration_process_tree"] = family
        try:
            endpoint = default_render_endpoint({row["pid"] for row in family})
        except OSError as error:
            endpoint = {"metadata_error": str(error)}
        self.events["default_render_endpoint_during_calibration"] = endpoint
        self.page.wait_for_timeout(6800)
        self.finish("calibration", start, qpc_100ns(), 0, expected_end=7)
        if stop_control:
            # Nothing from the timeline is playing. Measure the same WebView's already-buffered output.
            for attempt in range(3):
                self.page.evaluate("""() => {
                    const {context, source, meter} = window.loopbackCalibration;
                    const control = context.createBufferSource();
                    control.buffer = source.buffer;
                    control.connect(meter);
                    control.start();
                    window.loopbackCalibration.control = control;
                }""")
                self.page.wait_for_timeout(1500)
                stop = self.command(f"raw_web_audio_stop_{attempt}", "window.loopbackCalibration.control.stop()")
                self.page.wait_for_timeout(600)
                self.quiet(stop["name"], stop["qpc_after"])
                self.page.evaluate("window.loopbackCalibration.control.disconnect()")
        if worklet_stop_control:
            self.page.evaluate("window.loopbackCalibration.context.audioWorklet.addModule('native_audio_worklet.js')")
            for attempt in range(3):
                self.page.evaluate("""() => {
                    const {context, source, meter} = window.loopbackCalibration;
                    const node = new AudioWorkletNode(context, 'vlogcraft-pcm', {
                        numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [2]
                    });
                    const frames = 96000, pcm = new Int16Array(frames * 2);
                    for (let channel = 0; channel < 2; channel++) {
                        const samples = source.buffer.getChannelData(Math.min(channel, source.buffer.numberOfChannels - 1));
                        for (let i = 0; i < frames; i++) pcm[i * 2 + channel] = Math.round(samples[i] * 32768);
                    }
                    node.connect(meter);
                    node.port.postMessage({type:'reset', generation:1});
                    node.port.postMessage({type:'push', generation:1, data:pcm.buffer}, [pcm.buffer]);
                    node.port.postMessage({type:'play', generation:1, playing:true});
                    window.loopbackCalibration.worklet = node;
                }""")
                self.page.wait_for_timeout(1450)
                peak = self.page.evaluate("""() => {
                    const {meter} = window.loopbackCalibration;
                    const frames = new Float32Array(meter.fftSize);meter.getFloatTimeDomainData(frames);
                    return frames.reduce((p, x) => Math.max(p, Math.abs(x)), 0);
                }""")
                if peak < 0.005:
                    raise RuntimeError(f"Direct worklet control {attempt} had no measurable signal before Stop")
                stop = self.command(f"raw_worklet_stop_{attempt}", """
                    const {context, worklet} = window.loopbackCalibration;
                    worklet.parameters.get('monitor').setValueAtTime(0, context.currentTime);
                    worklet.port.postMessage({type:'play', generation:1, playing:false});
                """)
                self.page.wait_for_timeout(600)
                self.quiet(stop["name"], stop["qpc_after"])
                self.page.evaluate("""() => {
                    const {worklet} = window.loopbackCalibration;
                    worklet.port.postMessage({type:'dispose'});
                    worklet.port.close();worklet.disconnect();
                }""")
        self.page.evaluate("""async () => {
            await window.loopbackCalibration.context.close();
            document.querySelector('#loopbackCalibration').remove();
            delete window.loopbackCalibration;
        }""")

    def exercise(self, route, *, early_joins_only=False, preconnect_probe=False, intent_only=False):
        page = self.page
        if route != 'native' and page.evaluate("""() =>
            [...document.scripts].some(script=>script.getAttribute('src')==='programme_audio.js') &&
            typeof ProgrammeAudioTransport!=='function'"""):
            raise RuntimeError('Packaged programme audio script was not served')
        if preconnect_probe:
            # One disposable WebView only. The packaged script and all timing checks stay intact.
            page.evaluate("""() => {
                const previous = fetchProgram;
                fetchProgram = async (...args) => {
                    const item = await previous(...args);
                    if ((args.length === 2 || args.length === 3 && args[2]?.controller) && item.mastered) connectProgram(item);
                    return item;
                };
            }""")
        engine = "native" if route == "native" else "rendered"
        page.wait_for_selector('#playbackEngine option[value=native]', state="attached", timeout=10_000)
        if route == "native" and page.locator('#playbackEngine option[value=native]').is_disabled():
            return {"admitted": False, "reason": page.evaluate("request('native/capabilities')")}
        page.select_option("#previewSource", "original")
        picture = page.evaluate("""() => ({
            asset: state.assets.find(a => a.kind === 'video' && !a.hdr)?.id,
            hdr: state.assets.some(a => a.kind === 'video' && a.hdr),
            outputColor: state.output.color || null,
        })""")
        if route == "proxy":
            if not picture["asset"] or picture["hdr"] or picture["outputColor"]:
                raise ValueError("The proxy route requires an eligible SDR picture")
            page.evaluate("assetId=>request('proxy','POST',{assetId})", picture["asset"])
            page.wait_for_function("id => readyProxies.has(id)", arg=picture["asset"], timeout=TIMEOUT)
            page.select_option("#previewSource", "auto")
        page.select_option("#playbackEngine", engine)
        source = page.evaluate("({proxies:useProxies, selected:$('previewSource').value})")
        if engine == "native":
            self.seek("prepare_native", 0)
            page.wait_for_function("nativeState.prepared && !nativeState.seeking || !nativeSelected()", timeout=TIMEOUT)
            if page.input_value("#playbackEngine") != engine:
                return {"admitted": False, "reason": page.evaluate(TRACE)}
        elif source["proxies"] != (route == "proxy"):
            raise RuntimeError(f"Unexpected picture preference for {route}: {source}")
        total, rate = page.evaluate("[frameIndex(duration()), sequenceRate()]")
        if total < 3650 or abs(rate - 30000 / 1001) > 1e-8:
            raise ValueError(f"Unexpected practical fixture extent: {total} frames at {rate}")
        self.events["route"] = dict(name=route, source=source, picture=picture, frames=total, fps=rate)
        self.persist()
        if intent_only:
            self.seek("prepare_cold_toggle", 3240)
            self.command("arm_cold_play", "$('playBtn').click()")
            page.wait_for_timeout(45)
            cancelled = self.command("cancel_cold_play", "$('playBtn').click()")
            page.wait_for_timeout(6000)
            self.quiet("cold_play_cancelled", cancelled['qpc_after'])
            cold_stayed_paused = page.evaluate("!isPlaying")
            self.command("stop_after_cold_probe", "stopPlayback()")
            self.seek("prepare_rapid_toggle", 360)
            self.command("play_for_rapid_toggle", "$('playBtn').click()")
            self.reached(385, engine)
            paused = self.command("rapid_pause", "$('playBtn').click()")
            page.wait_for_timeout(45)
            resumed = self.command("rapid_resume", "$('playBtn').click()")
            self.reached(435, engine)
            stop = self.command("stop_after_rapid_resume", "stopPlayback()")
            self.finish("rapid_resume", resumed, stop['qpc_before'], resumed['previous']['seconds'])
            page.wait_for_timeout(700)
            self.quiet("rapid_resume_stopped", stop['qpc_after'])
            return {"admitted": True, "cold_stayed_paused": cold_stayed_paused,
                    "pause_resume_qpc_ms": (resumed['qpc_before']-paused['qpc_after'])/10_000}

        initial = self.command("play", "$('playBtn').click()")
        early_complete = self.reached(775, engine)
        pause = self.command("pause", "if(isPlaying) $('playBtn').click()")
        self.finish("steady_early", initial, pause["qpc_before"], 0)
        if early_joins_only:
            return {"admitted": True, "early_complete": early_complete, "preconnect_probe": preconnect_probe}
        page.wait_for_timeout(800)
        self.quiet("paused", pause["qpc_after"])

        resume_end = 835
        if not early_complete:
            self.seek("recover_pause_study", 575)
            self.command("play_after_recovery", "$('playBtn').click()")
            self.reached(625, engine)
            pause = self.command("pause_after_recovery", "if(isPlaying) $('playBtn').click()")
            page.wait_for_timeout(800)
            self.quiet("paused_after_recovery", pause["qpc_after"])
            resume_end = 685
        resume = self.command("resume", "$('playBtn').click()")
        self.reached(resume_end, engine)
        back = self.seek("backward_seek", 190)
        self.finish("resume", resume, back["qpc_before"], resume["previous"]["seconds"])
        self.reached(285, engine)
        late = self.seek("late_forward_seek", 2990)
        self.finish("backward_seek", back, late["qpc_before"], 190 / rate)
        reached_end = self.reached(total - 8, engine)
        finished = reached_end and self.wait("!isPlaying", None, "automatic end stop")
        observed_end = qpc_100ns() if finished else None
        if not finished:
            self.command("stop_stalled_end", "stopPlayback()")
        page.wait_for_timeout(450)
        self.finish("late_through_end", late, qpc_100ns(), 2990 / rate, expected_end=total / rate,
                    editor_end_observed=observed_end)

        if not finished:
            self.seek("recover_end_test", total - 50)
            tail = self.command("play_near_end", "$('playBtn').click()")
            self.reached(total - 8, engine)
            recovered = self.wait("!isPlaying", None, "recovered automatic end stop")
            observed_end = qpc_100ns() if recovered else None
            page.wait_for_timeout(450)
            self.finish("recovered_end", tail, qpc_100ns(), (total - 50) / rate, expected_end=total / rate,
                        editor_end_observed=observed_end)

        replay = self.command("play_after_end", "$('playBtn').click()")
        self.reached(75, engine)
        silence = self.seek("seek_to_authored_silence", 1730)
        self.finish("end_to_start_replay", replay, silence["qpc_before"], 0)
        self.reached(1825, engine)
        pending = self.seek("discarded_seek", 2710)
        self.finish("authored_silence", silence, pending["qpc_before"], 1730 / rate)
        page.wait_for_timeout(45)
        final = self.seek("rapid_reseek", 245)
        self.reached(329, engine)
        stopping = self.seek("seek_then_stop", 2300)
        self.finish("rapid_reseek", final, stopping["qpc_before"], 245 / rate)
        page.wait_for_timeout(45)
        stop = self.command("stop_during_preparation", "stopPlayback()")
        self.wait("!isPlaying && !renderedLoading && !nativeState.seeking && !nativeState.seekAudio",
                  None, "pending work settles after stop")
        page.wait_for_timeout(1500)
        self.quiet("stopped", stop["qpc_after"])
        return {"admitted": True, "pending_at_rapid_reseek": final["previous"]["pending"],
                "pending_at_stop": stop["previous"]["pending"]}

    def close(self):
        try:
            self.events["renderer_trace"] = self.page.evaluate("""() => {
                clearInterval(window.loopbackTraceTimer);
                return window.loopbackTrace;
            }""")
        finally:
            self.persist()


def run_route(args, route):
    folder = args.results / route
    folder.mkdir()
    project_source = args.native_project if route == "native" else args.project
    reference = args.native_reference if route == "native" else args.reference
    project = folder / "p.vlogcraft"
    shutil.copyfile(project_source, project)
    route_result = {}
    with session(args.executable, folder / "app", project_path=project, offline=True) as (page, host, _, errors):
        transport = Transport(page, folder)
        transport.prepare_calibration(stereo=args.stereo_calibration)
        target = transport.audio_service(host.pid) if args.capture_scope == "webview" else host.pid
        transport.events.update(requested_capture_scope=args.capture_scope, capture_target_pid=target)
        with recorder(target, folder, args.driver_buffer_ms):
            try:
                page.wait_for_timeout(250)
                transport.calibrate(host.pid, stop_control=getattr(args, "stop_control", False),
                                    worklet_stop_control=getattr(args, "worklet_stop_control", False))
                if not args.calibration_only:
                    route_result.update(transport.exercise(route, early_joins_only=args.early_joins_only,
                                                          preconnect_probe=args.preconnect_probe,
                                                          intent_only=getattr(args, "intent_only", False)))
            except Exception as error:
                route_result["exercise_error"] = str(error)
            finally:
                transport.events["final_process_tree"] = process_tree(host.pid)
                try:
                    transport.events["default_render_endpoint_after_transport"] = default_render_endpoint(
                        {row["pid"] for row in transport.events["final_process_tree"]})
                except OSError as error:
                    transport.events["default_render_endpoint_after_transport"] = {"metadata_error": str(error)}
                transport.events["page_errors"] = errors
                transport.close()
                page.wait_for_timeout(250)
        route_result.update(page_errors=errors, wait_failures=transport.events["wait_failures"])
    result = inspect_route(folder, reference, comparison="difference", full_rate=True)
    result["acquisition"] = route_result
    result["observed_route_boundaries"] = monitored_boundaries(transport.events, result["intervals"])
    result["source_selection"] = transport.events.get("route", {}).get("source")
    if route == "proxy":
        result["proxy_artifacts"] = len(list((project.parent / (project.name + ".data") / "proxies").glob("*.mp4")))
        result["passed"] &= result["proxy_artifacts"] > 0
    result["target_present_at_end"] = any(row["pid"] == target for row in transport.events["final_process_tree"])
    result["render_session_verified"] = args.capture_scope == "editor" or any(
        row["pid"] == target and row["active"]
        for row in transport.events.get("default_render_endpoint_during_calibration", {}).get("owned_sessions", []))
    result["capture_valid"] &= result["target_present_at_end"] and result["render_session_verified"]
    if args.calibration_only:
        expected = {f"raw_web_audio_stop_{i}" for i in range(3)} if args.stop_control else set()
        if getattr(args, "worklet_stop_control", False):
            expected.update(f"raw_worklet_stop_{i}" for i in range(3))
        result["passed"] = (result["capture_valid"] and set(result["quiet"]) == expected
                            and all(row["passed"] for row in result["quiet"].values())
                            and not route_result.get("exercise_error") and not route_result.get("page_errors"))
    elif args.early_joins_only:
        result["scope"] = "early joins only"
        result["passed"] &= (result["capture_valid"] and route_result.get("early_complete") is True
                             and not route_result.get("page_errors") and not transport.events["wait_failures"])
    elif getattr(args, "intent_only", False):
        result["scope"] = "cold start cancellation and rapid pause/resume"
        result["passed"] &= (result["capture_valid"] and route_result.get("admitted") is True
                             and route_result.get("cold_stayed_paused") is True
                             and not route_result.get("exercise_error") and not route_result.get("page_errors")
                             and not transport.events["wait_failures"])
    else:
        result["passed"] &= (result["capture_valid"] and route_result.get("admitted") is True
                             and route_result.get("pending_at_rapid_reseek") is True
                             and route_result.get("pending_at_stop") is True
                             and not route_result.get("page_errors")
                             and not transport.events["wait_failures"])
    save_json(folder / "comparison.json", result)
    return result


def main(args):
    if sys.getwindowsversion().build < 20348:
        raise RuntimeError("WASAPI process tree activation requires Windows build 20348 or newer")
    args.results = args.results.resolve()
    args.results.mkdir(parents=True, exist_ok=False)
    with args.executable.open("rb") as installed:
        executable_hash = file_digest(installed, "sha256").hexdigest()
    results = {"tolerances": TOLERANCES.copy(), "windows_build": sys.getwindowsversion().build,
               "comparison_signal": "stereo difference at 48000 Hz",
               "installed_executable_sha256": executable_hash, "routes": {}}
    save_json(args.results / "summary.json", results)
    for route in args.routes:
        print(f"Starting installed {route} capture", flush=True)
        try:
            results["routes"][route] = run_route(args, route)
        except Exception as error:
            results["routes"][route] = {"passed": False, "error": str(error)}
        save_json(args.results / "summary.json", results)
        observation = results["routes"][route]
        print(f"{route}: {'PASS' if observation['passed'] else 'NOT QUALIFIED'}", flush=True)
    return 0 if all(row["passed"] for row in results["routes"].values()) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", dest="executable", type=Path, required=True)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--native-project", type=Path)
    parser.add_argument("--native-reference", type=Path)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--routes", nargs="+", choices=ROUTES, default=ROUTES)
    parser.add_argument("--capture-scope", choices=("editor", "webview"), default="webview")
    parser.add_argument("--calibration-only", action="store_true")
    parser.add_argument("--stop-control", action="store_true",
                        help="Measure the digital tail after three direct AudioBufferSourceNode.stop() commands")
    parser.add_argument("--worklet-stop-control", action="store_true",
                        help="Measure the digital tail after three direct native PCM worklet gate commands")
    parser.add_argument("--intent-only", action="store_true", help="Test cold Play cancellation and rapid Pause/Play")
    parser.add_argument("--stereo-calibration", action="store_true",
                        help="Play independent deterministic signals in both channels")
    parser.add_argument("--driver-buffer-ms", type=int, choices=(0, 1000, 2000), default=0,
                        help="Request a larger shared buffer and poll packets when nonzero")
    parser.add_argument("--early-joins-only", action="store_true", help="Inspect the first three proxy joins")
    parser.add_argument("--preconnect-probe", action="store_true",
                        help="Experimentally connect a prefetched element to the mixer while it is paused")
    arguments = parser.parse_args()
    if arguments.early_joins_only and (arguments.routes != ["proxy"] or arguments.calibration_only):
        parser.error("--early-joins-only requires --routes proxy and timeline playback")
    if arguments.preconnect_probe and not arguments.early_joins_only:
        parser.error("--preconnect-probe requires --early-joins-only")
    if arguments.intent_only and (arguments.calibration_only or arguments.early_joins_only):
        parser.error("--intent-only requires its own timeline playback run")
    arguments.native_project = arguments.native_project or arguments.project
    arguments.native_reference = arguments.native_reference or arguments.reference
    raise SystemExit(main(arguments))
