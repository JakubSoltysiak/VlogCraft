"""Aggregate completed Windows Job Object receipts without publishing private paths."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
from project_store import io_path

def aggregate(root):
    root=io_path(root.resolve())
    statuses=Counter();forced=Counter()
    for current, dirs, names in os.walk(root):
        dirs[:]=[d for d in dirs if not d.endswith('.data') and d not in ('preferences','prefs','webview')]
        if 'process-ownership.json' not in names:continue
        row=json.loads((Path(current)/'process-ownership.json').read_bytes())
        statuses['completed_process_receipts']+=1
        for key in ('job_members_at_cleanup','remaining_owned_processes','unrelated_processes_targeted',
                    'new_visible_terminal_windows_after','owned_visible_terminal_windows_at_cleanup'):
            statuses[key]+=row[key]
        statuses['windows_job_object_sessions']+=int(row['Windows_job'])
        forced.update(row['forced_member_roles'])
    return {'scope':'Completed desktop harness sessions only. Includes successful and unsuccessful feature tests. '
                    'Before/after window snapshots cannot exclude a brief intermediate flash. An external Setup transaction is checked independently.',
            'counts':dict(statuses),'forced_member_roles':dict(forced)}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('root',type=Path);p.add_argument('out',type=Path);a=p.parse_args()
    report=aggregate(a.root);a.out.write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(report)
