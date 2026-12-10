"""Windows desktop host. Each project window owns a distinct service and file lock."""
import argparse
import ctypes
import json
import logging
import msvcrt
import os
import subprocess
import sys
import tempfile
import threading
from copy import deepcopy
from http.server import ThreadingHTTPServer
from pathlib import Path

import webview
from webview.dom import DOMEventHandler
from app_version import DAILY_NAME, DEVELOPMENT_NAME, DEVELOPMENT_MARKER
from project_history import project_key
from project_store import io_path
from webview_response_adapter import configure_window, source_edge_overlay

BUNDLE = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent))
DEV_BUILD = getattr(sys, 'frozen', False) and (BUNDLE / DEVELOPMENT_MARKER).is_file()
APP_NAME = DEVELOPMENT_NAME if DEV_BUILD else DAILY_NAME
APP_DATA = Path(os.environ.get('VLOGCRAFT_PREFERENCES_DIR', Path(os.getenv('LOCALAPPDATA', Path.home())) / APP_NAME))


def webview_profile_path(project, cache):
    """Keep the original profile when Windows can provision it in the project cache."""
    project_profile = cache / 'webview'
    def can_create(path):
        size = len(str(path).encode('utf-16-le', errors='surrogatepass')) // 2
        return size < 248
    if can_create(project_profile) or project_profile.is_dir():
        return project_profile
    profile = APP_DATA / 'webview-profiles' / project_key(project)
    if can_create(profile):
        return profile
    # Keep profiles isolated even when QA or a portable configuration supplies deep preferences.
    return Path(tempfile.gettempdir()) / APP_NAME / 'webview-profiles' / project_key(APP_DATA) / project_key(project)


def run(project, *, explicit=True, observe_web_responses=False):
    from windows_maintenance import Maintenance
    maintenance = Maintenance(BUNDLE, sys.executable, 'development' if DEV_BUILD else 'daily',
                              installed=getattr(sys, 'frozen', False))
    with source_edge_overlay() as response_adapter_fallback:
        with maintenance.hold_editor():
            return run_window(project, explicit, observe_web_responses, response_adapter_fallback, maintenance)


