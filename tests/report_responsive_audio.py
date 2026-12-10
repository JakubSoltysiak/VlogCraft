"""Publish only nonidentifying timing fields from completed installed capture receipts."""
import argparse
import hashlib
import json
from pathlib import Path


def summarize(root):
    read=lambda p: json.loads(p.read_bytes())
    summary=read(root/'summary.json')
    result={'tested_executable_sha256':summary['installed_executable_sha256'],'routes':{}}
    for route in summary['routes']:
        path=root/route/'comparison.json'
        if not path.is_file():
            message=str(summary['routes'][route].get('error',''))
            result['routes'][route]={'completed':False,'strict_passed':False,
                'cause':'nonmonotonic WASAPI packet clock' if 'nonmonotonic wasapi' in message.lower() else 'no completed comparison'}
            continue
        row=read(path)
        fields=('passed','matched_probes','total_probes','restart_latency_ms_lower_bound',
                'restart_latency_ms_upper_bound','longest_dropout_ms_at_hop_resolution',
                'longest_unresolved_ms_at_hop_resolution','largest_measured_omission_ms',
                'largest_measured_repetition_ms','start_position_error_ms','unverified_end_tail_ms')
        result['routes'][route]=r={'completed':True,'strict_passed':row['passed'],
            'comparison_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
            'intervals':{},'quiet':{k:v.get('passed') for k,v in row.get('quiet',{}).items()}}
        for k,v in row.get('intervals',{}).items():
            r['intervals'][k]={key:v.get(key) for key in fields}
            r['intervals'][k]['capture_clock_valid']=v.get('capture_integrity',{}).get('valid')
        supplemental=root/route/'command-state-audit.json'
        if supplemental.exists():
            audit=read(supplemental)
            assert audit['strict_comparison_sha256']==r['comparison_sha256']
            for k,v in audit['intervals'].items():
                r['intervals'][k].update(waveform=v.get('programme_waveform'),
                    preroll_only_clock_errors=v.get('timestamp_errors_confined_to_preroll'))
                if 'rapid_pause' in v:r['intervals'][k]['rapid_pause']=v['rapid_pause']
            r['last_audible_ms_after_reply']={k:v.get('last_audible_ms_after_reply') for k,v in audit['quiet'].items()}
            r['controls']={k:{field:v.get(field) for field in ('last_audible_command_delay_bounds_ms',
                'matched_control_comparison','capture_clock_valid')} for k,v in audit['quiet'].items()}
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('capture',type=Path);p.add_argument('out',type=Path)
    a=p.parse_args()
    a.out.write_text(json.dumps(summarize(a.capture),indent=2)+'\n',encoding='utf8')
