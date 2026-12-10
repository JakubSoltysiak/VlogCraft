"""Bounded paired installation arms for the existing workspace timing gate."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'benchmarks'),str(ROOT/'tests')]


WORKSPACES=('Audio','Edit','Color')
GATE_CYCLES=3
MAX_CYCLES=12
MEDIAN_DELTA_LIMIT_MS=3
PROJECT='Workspace timing.vlogcraft'


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream,'sha256').hexdigest()


def save_json(path, value):
    path.write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')


def fixture_identity(root):
    source=root/'generated'
    return {'project_sha256':digest(root/PROJECT),
            'source_sha256':{path.name:digest(path) for path in sorted(source.glob('*.png'))}}


def seed(root):
    import server
    import timing
    from windows_workspace import slates

    root.mkdir(parents=True,exist_ok=False)
    document=server.default_state()
    document['name']='Workspace timing'
    document['output'].update(width=960,height=540,fps=30)
    for index,name in enumerate(slates(root/'generated')):
        path=Path(name)
        document['assets'].append({'id':f'still-{index}', 'path':str(path.resolve()), 'kind':'image',
                                    'name':path.name, 'size':path.stat().st_size,**server.probe(path)})
    track=document['tracks'][0]
    track['clips']=[dict(server.default_clip(document['assets'][index%6],index*4),
                         id=f'scene-{index}',end=4) for index in range(36)]
    document['markers']=[{'id':'reveal','positionTick':240000,'label':'First reveal'},
                         {'id':'cutaway','positionTick':960000,'label':'Cutaway'}]
    encoded=timing.encode(document)
    server.validate_document(encoded)
    save_json(root/PROJECT,encoded)
    fingerprint=fixture_identity(root)
    save_json(root/'fixture.json',fingerprint)
    return fingerprint


def stats(values):
    return {'min':min(values),'median':median(values),'max':max(values),'samples':values}


def couple(control, candidate):
    match_keys=('fixture','power_scheme','viewport','webview','requested_cycles','workspace_order','starting_workspace')
    differences=[field for field in match_keys if control.get(field)!=candidate.get(field)]
    if control.get('power')!='AC' or candidate.get('power')!='AC':
        differences.append('AC_power')
    report={'complete':control.get('complete') is True and candidate.get('complete') is True,
            'matched_conditions':not differences,'condition_differences':differences,
            'legacy_gate_median_delta_limit_ms':MEDIAN_DELTA_LIMIT_MS,'legacy_gate_cycles':GATE_CYCLES,
            'control_exe_sha256':control.get('exe_sha256'),'candidate_exe_sha256':candidate.get('exe_sha256'),
            'background_cpu_percent':{'control':control.get('background_cpu_percent'),
                                      'candidate':candidate.get('background_cpu_percent')},'workspaces':{}}
    focus=True
    gate_samples_ready=True
    for name in WORKSPACES:
        before=[row for row in control['samples'] if row['preset']==name]
        after=[row for row in candidate['samples'] if row['preset']==name]
        focused=bool(before and after) and all(row['focused_visible'] for row in before[:GATE_CYCLES]+after[:GATE_CYCLES])
        focus=focus and focused
        if min(len(before),len(after))<GATE_CYCLES:
            gate_samples_ready=False
            continue
        legacy_before=stats([row['second_frame_ms'] for row in before[:GATE_CYCLES]])
        legacy_after=stats([row['second_frame_ms'] for row in after[:GATE_CYCLES]])
        delta=legacy_after['median']-legacy_before['median']
        fields=('handler_ms','first_frame_ms','second_frame_ms','after_handler_ms','between_callbacks_ms',
                'layouts','style_recalculations','TaskDuration','ScriptDuration','LayoutDuration','RecalcStyleDuration')
        summary={}
        for field in fields:
            left=[row.get(field,row['main_thread_ms'].get(field)) for row in before]
            right=[row.get(field,row['main_thread_ms'].get(field)) for row in after]
            if None not in left and None not in right:
                a,b=stats(left),stats(right)
                summary[field]={'control':a,'candidate':b,'median_delta':b['median']-a['median']}
        report['workspaces'][name]={'foreground_visible':focused,
            'foreground_visible_all_cycles':all(row['focused_visible'] for row in before+after),
            'legacy_gate':{'control':legacy_before,'candidate':legacy_after,'median_delta_ms':delta,
                           'within_delta_limit':delta<=MEDIAN_DELTA_LIMIT_MS},
            'descriptive_all_cycles':summary}
    report['foreground_visible_in_both_arms']=focus
    report['gate_evaluable']=report['complete'] and report['matched_conditions'] and focus and gate_samples_ready
    report['strict_workspace_gate_passed']=(all(row['legacy_gate']['within_delta_limit']
        for row in report['workspaces'].values()) if report['gate_evaluable'] else None)
    return report


def exposed(surface):
    return surface['visible'] and not surface['minimized'] and surface['foreground_is_editor_window'] and surface['preview_center_unobscured']


def run(executable, fixture, results, cycles):
    import psutil
    from window_visibility import request_focus, surface_visibility
    from windows_edit_stability_timing import ready
    from windows_managed_rgb_delivery import power_line
    from windows_practical_editing import power_scheme_id, pressure, workspace_timing
    from windows_project_switcher import window
    from windows_session import session

    if not GATE_CYCLES<=cycles<=MAX_CYCLES:
        raise ValueError(f'Choose between {GATE_CYCLES} and {MAX_CYCLES} cycles')
    identity=fixture_identity(fixture)
    if identity!=json.loads((fixture/'fixture.json').read_bytes()) or len(identity['source_sha256'])!=6:
        raise ValueError('The shared workspace fixture changed')
    results.mkdir(parents=True,exist_ok=False)
    report_path=results/'workspace-timing.json'
    project=results/PROJECT
    project.write_bytes((fixture/PROJECT).read_bytes())
    report={'complete':False,'fixture':identity,'exe_sha256':digest(executable),'requested_cycles':cycles,
            'workspace_order':list(WORKSPACES),'samples':[],
            'power':power_line(),'power_scheme':power_scheme_id(subprocess.check_output(['powercfg','/getactivescheme'])),
            'background_cpu_percent':psutil.cpu_percent(interval=1),'initial_pressure':pressure(results)}
    started=perf_counter()
    save_json(report_path,report)
    try:
        assert report['power']=='AC'
        with patch.dict(os.environ,{'VLOGCRAFT_PREFERENCES_DIR':str(results/'preferences'),
                                    'VLOGCRAFT_QA_KEEP_VISIBLE':'1'}):
            with session(executable,results/'editor',offline=True,project_path=project) as (page,host,_,errors):
                page.set_default_timeout(12000)
                report['window_seconds']=page._vlogcraft_launch_seconds
                report['media_worker_idle_seconds']=ready(host,page,timeout=150)
                page.locator('.track-clip').nth(1).click()
                page.evaluate('seek(6)')
                hwnd=window(project)
                assert hwnd, 'The fixture editor has no owned top-level window'
                report['requested_focus']=request_focus(hwnd)
                cdp=page.context.new_cdp_session(page)
                try:
                    cdp.send('Performance.enable')
                    report['viewport']=page.evaluate('({width:innerWidth,height:innerHeight,dpr:devicePixelRatio})')
                    report['webview']=cdp.send('Browser.getVersion')['product']
                    report['starting_workspace']=page.locator('#workspacePreset').input_value()
                    assert report['starting_workspace']=='Edit'
                    # The metric exercises the same editor dispatch as the existing gate.
                    # Pointer selection above is separate from the timed programme.
                    for index in range(cycles):
                        for name in WORKSPACES:
                            visible_before=surface_visibility(host,hwnd)
                            row=workspace_timing(page,cdp,name)
                            visible_after=surface_visibility(host,hwnd)
                            report['samples'].append({'cycle':index+1,'preset':name,
                                'visible_before':visible_before,'visible_after':visible_after,
                                'focused_visible':exposed(visible_before) and exposed(visible_after)
                                    and row['visibility']=='visible' and row['has_focus'],**row})
                            save_json(report_path,report)
                finally:
                    cdp.detach()
                assert not errors,errors
        report['end_power']=power_line()
        assert report['end_power']=='AC'
        assert fixture_identity(fixture)==identity
        ownership=json.loads((results/'editor'/'process-ownership.json').read_bytes())
        report['owned_processes_remaining']=ownership['remaining_owned_processes']
        report['job_members_at_cleanup']=ownership['job_members_at_cleanup']
        assert not report['owned_processes_remaining'] and not report['job_members_at_cleanup']
        report['complete']=True
    except Exception as error:
        report['failure']=str(error)
        raise
    finally:
        report['elapsed_seconds']=perf_counter()-started
        save_json(report_path,report)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='operation',required=True)
    prepare=commands.add_parser('seed',help='Create one generated fixture shared by both arms')
    prepare.add_argument('fixture',type=Path)
    measure=commands.add_parser('run',help='Measure one installed build')
    for name in ('executable','fixture','results'):
        measure.add_argument(name,type=Path)
    measure.add_argument('--cycles',type=int,default=9)
    comparison=commands.add_parser('compare',help='Evaluate the two retained arms')
    for name in ('control','candidate','results'):
        comparison.add_argument(name,type=Path)
    args=parser.parse_args()
    if args.operation=='seed':
        print(json.dumps(seed(args.fixture.resolve()),indent=2))
    elif args.operation=='run':
        report=run(args.executable.resolve(),args.fixture.resolve(),args.results.resolve(),args.cycles)
        print(json.dumps({'complete':report['complete'],'samples':len(report['samples'])}))
    else:
        report=couple(json.loads(args.control.read_bytes()),json.loads(args.candidate.read_bytes()))
        save_json(args.results,report)
        print(json.dumps({'evaluable':report['gate_evaluable'],'passed':report['strict_workspace_gate_passed']}))
        if report['strict_workspace_gate_passed'] is not True:
            raise SystemExit(1)


if __name__=='__main__':
    main()