def run_window(project, explicit, observe_web_responses, response_adapter_fallback, maintenance):
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('VlogCraft.Studio.Development' if DEV_BUILD else 'VlogCraft.Studio')
    project = project.resolve()
    cache = project.parent / (project.name + '.data')
    webview_profile = webview_profile_path(project, cache)
    io_path(cache).mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=io_path(cache / 'studio.log'), encoding='utf8', level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s')
    if response_adapter_fallback:
        logging.warning('Using original pywebview response events because %s', response_adapter_fallback)
    lock_file = io_path(cache / 'editor.lock').open('a+b')
    lock_file.seek(0)
    try:
        msvcrt.locking(lock_file.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as exc:
        raise RuntimeError('This project is already open in another window.') from exc

    os.environ['VLOGCRAFT_WORK'] = str(cache)
    os.environ['VLOGCRAFT_PROJECT'] = str(project)
    os.environ['PATH'] = str(BUNDLE / 'engine') + os.pathsep + os.environ['PATH']
    import server

    for folder in (server.MEDIA, server.THUMBS, server.PROXIES, server.REVIEWS, server.EXPORTS):
        io_path(folder).mkdir(parents=True, exist_ok=True)
    server.reconcile_export_jobs()
    server.media_ingest.recover(server.MEDIA_JOURNAL)
    # A window owns this cache exclusively. These are interrupted transfers.
    for part in server.MEDIA.glob('*.part'):
        if len(part.stem) == 32 and all(c in '0123456789abcdef' for c in part.stem):
            part.unlink(missing_ok=True)
    if not project.exists() and not server.RECOVERED:
        document=deepcopy(server.STATE)
        document['name']=project.stem
        server.save_state(document)
    http = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    http.daemon_threads = True
    url = f'http://127.0.0.1:{http.server_port}/'
    from desktop_recovery import RecoveryBridge,WindowsRecovery
    recovery_bridge=RecoveryBridge()
    recovery_bridge._maintenance=maintenance
    window = webview.create_window(APP_NAME + ' • ' + project.stem, url, width=1480,
                                   height=900, min_size=(960, 640), background_color='#000000',js_api=recovery_bridge)
    configure_window(window, observe_web_responses=observe_web_responses)
    webview.settings['ALLOW_DOWNLOADS'] = True
    webview.settings['ALLOW_FILE_URLS'] = False

    def select_media(start_folder=None):
        return window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                         directory=start_folder or '',
                                         file_types=('Media (' + ';'.join('*' + x for x in sorted(server.SUPPORTED)) + ')',
                                                     'All files (*.*)')) or []

    def select_media_folder(start_folder=None):
        chosen = window.create_file_dialog(webview.FileDialog.FOLDER,
                                           directory=start_folder or str(project.parent),
                                           allow_multiple=False)
        return chosen[0] if chosen else None

    def export_camera_profile(filename):
        chosen = window.create_file_dialog(webview.FileDialog.SAVE,
                                           directory=str(project.parent),
                                           save_filename=filename,
                                           file_types=('Camera profile JSON (*.json)',))
        return chosen[0] if chosen else None

    def choose_export(suggested=''):
        folder, name = server.export_dialog_defaults(suggested)
        files = window.create_file_dialog(webview.FileDialog.SAVE, directory=str(folder),
                                          save_filename=name, file_types=('MP4 video (*.mp4)',))
        return files[0] if files else None

    server.EXPORT_PREFERENCES = APP_DATA / 'export-location.json'
    server.EDITOR_PREFERENCES = APP_DATA / 'editor-preferences'
    server.CAMERA_PREFERENCES = APP_DATA / 'camera-profiles'
    server.CHOOSE_MEDIA_FILES = select_media
    server.CHOOSE_MEDIA_FOLDER = select_media_folder
    server.CHOOSE_CAMERA_EXPORT = export_camera_profile

    from desktop_projects import DesktopProjects

    def select_project(action, previous):
        opening = action == 'open'
        files = window.create_file_dialog(webview.FileDialog.OPEN if opening else webview.FileDialog.SAVE,
            directory=str(previous.parent if previous.parent.is_dir() else project.parent),
            save_filename='' if opening else 'Untitled.vlogcraft',
            file_types=('VlogCraft project (*.vlogcraft)', 'Studio 3 project (*.json)') if opening
                       else ('VlogCraft project (*.vlogcraft)',))
        return files[0] if files else None

    def launch_project(destination):
        # Each project has its own locked service, export queue and recovery journal.
        # An existing window can be identified even if two projects have the same name.
        from ctypes import wintypes
        user = ctypes.windll.user32
        name = 'VlogCraftStudio.' + project_key(destination)
        handles = []
        callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def locate(hwnd, _):
            if user.GetPropW(wintypes.HWND(hwnd), name):
                handles.append(hwnd)
                return False
            return True
        user.EnumWindows(callback(locate), 0)
        if handles:
            hwnd = wintypes.HWND(handles[0])
            if user.IsIconic(hwnd):
                user.ShowWindow(hwnd, 9)
            user.SetForegroundWindow(hwnd)
            return
        cmd = [sys.executable]
        if not getattr(sys, 'frozen', False):
            cmd.append(str(Path(__file__).resolve()))
        subprocess.Popen([*cmd, '--project', str(destination)], creationflags=subprocess.CREATE_NO_WINDOW)

    def project_document(action):
        with server.LOCK:
            state = deepcopy(server.STATE) if action=='save-as' else server.default_state()
            return server.timing.encode(state)

    projects = DesktopProjects(project, APP_DATA, select_project, launch_project,
                               server.validate_document, project_document)
    def remember_window():
        from ctypes import wintypes
        hwnd = wintypes.HWND(window.native.Handle.ToInt64())
        dark_frame = wintypes.BOOL(True)
        # Opt the standard title bar into the Windows application theme.
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_frame), ctypes.sizeof(dark_frame))
        ctypes.windll.user32.SetPropW(hwnd,
                                     'VlogCraftStudio.' + project_key(project), wintypes.HANDLE(1))
        if explicit:
            projects.history.visit(project)
    window.events.shown += remember_window

    def project_action(data):
        if data.get('action')=='media':
            return {'paths':list(select_media())}
        return projects.command(data)

    def choose_subtitle(fmt):
        if fmt:
            files = window.create_file_dialog(webview.FileDialog.SAVE, directory=str(project.parent),
                                              save_filename=project.stem+'.'+fmt,
                                              file_types=(fmt.upper()+' (*.'+fmt+')',))
        else:
            files = window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                              file_types=('Subtitle files (*.srt;*.vtt)',))
        return files[0] if files else None

    server.choose_subtitle = choose_subtitle
    server.choose_files = select_media
    server.choose_save_path = choose_export
    runtime = BUNDLE / 'engine/native'
    if all((runtime/name).is_file() for name in ('VlogCraftProject.exe','hdr-statistics.dll')):
        server.NATIVE_PROJECT_RUNTIME = runtime
        def choose_comparison_master():
            files=window.create_file_dialog(webview.FileDialog.OPEN,allow_multiple=False,
                                            file_types=('MP4 video (*.mp4)',))
            return files[0] if files else None
        server.CHOOSE_COMPARISON_MASTER = choose_comparison_master
    server.DESKTOP_ACTION = project_action
    import native_playback
    server.NATIVE_PLAYBACK=native_playback.Controller(window,cache,BUNDLE,premix_cache=server.PROGRAM_PREVIEW.premix)
    import performance_profile
    server.PERFORMANCE_DIAGNOSTICS=performance_profile.Diagnostics(BUNDLE,cache)
    recovery=WindowsRecovery(window,server,cache,url,webview_storage=webview_profile);recovery_bridge._host=recovery;server.DESKTOP_RECOVERY=recovery

    def on_drop(event):
        files = event.get('dataTransfer', {}).get('files', [])
        if not files:
            return
        paths = [f.get('pywebviewFullPath') for f in files]
        if not all(paths):
            window.run_js("void openMediaIngest('phone')")
            return
        window.run_js('void importNative(' + json.dumps(paths) + ')')

    def on_loaded():
        if recovery.model.closing:return
        from System import Action
        try:
            window.native.Invoke(Action(recovery.attach))
            if recovery.model.closing:return
            window.dom.document.events.drop += DOMEventHandler(on_drop, prevent_default=True)
            if not recovery.model.closing:window.run_js("document.documentElement.classList.add('native-ready')")
        except Exception:
            if not recovery.model.closing:raise

    closing=threading.Lock()
    allow_close=threading.Event()

    def finish_close(maintenance_action=None, discard_draft=False):
        try:
            # Do not finalize Python/.NET while pywebview is still creating its
            # DOM bridge and delivering startup callbacks. This wait is owned
            # by the close worker, never the Windows message thread.
            if recovery.model.phase=='loading' and not recovery.initial_ready.wait(20):
                logging.error('Editor initialization did not settle before close')
                recovery.dispatch(recovery.timeout)
                if maintenance_action:
                    maintenance.failed_close('Studio is still opening this project. Wait for it to finish and retry.')
                return
            if maintenance_action:
                if recovery.model.phase != 'ready':
                    raise ValueError('Wait for project recovery to finish before starting maintenance.')
                if not discard_draft and window.evaluate_js('maintenanceHasDraft()'):
                    raise ValueError('Apply or discard the unfinished Inspector or grade draft before continuing.')
            if recovery.model.phase not in ('ready','loading'):
                recovery.model.preserve(recovery.model.epoch-1);pending=False
            else:pending = window.evaluate_js('typeof state !== "undefined" && !!state && modified > persisted')
            if pending:
                done = threading.Event()
                result = []
                def saved(value):
                    result.append(value)
                    done.set()
                window.evaluate_js('flushSave().then(()=>true,()=>false)', saved)
                if not done.wait(8) or result != [True]:
                    if maintenance_action:
                        raise ValueError('The project could not be saved. Studio remains open so you can retry.')
                    if not window.create_confirmation_dialog('Save failed', 'Close and discard unsaved changes?'):
                        return
            with server.JOB_LOCK:
                busy = any(job['status'] == 'rendering' for job in server.JOBS.values())
            if maintenance_action:
                with server.UPLOAD_LOCK:
                    copying = bool(server.UPLOADS)
                transferring = window.evaluate_js('!document.getElementById("transferOverlay").hidden')
                if busy or copying or transferring:
                    raise ValueError('Finish or cancel active exports, imports or analysis, then retry maintenance.')
                done = threading.Event()
                durable = []
                def checkpoint_complete(value):
                    durable.append(value)
                    done.set()
                window.evaluate_js('maintenanceCheckpoint().then(()=>true,()=>false)', checkpoint_complete)
                if not done.wait(12) or durable != [True]:
                    raise ValueError('The recovery checkpoint could not be written. Studio remains open.')
                maintenance.start_handoff(maintenance_action, project)
            if busy and not window.create_confirmation_dialog('Background work', 'Stop active jobs and close this project?'):
                return
            allow_close.set();recovery.release_view()
            window.destroy()
        except Exception as error:
            logging.exception('Closing project')
            if maintenance_action:
                maintenance.failed_close(str(error))
            elif window.create_confirmation_dialog('Close project', 'The editor could not confirm its save. Close anyway?'):
                allow_close.set();recovery.release_view()
                window.destroy()
        finally:
            closing.release()

    def request_maintenance_close(action, discard_draft):
        if not closing.acquire(blocking=False):
            return False
        threading.Thread(target=finish_close, args=(action, discard_draft), daemon=True).start()
        return True

    maintenance.request_close = request_maintenance_close

    def on_closing():
        recovery.event('window_close',accepted=allow_close.is_set())
        if allow_close.is_set():return True
        if closing.acquire(blocking=False):
            threading.Thread(target=finish_close,daemon=True).start()
        return False

    window.events.loaded += on_loaded
    window.events.closing += on_closing
    threading.Thread(target=http.serve_forever, daemon=True).start()
    try:
        webview.start(gui='edgechromium', private_mode=False, storage_path=str(webview_profile),
                      icon=str(BUNDLE / 'web/branding/vlogcraft-approved.ico'))
    finally:
        import audio_cache
        from desktop_recovery import close_owned_resources
        def release_project():
            media = server.MEDIA_JOBS.current
            owners = [thread for thread in (server.EXPORT_THREAD, media.thread if media else None)
                      if thread and thread.is_alive()]
            if owners:
                # The OS also releases this lock if the entire host exits.
                def release_after_jobs():
                    for owner in owners:
                        owner.join()
                    lock_file.close()
                threading.Thread(target=release_after_jobs, daemon=True).start()
                raise TimeoutError('Project lock retained for draining media or export work')
            lock_file.close()
        close_owned_resources(recovery.event, [
            ('recovery', recovery.close), ('background_jobs', server.stop_background_jobs),
            ('maintenance', maintenance.close),
            ('native', server.NATIVE_PLAYBACK.close), ('diagnostics', server.PERFORMANCE_DIAGNOSTICS.close),
            ('audio_cache', audio_cache.cancel), ('frame_index', server.FRAME_INDEX.close),
            ('hdr10plus_index', server.HDR10PLUS_INDEX.close), ('program_preview', server.PROGRAM_PREVIEW.close),
            ('http_listener', http.shutdown), ('http_connections', http.server_close),
            ('cache_workers', lambda: server.CACHE_WORKERS.shutdown(wait=True,cancel_futures=True)),
            ('project_lock', release_project),
        ])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--project', type=Path, default=None)
    parser.add_argument('--observe-web-responses', action='store_true',
                        help='Keep WebView HTTP response events enabled for listeners added after startup')
    try:
        args = parser.parse_args()
        run(args.project or APP_DATA / 'Projects' / 'My film.vlogcraft', explicit=args.project is not None,
            observe_web_responses=args.observe_web_responses)
    except Exception as error:
        logging.exception('Studio startup')
        ctypes.windll.user32.MessageBoxW(0, str(error), 'VlogCraft Studio', 0x10)
        sys.exit(1)
