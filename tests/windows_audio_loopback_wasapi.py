"""Event-driven WASAPI process-tree capture for an owned editor session.

Activation follows Microsoft's ApplicationLoopback sample. See
https://learn.microsoft.com/en-us/samples/microsoft/windows-classic-samples/applicationloopbackaudio-sample/
and https://learn.microsoft.com/windows/win32/api/audioclient/nf-audioclient-iaudiocaptureclient-getbuffer .
"""

import ctypes as ct
from ctypes import wintypes as wt
from contextlib import contextmanager, ExitStack
import csv
import json
import os
from pathlib import Path
import sys
import threading
from uuid import UUID
import wave


RATE = 48000
CHANNELS = 2
BLOCK_ALIGN = CHANNELS * 2
MAX_RECORDING_FRAMES = RATE * 360
WAIT_TIMEOUT = 0x102
HRESULT = ct.c_long
U64 = ct.c_uint64
VOIDP = ct.c_void_p
ole = ct.OleDLL("ole32")
kernel = ct.WinDLL("kernel32", use_last_error=True)
mmdev = ct.WinDLL("Mmdevapi")
avrt = ct.WinDLL("avrt", use_last_error=True)


def api(library, name, result, *parameters):
    func = getattr(library, name)
    func.restype = result
    func.argtypes = parameters
    return func


initialize = api(ole, "CoInitializeEx", HRESULT, VOIDP, wt.DWORD)
uninitialize = api(ole, "CoUninitialize", None)
free = api(ole, "CoTaskMemFree", None, VOIDP)
clear_variant = api(ole, "PropVariantClear", HRESULT, VOIDP)
create_object = api(ole, "CoCreateInstance", HRESULT, VOIDP, VOIDP, wt.DWORD, VOIDP, VOIDP)
activate_async = api(mmdev, "ActivateAudioInterfaceAsync", HRESULT, wt.LPCWSTR, VOIDP, VOIDP, VOIDP, VOIDP)
create_event = api(kernel, "CreateEventW", wt.HANDLE, VOIDP, wt.BOOL, wt.BOOL, wt.LPCWSTR)
set_event = api(kernel, "SetEvent", wt.BOOL, wt.HANDLE)
close_handle = api(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)
wait_events = api(kernel, "WaitForMultipleObjects", wt.DWORD,
                  wt.DWORD, ct.POINTER(wt.HANDLE), wt.BOOL, wt.DWORD)
query_frequency = api(kernel, "QueryPerformanceFrequency", wt.BOOL, ct.POINTER(ct.c_int64))
query_counter = api(kernel, "QueryPerformanceCounter", wt.BOOL, ct.POINTER(ct.c_int64))
mmcss_register = api(avrt, "AvSetMmThreadCharacteristicsW", wt.HANDLE, wt.LPCWSTR, ct.POINTER(wt.DWORD))
mmcss_priority = api(avrt, "AvSetMmThreadPriority", wt.BOOL, wt.HANDLE, ct.c_int)
mmcss_revert = api(avrt, "AvRevertMmThreadCharacteristics", wt.BOOL, wt.HANDLE)

_frequency = ct.c_int64()
if not query_frequency(ct.byref(_frequency)):
    raise ct.WinError(ct.get_last_error())


def qpc_100ns():
    ticks = ct.c_int64()
    if not query_counter(ct.byref(ticks)):
        raise ct.WinError(ct.get_last_error())
    return ticks.value * 10_000_000 // _frequency.value


class Guid(ct.Structure):
    _fields_ = [("bytes", ct.c_ubyte * 16)]

    @classmethod
    def parse(cls, value):
        return cls.from_buffer_copy(UUID(value).bytes_le)


class Blob(ct.Structure):
    _fields_ = [("size", wt.ULONG), ("data", VOIDP)]


class VariantValue(ct.Union):
    _fields_ = [("blob", Blob), ("wide_string", wt.LPWSTR), ("ui4", wt.ULONG)]


class PropVariant(ct.Structure):
    _fields_ = [("type", wt.WORD), ("reserved", wt.WORD * 3), ("value", VariantValue)]


