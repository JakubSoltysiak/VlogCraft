"""Apply identical grading trace hooks to disposable source checkouts.

Run grade_export_trace.py --check CHECKOUT or --apply CHECKOUT from any directory.
Build/launch those checkouts using the same parameters as one another. Set
VLOGCRAFT_GRADE_EXPORT_TRACE_DIR to an existing absolute results directory
for the diagnostic session only. The host writes export-trace-<host-pid>.json
on normal process exit, after the client observes the export in a valid run.

All recorded nanoseconds use the host's monotonic perf_counter_ns. On the same
Windows boot with Python 3.10+ in both processes, the client's perf_counter_ns
uses the same system-wide QPC clock. Retain raw timestamps to correlate client
observation with status_write_end (state=done). A watcher records its own
return from the existing kernel exit wait. The host's child_wait_return also
includes stdout draining. A positive progress event is an observed FFmpeg
progress record on the unchanged update cadence.
"""
import argparse
from pathlib import Path
import subprocess


IMPORT = 'import grade_export_trace_runtime as grade_trace\n'
HELPER = 'grade_export_trace_runtime.py'

# Each replacement preserves the existing statements and their relative order.
# Replacements are checked together before any target file is written.
HOOKS = {
    'server.py': (
        ('import export_jobs\n', 'import export_jobs\n'+IMPORT),
        (
            "        path=urlparse(self.path).path\n        try:\n            data=self.read_json()\n",
            "        path=urlparse(self.path).path\n"
            "        grade_request_ns=grade_trace.request_clock(path)\n"
            "        try:\n            data=self.read_json()\n",
        ),
        (
            "                global EXPORT_THREAD\n                with JOB_LOCK:\n"
            "                    require_export_slot()\n                with LOCK:snap=deepcopy(STATE)\n",
            "                global EXPORT_THREAD\n"
            "                grade_trace.begin(grade_request_ns, data)\n"
            "                grade_trace.mark('precheck_begin')\n"
            "                with JOB_LOCK:\n                    require_export_slot()\n"
            "                grade_trace.mark('snapshot_copy_begin')\n"
            "                with LOCK:snap=deepcopy(STATE)\n"
            "                grade_trace.mark('snapshot_copy_end')\n",
        ),
        (
            "                dest.parent.mkdir(parents=True,exist_ok=True)\n"
            "                with JOB_LOCK:\n                    require_export_slot()\n",
            "                dest.parent.mkdir(parents=True,exist_ok=True)\n"
            "                grade_trace.mark('admission_begin')\n"
            "                with JOB_LOCK:\n                    require_export_slot()\n"
            "                    grade_trace.mark('admitted')\n",
        ),
        (
            "                    receipt = export_jobs.start(WORK,snap,dest,{\n",
            "                    grade_trace.mark('receipt_start_begin')\n"
            "                    receipt = export_jobs.start(WORK,snap,dest,{\n",
        ),
        (
            "                    },status)\n                    started = time.monotonic()\n",
            "                    },status)\n"
            "                    grade_trace.mark('receipt_start_end')\n"
            "                    started = time.monotonic()\n",
        ),
        (
            "                    EXPORT_THREAD=thread\n"
            "                    try:\n                        thread.start()\n",
            "                    EXPORT_THREAD=thread\n"
            "                    try:\n"
            "                        grade_trace.mark('worker_start_call')\n"
            "                        thread.start()\n"
            "                        grade_trace.mark('worker_start_return')\n",
        ),
        (
            "                if not review:remember_export_folder(dest)\n"
            "                return self.json_response({'started':True,'url':",
            "                grade_trace.mark('remember_export_folder_begin')\n"
            "                if not review:remember_export_folder(dest)\n"
            "                grade_trace.mark('remember_export_folder_end')\n"
            "                return self.json_response({'started':True,'url':",
        ),
        (
            "        except Exception as ex:return self.reject(ex)\n\ndef main():",
            "        except Exception as ex:return self.reject(ex)\n"
            "        finally:grade_trace.finish_request(grade_request_ns)\n\ndef main():",
        ),
        (
            "    job_id = JOBS['export'].get('_receipt', {}).get('job_id')\n    owned=ExitStack()\n"
            "    try:\n        temp=owned.enter_context(export_scratch.create(WORK,dest))\n",
            "    job_id = JOBS['export'].get('_receipt', {}).get('job_id')\n"
            "    grade_trace.worker_enter(job_id)\n"
            "    owned=ExitStack()\n"
            "    try:\n"
            "        grade_trace.mark('scratch_registration_begin')\n"
            "        temp=owned.enter_context(export_scratch.create(WORK,dest))\n"
            "        grade_trace.mark('scratch_registration_end')\n",
        ),
        (
            "        def stage(name,index,count,start,end,fps):\n",
            "        def stage(name,index,count,start,end,fps):\n"
            "            grade_trace.stage(name,index)\n",
        ),
        (
            "    try:\n        owned.close()\n    except Exception as cleanup_error:",
            "    grade_trace.mark('scratch_cleanup_begin')\n"
            "    try:\n        owned.close()\n    except Exception as cleanup_error:",
        ),
        (
            "        terminal['cleanupWarning'] = str(cleanup_error)\n    if JOBS['export']",
            "        terminal['cleanupWarning'] = str(cleanup_error)\n"
            "    grade_trace.mark('scratch_cleanup_end')\n    if JOBS['export']",
        ),
        (
            "    job_status('export',**terminal,_finished=time.monotonic())\n",
            "    grade_trace.mark('terminal_status_begin', state=terminal['status'])\n"
            "    job_status('export',**terminal,_finished=time.monotonic())\n"
            "    grade_trace.mark('terminal_status_return', state=terminal['status'])\n",
        ),
        (
            'def exec_process(command,cwd,which):\n',
            "def exec_process(command,cwd,which):\n"
            "    grade_context=grade_trace.scope() if which == 'export' else None\n"
            "    grade_trace.mark_at(grade_context, 'command_ready')\n",
        ),
        (
            "            p=ownership.enter_context(launch(cmd,cwd,errors))\n",
            "            grade_trace.mark_at(grade_context, 'owned_launch_begin')\n"
            "            p=ownership.enter_context(launch(cmd,cwd,errors))\n"
            "            grade_trace.mark_at(grade_context, 'owned_launch_return', child_pid=p.pid)\n",
        ),
        (
            "            fields = {}\n            for line in p.stdout:\n",
            "            fields = {}\n            grade_positive_progress=False\n            for line in p.stdout:\n",
        ),
        (
            "                if key == b'progress':\n                    update_export_progress(fields)\n",
            "                if key == b'progress':\n"
            "                    if grade_context is not None and not grade_positive_progress:\n"
            "                        grade_positive_progress=grade_trace.mark_positive_progress(grade_context, fields, p.pid)\n"
            "                    update_export_progress(fields)\n",
        ),
        (
            "            p.wait()\n            if CANCEL[which].is_set():raise RuntimeError('Cancelled')\n",
            "            p.wait()\n"
            "            grade_trace.mark_at(grade_context, 'child_wait_return', child_pid=p.pid, code=p.returncode)\n"
            "            if CANCEL[which].is_set():raise RuntimeError('Cancelled')\n",
        ),
        (
            "    export_destination(str(dest), assets)\n",
            "    export_destination(str(dest), assets)\n"
            "    grade_trace.mark('atomic_publish_begin')\n",
        ),
        (
            "        os.link(part,dest)  # Atomic no-clobber publication on POSIX.\n",
            "        os.link(part,dest)  # Atomic no-clobber publication on POSIX.\n"
            "    grade_trace.mark('atomic_publish_end')\n",
        ),
    ),
    'export_jobs.py': (
        ('import psutil\n', 'import psutil\n'+IMPORT),
        ("    job_id = uuid.uuid4().hex\n",
         "    job_id = uuid.uuid4().hex\n    grade_trace.bind(job_id)\n"),
        (
            "    frozen = _json_bytes(snapshot)\n",
            "    grade_trace.mark('frozen_snapshot_encode_begin')\n"
            "    frozen = _json_bytes(snapshot)\n"
            "    grade_trace.mark('frozen_snapshot_encode_end')\n",
        ),
        (
            "    atomic_write(folder / 'project.json', frozen)\n"
            "    atomic_write(folder / 'status.json', _json_bytes(record))\n",
            "    grade_trace.mark('initial_project_write_begin')\n"
            "    atomic_write(folder / 'project.json', frozen)\n"
            "    grade_trace.mark('initial_project_write_end')\n"
            "    grade_trace.mark('initial_status_write_begin')\n"
            "    atomic_write(folder / 'status.json', _json_bytes(record))\n"
            "    grade_trace.mark('initial_status_write_end')\n",
        ),
        (
            "    atomic_write(Path(work) / 'export-jobs' / record['job_id'] / 'status.json', _json_bytes(updated))\n",
            "    grade_trace.mark('status_write_begin', state=status.get('status'))\n"
            "    atomic_write(Path(work) / 'export-jobs' / record['job_id'] / 'status.json', _json_bytes(updated))\n"
            "    grade_trace.mark('status_write_end', state=status.get('status'))\n",
        ),
        (
            "    proof = _file_proof(part, staged=True, cancelled=cancelled)\n",
            "    grade_trace.mark('publication_proof_begin')\n"
            "    proof = _file_proof(part, staged=True, cancelled=cancelled)\n"
            "    grade_trace.mark('publication_proof_end')\n",
        ),
        (
            "    atomic_write(Path(work) / 'export-jobs' / record['job_id'] / 'publication.json', _json_bytes(intent))\n",
            "    grade_trace.mark('publication_intent_write_begin')\n"
            "    atomic_write(Path(work) / 'export-jobs' / record['job_id'] / 'publication.json', _json_bytes(intent))\n"
            "    grade_trace.mark('publication_intent_write_end')\n",
        ),
    ),
    'render_engine.py': (
        ('import subprocess\n', 'import subprocess\n'+IMPORT),
        (
            "        command=segment_command(state,start,end,video,jobdir,quality,'video')\n",
            "        grade_trace.mark('command_prepare_begin')\n"
            "        command=segment_command(state,start,end,video,jobdir,quality,'video')\n",
        ),
        (
            "        runner(segment_command(state,start,end,audio,jobdir,quality,'audio'),str(jobdir))\n",
            "        grade_trace.mark('command_prepare_begin')\n"
            "        runner(segment_command(state,start,end,audio,jobdir,quality,'audio'),str(jobdir))\n",
        ),
        (
            "    if stage:stage('segment-mux')\n",
            "    if stage:stage('segment-mux')\n    grade_trace.mark('command_prepare_begin')\n",
        ),
        (
            '    """Assemble complete segments on the original sequence and audio clocks."""\n',
            '    """Assemble complete segments on the original sequence and audio clocks."""\n'
            "    grade_trace.mark('final_mux_setup_begin')\n",
        ),
        (
            "        if on_stage:on_stage('final-mux',len(segments),len(segments),0,segments[-1][1],fps)\n",
            "        if on_stage:on_stage('final-mux',len(segments),len(segments),0,segments[-1][1],fps)\n"
            "        grade_trace.mark('command_prepare_begin')\n",
        ),
        (
            "        if cancelled():raise RuntimeError('Export cancelled')\n        if limiter:\n",
            "        grade_trace.mark('staged_file_complete')\n"
            "        if cancelled():raise RuntimeError('Export cancelled')\n        if limiter:\n",
        ),
    ),
    'windows_export_process.py': (
        ('from weakref import ref\n', 'from weakref import ref\n'+IMPORT+'import time\n'),
        (
            "        _checked(create_process(executable, line, None, None, bool(inherit), flags | 0x80400,\n"
            "                                env, cwd, ct.byref(startup), ct.byref(info)))\n",
            "        grade_trace.mark('create_process_call')\n"
            "        _checked(create_process(executable, line, None, None, bool(inherit), flags | 0x80400,\n"
            "                                env, cwd, ct.byref(startup), ct.byref(info)))\n"
            "        grade_trace.mark('create_process_return', child_pid=info.pid)\n",
        ),
        (
            "        super().__init__(command, **kwargs)\n",
            "        super().__init__(command, **kwargs)\n"
            "        self._grade_context = grade_trace.scope()\n",
        ),
        (
            "            worker = owner()\n            if worker is not None:\n                worker._release_job()\n",
            "            worker = owner()\n"
            "            if worker is not None:\n"
            "                grade_context = worker._grade_context\n"
            "                grade_exit_ns = time.perf_counter_ns() if grade_context is not None else None\n"
            "                worker._release_job()\n"
            "                grade_trace.mark_at(grade_context, 'child_exit_signal_observed', grade_exit_ns,\n"
            "                                    child_pid=worker.pid)\n",
        ),
    ),
}


