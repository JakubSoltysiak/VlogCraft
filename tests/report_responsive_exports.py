"""Make a privacy-safe matched report from installed ordinary export receipts."""
import argparse
import json
from pathlib import Path

CASES=('1-combined','2-sharp','3-cross','4-long')
PUBLIC=('exe_sha256','ac_start','ac_end','power_scheme','start_cpu_pct','start_available_mib','window_s',
        'worker_quiet_s','startup_gate_passed','later_worker_quiet_from_launch_s','client_seconds','peak_private_mib',
        'app_elapsed_s','pictures','pcm_endpoint','decoded_matches_control','survivors','workers')


def report(parent,candidate):
    out={}
    for case in CASES:
        left,right=[json.loads((root/case/'timing.json').read_bytes()) for root in (parent,candidate)]
        assert left['fixture_sha256']==right['fixture_sha256'] and left['power_scheme']==right['power_scheme']
        assert all(v['ac_start']==v['ac_end']=='AC' and v['decoded_matches_control'] and v['survivors']==0 for v in (left,right))
        assert all(left[k]==right[k] for k in ('video','audio','pictures','pcm_endpoint'))
        out[case]={'decoded_pictures_and_pcm_equal': True, 'parent':{k:left[k] for k in PUBLIC if k in left},
                   'candidate':{k:right[k] for k in PUBLIC if k in right},
                   'client_delta_s':right['client_seconds']-left['client_seconds']}
    return {'ordering':'Candidate in listed order, parent in reverse order. One pair per fixture.',
            'observation':'Descriptive timings do not establish population throughput or a full-master speedup.',
            'cases':out}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('parent','candidate','out'):p.add_argument(key,type=Path)
    a=p.parse_args();a.out.write_text(json.dumps(report(a.parent,a.candidate),indent=2)+'\n',encoding='utf8')