class PropertyKey(ct.Structure):
    _fields_ = [("guid", Guid), ("property_id", wt.DWORD)]


class ProcessActivation(ct.Structure):
    _fields_ = [("activation_type", ct.c_int), ("pid", wt.DWORD), ("mode", ct.c_int)]


class WaveFormat(ct.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", wt.WORD), ("channels", wt.WORD), ("rate", wt.DWORD),
        ("bytes_per_second", wt.DWORD), ("block_align", wt.WORD),
        ("bits", wt.WORD), ("extra_bytes", wt.WORD),
    ]


class WaveFormatExtensible(ct.Structure):
    _pack_ = 1
    _fields_ = [
        ("format", WaveFormat), ("valid_bits", wt.WORD),
        ("channel_mask", wt.DWORD), ("subtype", Guid),
    ]


AUDIO_CLIENT = Guid.parse("1cb9ad4c-dbfa-4c32-b178-c2f568a703b2")
CAPTURE_CLIENT = Guid.parse("c8adbd64-e71e-48a0-a4de-185c395cd317")
DEVICE_ENUMERATOR_CLASS = Guid.parse("bcde0395-e52f-467c-8e3d-c4579291692e")
DEVICE_ENUMERATOR_INTERFACE = Guid.parse("a95664d2-9614-4f35-a746-de8db63617e6")
ENDPOINT_VOLUME = Guid.parse("5cdf2c82-841e-4546-9722-0cf74078229a")
SESSION_MANAGER = Guid.parse("77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f")
SESSION_CONTROL = Guid.parse("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d")
SIMPLE_VOLUME = Guid.parse("87ce5498-68d6-44e5-9215-6da47ef883d8")


def checked(result, operation):
    if result < 0:
        raise OSError(f"{operation}: HRESULT 0x{result & 0xFFFFFFFF:08X}")
    return result


class ComPointer:
    def __init__(self):
        self.pointer = VOIDP()
        self.out = ct.byref(self.pointer)

    def call(self, index, return_type, argtypes, *args):
        table = ct.cast(self.pointer, ct.POINTER(ct.POINTER(VOIDP))).contents
        method = ct.WINFUNCTYPE(return_type, VOIDP, *argtypes)(table[index])
        return method(self.pointer, *args)

    def invoke(self, index, name, argtypes, *args):
        return checked(self.call(index, HRESULT, argtypes, *args), name)

    def query(self, iid, into):
        self.invoke(0, "QueryInterface", (VOIDP, VOIDP), ct.byref(iid), into.out)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.pointer:
            self.call(2, wt.ULONG, ())
            self.pointer = VOIDP()


class ActivationHandler:
    """Keep the MTA callback and its vtable alive through asynchronous activation."""

    def __init__(self, client):
        self.done = threading.Event()
        self.result = None
        self.refs = 1
        supported = {
            UUID("00000000-0000-0000-c000-000000000046").bytes_le,  # IUnknown
            UUID("94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90").bytes_le,  # IAgileObject
            UUID("41d949ab-9862-444a-80f6-c261334da5eb").bytes_le,  # CompletionHandler
        }

        @ct.WINFUNCTYPE(wt.ULONG, VOIDP)
        def add_ref(_):
            self.refs += 1
            return self.refs

        @ct.WINFUNCTYPE(wt.ULONG, VOIDP)
        def release(_):
            self.refs -= 1
            return self.refs

        @ct.WINFUNCTYPE(HRESULT, VOIDP, VOIDP, ct.POINTER(VOIDP))
        def query_interface(this, iid, output):
            output[0] = None
            if ct.string_at(iid, 16) not in supported:
                return -2147467262  # E_NOINTERFACE
            output[0] = this
            add_ref(this)
            return 0

        @ct.WINFUNCTYPE(HRESULT, VOIDP, VOIDP)
        def completed(_, operation):
            try:
                activation = ComPointer()
                activation.pointer = VOIDP(operation)  # borrowed callback parameter
                result = HRESULT()
                with ComPointer() as interface:
                    activation.invoke(3, "GetActivateResult", (VOIDP, VOIDP),
                                      ct.byref(result), interface.out)
                    checked(result.value, "Activate process-loopback AudioClient")
                    interface.query(AUDIO_CLIENT, client)
            except Exception as error:
                self.result = error
            finally:
                self.done.set()
            return 0

        self.callbacks = (query_interface, add_ref, release, completed)
        self.table = (VOIDP * len(self.callbacks))(*(ct.cast(callback, VOIDP) for callback in self.callbacks))
        self.interface = ct.pointer(ct.cast(self.table, ct.POINTER(VOIDP)))

    def activate(self, pid):
        # AUDIOCLIENT_ACTIVATION_TYPE_PROCESS_LOOPBACK, PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE.
        config = ProcessActivation(1, pid, 0)
        parameters = PropVariant(type=65)  # VT_BLOB
        parameters.value.blob = Blob(ct.sizeof(config), ct.addressof(config))
        with ComPointer() as operation:
            checked(activate_async("VAD\\Process_Loopback", ct.byref(AUDIO_CLIENT),
                                   ct.byref(parameters), self.interface, operation.out),
                    "ActivateAudioInterfaceAsync")
            # The owning test process enforces the startup timeout and kills this worker on failure.
            self.done.wait()
            if self.result is not None:
                raise self.result