def render_patch(checkout):
    """Validate every anchor and return replacements in native line endings."""
    files = {}
    for filename, hooks in HOOKS.items():
        path = checkout / filename
        source = path.read_bytes()
        newline = '\r\n' if b'\r\n' in source else '\n'
        text = source.decode('utf8').replace('\r\n', '\n')
        for anchor, replacement in hooks:
            # One marker surrounds registration on both sides of the PR #35
            # change. Preserve the actual call for each checkout under test.
            if filename == 'server.py':
                calls = (('temp=owned.enter_context(export_scratch.create(WORK,dest))',
                          'temp,publication=export_scratch.render_directories(owned,WORK,dest)'),
                         ('dest.parent.mkdir(parents=True,exist_ok=True)',
                          'project_store.io_path(dest).parent.mkdir(parents=True,exist_ok=True)'))
                for old,new in calls:
                    if old in anchor and new in text:
                        anchor = anchor.replace(old,new)
                        replacement = replacement.replace(old,new)
            count = text.count(anchor)
            if count != 1:
                raise ValueError(f'{filename} has {count} matches for {anchor.splitlines()[0]!r}, expected one')
            text = text.replace(anchor, replacement, 1)
        files[path] = text.replace('\n', newline).encode('utf8')
    path = checkout / HELPER
    if path.exists():
        raise ValueError(f'{path} already exists')
    files[path] = Path(__file__).with_name(HELPER).read_bytes()
    for path, data in files.items():
        compile(data, str(path), 'exec')
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--check', metavar='CHECKOUT', type=Path)
    action.add_argument('--apply', metavar='CHECKOUT', type=Path)
    args = parser.parse_args()
    checkout = (args.check or args.apply).resolve()
    files = render_patch(checkout)
    if args.apply:
        changed = subprocess.check_output(
            ['git', '-C', str(checkout), 'status', '--porcelain', '--', *HOOKS, HELPER], text=True,
        )
        if changed:
            raise ValueError(f'Trace target has local changes. Use a disposable clean checkout:\n{changed}')
        for path, data in files.items():
            path.write_bytes(data)
    print(('Applied' if args.apply else 'Checked') + f' {len(files)} diagnostic files in {checkout}')


if __name__ == '__main__':
    main()
