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
        rows=[]
        for root in (parent,candidate):
            path=root/case/'timing.json'
            rows.append(json.loads(path.read_bytes()) if path.is_file() else {})
        left,right=rows
        reasons=[]
        if not all(rows):reasons.append('missing receipt')
        if not left.get('fixture_sha256') or left.get('fixture_sha256')!=right.get('fixture_sha256'):
            reasons.append('fixture equality unverified')
        if not left.get('power_scheme') or left.get('power_scheme')!=right.get('power_scheme'):
            reasons.append('unmatched power scheme')
        if not all(r.get('ac_start')==r.get('ac_end')=='AC' for r in rows):reasons.append('AC unverified')
        if not all(r.get('survivors')==0 for r in rows):reasons.append('cleanup unverified')
        decoded=all(r.get('decoded_matches_control') is True for r in rows) and all(
            left.get(k) is not None and left.get(k)==right.get(k) for k in ('video','audio','pictures','pcm_endpoint'))
        if not decoded:reasons.append('decoded identity unverified')
        if not all(isinstance(r.get('client_seconds'),(int,float)) for r in rows):reasons.append('incomplete timing')
        out[case]={'parent':{k:left[k] for k in PUBLIC if k in left},'candidate':{k:right[k] for k in PUBLIC if k in right},
                   'decoded_pictures_and_pcm_equal':decoded,'reasons_comparison_unavailable':reasons,
                   'client_delta_s':None if reasons else right['client_seconds']-left['client_seconds']}
    return {'ordering':'Candidate in listed order, parent in reverse order. One pair per fixture.',
            'observation':'Descriptive timings do not establish population throughput or a full-master speedup.',
            'cases':out}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('parent','candidate','out'):p.add_argument(key,type=Path)
    a=p.parse_args();result=report(a.parent,a.candidate)
    a.out.write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    if any(row['reasons_comparison_unavailable'] for row in result['cases'].values()):raise SystemExit(1)