@contextmanager
def apartment():
    checked(initialize(None, 0), "CoInitializeEx(COINIT_MULTITHREADED)")
    try:
        yield
    finally:
        uninitialize()


@contextmanager
def event():
    handle = create_event(None, False, False, None)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    try:
        yield handle
    finally:
        close_handle(handle)


@contextmanager
def capture_thread_priority():
    # Microsoft's sample uses the MMCSS Capture category for its event work queue.
    task = wt.DWORD()
    handle = mmcss_register("Capture", ct.byref(task))
    error = None if handle else ct.get_last_error()
    high_priority = bool(handle and mmcss_priority(handle, 1))
    try:
        yield {"mmcss_task": "Capture", "mmcss_registered": bool(handle),
               "mmcss_registration_error": error, "mmcss_high_priority": high_priority}
    finally:
        if handle:
            mmcss_revert(handle)


def capture(pid, directory, buffer_ms):
    pcm = WaveFormat(1, CHANNELS, RATE, RATE * BLOCK_ALIGN, BLOCK_ALIGN, 16, 0)
    flags = 0x00020000 | 0x80000000  # LOOPBACK | AUTOCONVERTPCM
    if not buffer_ms:
        flags |= 0x00040000  # EVENTCALLBACK
    # Allocate the study's bounded PCM buffer before activating the audio
    # client. Disk and CSV formatting stay off the capture thread's hot path.
    retained = bytearray(MAX_RECORDING_FRAMES * BLOCK_ALIGN)
    address = ct.addressof(ct.c_char.from_buffer(retained))
    packets = []
    with apartment(), ComPointer() as client, ComPointer() as reader, event() as ready, event() as stop:
        handler = ActivationHandler(client)
        handler.activate(pid)
        client.invoke(3, "IAudioClient.Initialize", (ct.c_int, wt.DWORD, ct.c_int64, ct.c_int64, VOIDP, VOIDP),
                      0, flags, buffer_ms * 10_000, 0, ct.byref(pcm), None)
        frames = wt.UINT()
        client.invoke(4, "IAudioClient.GetBufferSize", (VOIDP,), ct.byref(frames))
        client.invoke(14, "IAudioClient.GetService", (VOIDP, VOIDP), ct.byref(CAPTURE_CLIENT), reader.out)
        if not buffer_ms:
            client.invoke(13, "IAudioClient.SetEventHandle", (wt.HANDLE,), ready)

        def request_stop():
            os.read(sys.stdin.fileno(), 1)
            set_event(stop)

        threading.Thread(target=request_stop, daemon=True).start()
        with capture_thread_priority() as scheduling:
            client.invoke(10, "IAudioClient.Start", ())
            metadata = {
                "api": "WASAPI ActivateAudioInterfaceAsync",
                "scope": "PROCESS_LOOPBACK_MODE_INCLUDE_TARGET_PROCESS_TREE",
                "target_pid": pid, "started_qpc_100ns": qpc_100ns(),
                "recorder_pid": os.getpid(),
                "buffer_frames": frames.value, "mix_format": "48000 Hz stereo s16le PCM (requested)",
                "buffer_frame_capacity": MAX_RECORDING_FRAMES,
                "requested_driver_buffer_ms": buffer_ms,
                "packet_schedule": "poll" if buffer_ms else "event",
                **scheduling,
            }
            print(json.dumps(metadata), flush=True)
            handles = (wt.HANDLE * 1)(stop) if buffer_ms else (wt.HANDLE * 2)(stop, ready)
            packet_size, count, flags = wt.UINT(), wt.UINT(), wt.DWORD()
            position, timestamp, data = U64(), U64(), VOIDP()
            offset = 0
            try:
                while True:
                    wake = wait_events(len(handles), handles, False, 5 if buffer_ms else 0xFFFFFFFF)
                    if wake not in (0, 1, WAIT_TIMEOUT):
                        raise ct.WinError(ct.get_last_error())
                    while True:
                        reader.invoke(5, "IAudioCaptureClient.GetNextPacketSize", (VOIDP,), ct.byref(packet_size))
                        if not packet_size.value:
                            break
                        reader.invoke(3, "IAudioCaptureClient.GetBuffer", (VOIDP,) * 5, ct.byref(data),
                                      ct.byref(count), ct.byref(flags), ct.byref(position), ct.byref(timestamp))
                        received = qpc_100ns()
                        try:
                            if offset + count.value > MAX_RECORDING_FRAMES:
                                raise RuntimeError("The recorder reached its bounded PCM capacity")
                            if not flags.value & 2:
                                ct.memmove(address + offset * BLOCK_ALIGN, data, count.value * BLOCK_ALIGN)
                        finally:
                            reader.invoke(4, "IAudioCaptureClient.ReleaseBuffer", (wt.UINT,), count)
                        packets.append((offset, count.value, flags.value, position.value, timestamp.value, received))
                        offset += count.value
                    if wake == 0:
                        break
            finally:
                client.invoke(11, "IAudioClient.Stop", ())
                with (directory / "packets.csv").open("w", newline="", encoding="utf-8") as sheet, \
                        wave.open(str(directory / "capture.wav"), "wb") as target:
                    target.setparams((CHANNELS, 2, RATE, 0, "NONE", "not compressed"))
                    target.writeframes(memoryview(retained)[:offset * BLOCK_ALIGN])
                    log = csv.writer(sheet)
                    log.writerow(("offset", "frames", "flags", "device_position", "qpc_100ns", "received_qpc_100ns"))
                    log.writerows(packets)


