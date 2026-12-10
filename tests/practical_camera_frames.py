"""Compare the integrated whole-picture schedule and serial fallback at real seeks."""
import argparse,json,os,subprocess
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch
import hdr_render,timing


def evaluate(doc,work):
    state=timing.decode(json.loads(doc.read_bytes()))
    work.mkdir(parents=True,exist_ok=False);results=[]
    for first,count in [(0,12),(49,7),(341,13)]:
        expected=None
        for parallel in (False,True):
            dest=work/f'{first}-{parallel}';dest.mkdir()
            with patch.dict(os.environ,VLOGCRAFT_SERIAL_INPUT_COLOR='0' if parallel else '1'):
                cmd=hdr_render.command(state,Fraction(first,60),Fraction(first+count,60),dest/'probe.mp4',dest)
            assert ('-filter_complex' in cmd)==parallel,(first,parallel)
            output=subprocess.check_output(cmd[:cmd.index('-map')+2]+['-an','-frames:v',str(count),'-fps_mode','passthrough',
                '-enc_time_base','filter','-c:v','rawvideo','-threads','1','-f','framehash','-hash','sha256','-'],cwd=dest,timeout=120)
            rows=[l for l in output.splitlines() if not l.startswith(b'#')]
            if expected is None:expected=rows
            assert len(rows)==count and rows==expected,(first,count,parallel)
            record={'first':first,'pictures':count,'two_whole_frames':parallel,'matches_serial':True}
            results.append(record);print(record,flush=True)
    (work/'agreement.json').write_text(json.dumps(results,indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('doc',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args();evaluate(a.doc.resolve(),a.out.resolve())
