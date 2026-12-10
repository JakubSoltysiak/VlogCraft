"""Short-lived, bounded stereo PCM read-ahead for interactive mastered previews."""
from collections import OrderedDict
import subprocess
import wave

import mastering_dsp as dsp


class ProgrammePreview:
    """Accessed by the single preview worker; never used by export."""
    def __init__(self):
        self.blocks = OrderedDict()
        self.hits = self.renders = 0

    def write(self, key, programme, first, last, output, directory, runner, cancelled, premix):
        endpoint = dsp.bounds(programme)
        if not 0 <= first < last <= endpoint:
            raise ValueError('Invalid programme preview interval')
        cursor = first
        scratch = directory / 'monitor-programme-window.wav'
        with wave.open(str(output), 'wb') as out:
            out.setparams((2, 2, dsp.SAMPLE_RATE, 0, 'NONE', 'not compressed'))
            while cursor < last:
                if cancelled():
                    raise RuntimeError('Preview cancelled')
                found = next((k for k in reversed(self.blocks)
                              if k[0] == key and k[1] <= cursor < k[2]), None)
                if found is None:
                    # Preserve the processing prefix, limiter lookahead and trim. An
                    # unsupported future contributor must not block an admitted range.
                    stop = min(endpoint, cursor + 8*dsp.SAMPLE_RATE)
                    required = min(last, stop)
                    for until in dict.fromkeys((stop, required)):
                        try:
                            cmd = dsp.command(programme, cursor, until, scratch,
                                graph_path=directory/'monitor-audio.ffgraph', runner=runner,
                                cancelled=cancelled, premix_cache=premix)
                            runner(cmd, str(directory))
                            with wave.open(str(scratch), 'rb') as src:
                                if (src.getnchannels(), src.getsampwidth(), src.getframerate(),
                                        src.getnframes()) != (2, 2, dsp.SAMPLE_RATE, until-cursor):
                                    raise RuntimeError('Unexpected mastered PCM format or endpoint')
                                data = src.readframes(until-cursor)
                            if len(data) != 4*(until-cursor):
                                raise RuntimeError('Incomplete mastered PCM')
                            break
                        except (dsp.AdmissionError, OSError, RuntimeError, subprocess.SubprocessError, wave.Error):
                            if cancelled() or until == required:
                                raise
                        finally:
                            scratch.unlink(missing_ok=True)
                    if cancelled():
                        raise RuntimeError('Preview cancelled')
                    found = (key, cursor, until)
                    self.blocks[found] = data
                    self.renders += 1
                    # Eight blocks x eight seconds x 192,000 bytes/s, separate from picture cache.
                    if len(self.blocks) > 8:
                        self.blocks.popitem(last=False)
                else:
                    self.hits += 1
                    self.blocks.move_to_end(found)
                _, begin, end = found
                take = min(last, end)
                out.writeframesraw(memoryview(self.blocks[found])[4*(cursor-begin):4*(take-begin)])
                cursor = take