def device_interface(device, iid, into):
    device.invoke(3, "IMMDevice.Activate", (VOIDP, wt.DWORD, VOIDP, VOIDP),
                  ct.byref(iid), 23, None, into.out)


def property_value(store, property_key):
    value = PropVariant()
    try:
        store.invoke(5, "IPropertyStore.GetValue", (VOIDP, VOIDP), ct.byref(property_key), ct.byref(value))
        if value.type == 31:  # VT_LPWSTR
            return value.value.wide_string
        if value.type == 19:  # VT_UI4
            return value.value.ui4
        return None
    finally:
        clear_variant(ct.byref(value))


def owned_sessions(manager, owned_pids):
    sessions = []
    with ComPointer() as enumerator:
        count = ct.c_int()
        manager.invoke(5, "IAudioSessionManager2.GetSessionEnumerator", (VOIDP,), enumerator.out)
        enumerator.invoke(3, "IAudioSessionEnumerator.GetCount", (VOIDP,), ct.byref(count))
        for index in range(count.value):
            with ComPointer() as base, ComPointer() as control, ComPointer() as volume:
                enumerator.invoke(4, "IAudioSessionEnumerator.GetSession", (ct.c_int, VOIDP), index, base.out)
                base.query(SESSION_CONTROL, control)
                pid = wt.DWORD()
                result = control.invoke(14, "IAudioSessionControl2.GetProcessId", (VOIDP,), ct.byref(pid))
                if pid.value not in owned_pids:
                    continue
                state, gain, mute = ct.c_int(), ct.c_float(), wt.BOOL()
                control.invoke(3, "IAudioSessionControl.GetState", (VOIDP,), ct.byref(state))
                base.query(SIMPLE_VOLUME, volume)
                volume.invoke(4, "ISimpleAudioVolume.GetMasterVolume", (VOIDP,), ct.byref(gain))
                volume.invoke(6, "ISimpleAudioVolume.GetMute", (VOIDP,), ct.byref(mute))
                sessions.append(dict(pid=pid.value, process_id_status=result,
                                     active=state.value == 1, gain=gain.value, muted=bool(mute.value)))
    return sessions


