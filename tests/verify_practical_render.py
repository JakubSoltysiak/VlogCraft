"""Collate the balanced physical trials without dropping a failed or incomplete arm."""
from datetime import datetime
import argparse
import json
from pathlib import Path


def compare(root, candidate_arms=('c1','c2')):
    modes=('combined','sharp','cross','long')
    attempts=[]; gates={}; unresolved=[]
    first,second=candidate_arms
    for group in ('p1',first,second,'p2'):
        for index,mode in enumerate(modes if group in ('p1',first) else modes[::-1],1):
            folder=root/group/f'{index}-{mode}'
            row={'arm':group,'mode':mode,'error_receipt':(folder/'attempt-error.log').exists()}
            attempts.append(row)
            if group=='p1' and mode=='long' and row['error_receipt']:
                row['original_attempt']={'startup_gate_passed':False,'error':'150-second readiness deadline; no downstream timings'}
                folder=root/'p1-long-followup/1-long'
                row['supplemental']=True
                row['supplemental_error']=(folder/'attempt-error.log').exists()
            row['acquisition_failed']=row.get('supplemental_error',row['error_receipt'])
            if (folder/'timing.json').exists():
                result=json.loads((folder/'timing.json').read_bytes())
                row.update(window=result['window_seconds'],startup=result['startup_media_seconds'],reference=result['reference_seconds'],
                           fresh=result['fresh']['seconds'],cached=result['cached']['seconds'],export=result['client_seconds'],
                           memory_mib=result['peak_private_mib'],start_available_mib=result['available_start_mib'],
                           background_cpu=result['idle_sample_cpu_percent'],processes=result['processes'])
                row['conditions_ok']=(result['start_power']==result['end_power']=='AC' and not result['fresh']['hit'] and result['cached']['hit'] and result['fresh']['key']==result['cached']['key'])
                jobs=list(folder.glob('*.vlogcraft.data/export-jobs/*/status.json'))
                done=[t for f in jobs if (t:=json.loads(f.read_bytes()))['status']['status']=='done']
                if len(done)==1:
                    t=done[0];row['application_export']=(datetime.fromisoformat(t['updated_utc'])-datetime.fromisoformat(t['started_utc'])).total_seconds()
            elif (folder/'timing.partial.json').exists():
                result=json.loads((folder/'timing.partial.json').read_bytes())
                row['partial_through']=result['completed']
                for field,key in [('window_seconds','window'),('startup_media_seconds','startup'),('reference_seconds','reference'),
                                  ('available_start_mib','start_available_mib'),('idle_sample_cpu_percent','background_cpu')]:
                    if field in result:row[key]=result[field]
                for key in ('fresh','cached'):
                    if key in result:row[key]=result[key]['seconds']
                failure=folder/'attempt-error.log'
                if failure.exists() and 'Composited request exceeded 480 seconds' in failure.read_text(encoding='utf8'):
                    row['fresh_timeout_seconds']=480
            ownership=folder/'session/process-ownership.json'
            if ownership.exists():
                observed=json.loads(ownership.read_bytes())
                row['ownership']={k:observed[k] for k in ('job_members_at_cleanup','remaining_owned_processes',
                    'visible_terminal_windows_before','visible_terminal_windows_after','new_visible_terminal_windows_after') if k in observed}
            if (folder/'witness.json').exists():row['witness']=json.loads((folder/'witness.json').read_bytes())
            row['startup_gate_passed']=(not (folder/'startup-timeout.json').exists() and 'startup' in row and not row.get('original_attempt'))
            if not row['startup_gate_passed']:unresolved.append(f'{group}/{mode}: bounded startup failed')
            if row['acquisition_failed'] or not row.get('conditions_ok') or 'witness' not in row:
                unresolved.append(f'{group}/{mode}: missing evidence or failed')
    for mode in modes:
        rows=[r for r in attempts if r['mode']==mode]
        ok=all('witness' in r and r.get('conditions_ok') and not r['acquisition_failed'] for r in rows)
        same=ok and all(r['witness']==rows[0]['witness'] for r in rows)
        fields=('pictures','audio_endpoint_samples','preview','pcm','video','reference')
        observed=[r for r in rows if 'witness' in r]
        gates[mode]={'all_witnesses_identical':same,'witness_arms':[r['arm'] for r in observed],
                     'all_available_witnesses_identical':bool(observed) and all(r['witness']==observed[0]['witness'] for r in observed),
                     'agreement':{k:ok and all(r['witness'].get(k)==rows[0]['witness'].get(k) and k in r['witness'] for r in rows) for k in fields}}
        if not same:unresolved.append(f'{mode}: output agreement open')
        if all('export' in r for r in rows):
            p1,c1,c2,p2=rows
            for key in ('export','fresh','cached','startup','reference','window','memory_mib'):
                pairs=[c1[key]/p1[key],c2[key]/p2[key]]
                gates[mode][key]={'candidate_over_control':pairs,'improved_both_pairs':same and max(pairs)<1}
    return {'units':'seconds except process-tree private memory in MiB and background CPU percent','attempts':attempts,'gates':gates,'unresolved':unresolved}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--candidate-arms',nargs=2,metavar=('FORWARD','REVERSE'),default=('c1','c2'))
    a=p.parse_args();d=compare(a.root,a.candidate_arms);a.out.write_text(json.dumps(d,indent=2))
    if d['unresolved']:raise SystemExit('; '.join(d['unresolved']))