def default_render_endpoint(owned_pids):
    """Read metadata for the default multimedia endpoint; no endpoint capture is opened."""
    with apartment(), ExitStack() as stack:
        enumerator, device, props, volume, client, manager = [
            stack.enter_context(ComPointer()) for _ in range(6)
        ]
        checked(create_object(ct.byref(DEVICE_ENUMERATOR_CLASS), None, 1,
                              ct.byref(DEVICE_ENUMERATOR_INTERFACE), enumerator.out), "MMDeviceEnumerator")
        enumerator.invoke(4, "IMMDeviceEnumerator.GetDefaultAudioEndpoint", (ct.c_int, ct.c_int, VOIDP),
                          0, 1, device.out)  # eRender, eMultimedia
        endpoint = VOIDP()
        device.invoke(5, "IMMDevice.GetId", (VOIDP,), ct.byref(endpoint))
        try:
            result = {"id": ct.wstring_at(endpoint)}
        finally:
            free(endpoint)
        device.invoke(4, "IMMDevice.OpenPropertyStore", (wt.DWORD, VOIDP), 0, props.out)
        result["name"] = property_value(props, PropertyKey(Guid.parse("a45c254e-df1c-4efd-8020-67d146a850e0"), 14))
        result["disable_sysfx"] = property_value(
            props, PropertyKey(Guid.parse("1da5d803-d492-4edd-8c23-e0c0ffee7f0e"), 5))
        device_interface(device, ENDPOINT_VOLUME, volume)
        gain, gain_db, mute = ct.c_float(), ct.c_float(), wt.BOOL()
        volume.invoke(8, "IAudioEndpointVolume.GetMasterVolumeLevel", (VOIDP,), ct.byref(gain_db))
        volume.invoke(9, "IAudioEndpointVolume.GetMasterVolumeLevelScalar", (VOIDP,), ct.byref(gain))
        volume.invoke(15, "IAudioEndpointVolume.GetMute", (VOIDP,), ct.byref(mute))
        result.update(gain=gain.value, gain_db=gain_db.value, muted=bool(mute.value))
        device_interface(device, AUDIO_CLIENT, client)
        address = VOIDP()
        client.invoke(8, "IAudioClient.GetMixFormat", (VOIDP,), ct.byref(address))
        try:
            fmt = ct.cast(address, ct.POINTER(WaveFormat)).contents
            mix = dict(tag=fmt.tag, channels=fmt.channels, rate=fmt.rate, bits=fmt.bits)
            if fmt.tag == 65534 and fmt.extra_bytes >= 22:
                extra = ct.cast(address, ct.POINTER(WaveFormatExtensible)).contents
                mix.update(subtype=str(UUID(bytes_le=bytes(extra.subtype.bytes))),
                           channel_mask=extra.channel_mask, valid_bits=extra.valid_bits)
            result["endpoint_mix_format"] = mix
        finally:
            free(address)
        device_interface(device, SESSION_MANAGER, manager)
        result["owned_sessions"] = owned_sessions(manager, owned_pids)
        return result


if __name__ == "__main__":
    capture(int(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
