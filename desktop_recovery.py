"""Event-driven Windows view recovery. Project state stays owned by the local backend."""
from copy import deepcopy
from datetime import datetime,timezone
from pathlib import Path
import base64,gzip,hashlib,json,logging,threading,time,shutil
import project_store
from webview_response_adapter import SUBSCRIPTION_WITNESS


def close_owned_resources(event, steps):
    """Attempt independent releases even if one component cannot drain."""
    for owner, action in steps:
        event('cleanup_begin', owner=owner)
        try:
            action()
        except Exception as error:
            logging.exception('Closing %s', owner)
            event('cleanup_failed', owner=owner, exception_type=type(error).__name__)
        else:
            event('cleanup_end', owner=owner)


class Journal:
    """One coalescing writer; acknowledgements follow atomic publication, never precede it."""
    def __init__(self,path,ack=lambda epoch,sequence:None):
        self.path=project_store.io_path(path);self.ack=ack;self.guard=threading.RLock();self.pending=None;self.thread=None
        self.latest=None;self.error=None;self.warning=None
        if self.path.is_file():
            try:self.latest=json.loads(self.path.read_text('utf8'))
            except (ValueError,OSError):
                self.warning='An unreadable recovery checkpoint was retained; the published project was opened.'
                shutil.copy2(self.path,self.path.with_name(self.path.stem+'-unreadable-'+str(time.time_ns())+'.json'))
                logging.exception('Reading recovery checkpoint')

    def submit(self,record):
        with self.guard:
            self.latest=record;self.pending=record
            if self.thread is None or not self.thread.is_alive():
                self.thread=threading.Thread(target=self._write,daemon=True);self.thread.start()

    def _write(self):
        while True:
            with self.guard:
                record=self.pending;self.pending=None
                if record is None:self.thread=None;return
            try:
                project_store.atomic_write(self.path,json.dumps(record,ensure_ascii=False,allow_nan=False).encode('utf8'))
                with self.guard:self.error=None
                self.ack(record['epoch'],record['sequence'])
            except Exception as exc:
                with self.guard:self.error=exc
                logging.exception('Publishing recovery checkpoint')

    def flush(self):
        with self.guard:worker=self.thread
        if worker and worker is not threading.current_thread():worker.join(timeout=8)
        with self.guard:
            if self.thread and self.thread.is_alive():raise TimeoutError('Recovery checkpoint is still being written')
            if self.error:raise OSError('Recovery checkpoint publication failed') from self.error


class Recovery:
    UI_KEYS=('playhead','zoom','selectedId','selectedAssetId','insTab','snap','useProxies','engine','resolution','source','undo','redo','history')
    def __init__(self,server,cache,event=lambda name,**data:None,ack=lambda epoch,sequence:None):
        self.server=server;self.event=event;self.guard=threading.RLock();self.phase='loading';self.closing=False
        self.journal=Journal(Path(cache)/'recovery-checkpoint.json',ack);old=self.journal.latest
        self.epoch=int(old.get('epoch',-1))+1 if old else 0;self.sequence=-1;self.saved={};self.restore=None
        self.disk_digest=self.digest();self.document=None;self.ui={};self.revision=0
        if old:
            if old.get('disk_digest')==self.disk_digest:
                try:
                    with server.LOCK:
                        if old.get('document') and old.get('revision',0)>old.get('saved_revision',-1):
                            server.save_state(server.validate_state(old['document']))
                            self.disk_digest=self.digest();self.event('startup_draft_restored')
                    self.restore=self.restore_ui(old.get('ui',{}));self.ui=deepcopy(self.restore)
                except (ValueError,TypeError,KeyError):
                    shutil.copy2(self.journal.path,self.journal.path.with_name('recovery-checkpoint-rejected-'+str(time.time_ns())+'.json'))
                    self.journal.warning='An invalid recovery draft was retained; the published project was opened.'
                    self.event('startup_draft_invalid')
            else:self.event('startup_checkpoint_stale')

    def digest(self):
        path=project_store.io_path(self.server.PROJECT)
        return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None

    def restore_ui(self,ui):
        result=deepcopy(ui);history=result.get('history')
        if history is not None:
            try:
                if history['encoding']=='gzip-base64':raw=gzip.decompress(base64.b64decode(history['data'],validate=True))
                elif history['encoding']=='json':raw=history['data']
                else:raise ValueError('Unsupported history encoding')
                parsed=json.loads(raw)
                if not isinstance(parsed,dict) or not all(isinstance(parsed.get(k),list) for k in ('undo','redo')):raise ValueError('Invalid history stacks')
            except Exception:
                shutil.copy2(self.journal.path,self.journal.path.with_name('recovery-history-invalid-'+str(time.time_ns())+'.json'))
                self.journal.warning='Invalid recovery history was retained; the project was restored without that history.'
                result.pop('history',None);self.event('recovery_history_invalid')
        return result

    def check_epoch(self,epoch):
        with self.guard:
            if int(epoch)!=self.epoch:raise ValueError('This editor view was replaced; an obsolete save was rejected')

    def checkpoint(self,data):
        with self.guard:
            if self.closing or int(data.get('epoch',-1))!=self.epoch:return False
            sequence=int(data.get('sequence',-1))
            if sequence<=self.sequence:return False
            ui=data.get('ui',{})
            if not isinstance(ui,dict):raise ValueError('Invalid recovery view')
            history=ui.get('history')
            if history is not None and (not isinstance(history,dict) or history.get('encoding') not in ('json','gzip-base64') or not isinstance(history.get('data'),str)):
                raise ValueError('Invalid recovery history encoding')
            document=data.get('document')
            if document is not None:
                if not isinstance(document,dict):raise ValueError('Invalid recovery draft')
                self.document={k:document[k] for k in ('name','tracks','output','markers') if k in document}
                self.revision=int(data.get('revision',0))
            if 'history' in ui:
                self.ui.pop('undo',None);self.ui.pop('redo',None)
            elif 'undo' in ui or 'redo' in ui:self.ui.pop('history',None)
            selected={k:ui[k] for k in self.UI_KEYS if k in ui}
            if history is not None:selected['history']={k:history[k] for k in ('encoding','data')}
            self.ui.update(selected);self.sequence=sequence
            record={'epoch':self.epoch,'sequence':sequence,'revision':self.revision,'saved_revision':self.saved.get(self.epoch,-1),
                    'document':self.document,'ui':deepcopy(self.ui),'disk_digest':self.disk_digest}
            self.journal.submit(record)
            return True

    def note_saved(self,epoch,revision):
        with self.guard:
            self.saved[epoch]=max(int(revision),self.saved.get(epoch,-1));self.disk_digest=self.digest()
            if epoch==self.epoch and self.journal.latest and self.journal.latest['epoch']==epoch:
                record=dict(self.journal.latest,saved_revision=self.saved[epoch],disk_digest=self.disk_digest)
                self.journal.submit(record)

    def begin(self):
        with self.guard:
            if self.closing or self.phase in ('recovering','failed'):return None
            old=self.epoch;self.epoch+=1;self.phase='recovering';return old

    def preserve(self,old_epoch):
        self.journal.flush()
        with self.server.LOCK:
            with self.guard:
                record=self.journal.latest
                if record and record['epoch']==old_epoch:
                    saved=self.saved.get(old_epoch,record.get('saved_revision',-1))
                    if record.get('document') and record['revision']>saved:
                        self.server.save_state(self.server.validate_state(record['document']))
                        self.event('draft_restored',revision=record['revision'],saved_revision=saved)
                    self.restore=self.restore_ui(record.get('ui',{}))
                else:self.restore=self.restore_ui(self.ui)
                if self.restore.get('engine')=='native':self.restore['playhead']=max(0,self.server.NATIVE_PLAYBACK.clock_position/1e6)
                self.disk_digest=self.digest();self.sequence=-1;self.document=None;self.revision=0
                self.saved={k:v for k,v in self.saved.items() if k>=old_epoch};self.saved[self.epoch]=0

    def status(self):
        with self.guard:return {'epoch':self.epoch,'phase':self.phase,'restore':deepcopy(self.restore),'warning':self.journal.warning}

    def ready(self,epoch):
        with self.guard:
            self.check_epoch(epoch)
            self.phase='ready';self.restore=None
        self.event('view_ready',epoch=epoch)


class WindowsRecovery:
    """UI-thread hooks plus bounded recovery workers. No heartbeat/polling thread."""
    def __init__(self,window,server,cache,url,*,webview_storage=None):
        self.window=window;self.server=server;self.cache=Path(cache);self.url=url;self.started=time.perf_counter()
        self.webview_storage=Path(webview_storage) if webview_storage is not None else self.cache/'webview'
        self.log_guard=threading.Lock();self.control=None;self.pending_control=None
        self.handlers=[];self.token=0;self.allowed_navigation=0
        self.timer=None;self.worker=None;self.attempts=[];self.overlay=None;self.last_failure_browser=False
        self.initial_ready=threading.Event()
        self.browser_released=threading.Event()
        self.model=Recovery(server,cache,self.event);self.model.phase='loading'

    def event(self,name,**data):
        # Whitelist event values at call sites: never URLs, project/source names or arbitrary messages.
        row={'utc':datetime.now(timezone.utc).isoformat(),'monotonic_seconds':round(time.perf_counter()-self.started,6),'event':name,**data}
        with self.log_guard:
            try:
                with project_store.io_path(self.cache/'lifecycle.jsonl').open('a',encoding='utf8') as f:f.write(json.dumps(row)+'\n')
            except OSError:
                logging.exception('Writing local recovery diagnostics')

    def dispatch(self,callback):
        if self.model.closing:return
        from System import Action
        form=self.window.native
        def guarded():
            if not self.model.closing and not form.IsDisposed:callback()
        try:
            if not form.IsDisposed and not form.Disposing and form.IsHandleCreated:form.BeginInvoke(Action(guarded))
        except Exception:
            if not self.model.closing:raise

    def bind(self,target,name,handler):
        getattr(target,name).__iadd__(handler)
        self.handlers.append((target,name,handler))

    def wait_for_controller(self,control):
        self.pending_control=control
        token=self.token
        def initialized(sender,args):
            if token!=self.token or self.model.closing:return
            # Unsubscribe before acting, including on failed initialization.
            self.detach()
            if args.IsSuccess:self.attach()
            else:self.timeout()
        self.bind(control,'CoreWebView2InitializationCompleted',initialized)

    def attach(self):
        if self.model.closing:return
        control=self.window.native.webview
        if self.control is not None and self.control.Equals(control):return
        self.detach();token=self.token;core=control.CoreWebView2
        self.browser_released.clear()
        def failed(sender,args):
            if token!=self.token:return
            kind=str(args.ProcessFailedKind)
            self.event('process_failed',kind=kind,reason=str(getattr(args,'Reason','unavailable')),exit_code=int(getattr(args,'ExitCode',0)))
            if kind in ('RenderProcessExited','BrowserProcessExited'):self.recover(kind=='BrowserProcessExited')
        def browser_exited(sender,args):
            if token!=self.token:return
            kind=str(args.BrowserProcessExitKind);self.event('browser_exited',kind=kind,closing=self.model.closing)
            if self.model.closing:self.browser_released.set()
            if not self.model.closing and kind!='Normal':self.recover(True)
        def navigating(sender,args):
            if token!=self.token:return
            authorized=self.allowed_navigation>0
            if authorized:self.allowed_navigation-=1
            else:args.Cancel=True
            self.event('navigation_start',authorized=authorized,blocked=not authorized,navigation_id=int(args.NavigationId))
        def navigated(sender,args):
            if token!=self.token or self.model.closing:return
            self.event('navigation_completed',success=bool(args.IsSuccess),navigation_id=int(args.NavigationId),status=str(args.WebErrorStatus))
        try:
            self.bind(core,'ProcessFailed',failed);self.bind(core.Environment,'BrowserProcessExited',browser_exited)
            self.bind(core,'NavigationStarting',navigating);self.bind(core,'NavigationCompleted',navigated)
        except Exception:
            self.detach()
            raise
        self.control=control
        browser=getattr(self.window.native,'browser',None)
        self.event('controller_attached',token=token,runtime_version=str(core.Environment.BrowserVersionString),
                   response_subscription=getattr(browser,SUBSCRIPTION_WITNESS,None))

    def detach(self):
        self.token+=1
        self.control=None
        self.pending_control=None
        for target,name,handler in self.handlers:
            try:getattr(target,name).__isub__(handler)
            except Exception as error:
                self.event('controller_detach_failed',binding=name,exception_type=type(error).__name__)
        self.handlers=[]

    def show(self,text,retry=False):
        from System.Windows.Forms import (AnchorStyles, AutoSizeMode, Button, DockStyle, FlatStyle,
                                         FlowDirection, FlowLayoutPanel, Label, Padding,
                                         SystemInformation, TableLayoutPanel)
        from System.Drawing import Color, Font, FontStyle, Size, SystemColors

        if self.overlay is None:
            panel = TableLayoutPanel()
            panel.Dock = DockStyle.Fill
            panel.ColumnCount = 1
            panel.RowCount = 1
            panel.AutoScroll = True
            panel.AccessibleName = 'Editor recovery'
            contrast = SystemInformation.HighContrast
            panel.BackColor = SystemColors.Window if contrast else Color.Black
            panel.ForeColor = SystemColors.WindowText if contrast else Color.FromArgb(238, 238, 238)

            card = FlowLayoutPanel()
            card.FlowDirection = FlowDirection.TopDown
            card.WrapContents = False
            card.Anchor = getattr(AnchorStyles, 'None')
            card.AutoSize = True
            card.AutoSizeMode = AutoSizeMode.GrowAndShrink
            card.Padding = Padding(24)
            card.BackColor = SystemColors.Window if contrast else Color.FromArgb(20, 20, 20)
            panel.Controls.Add(card, 0, 0)

            heading = Label()
            heading_font = Font(panel.Font.FontFamily, panel.Font.Size + 3, FontStyle.Bold)
            heading.Font = heading_font
            panel.Disposed += lambda sender, event: heading_font.Dispose()
            heading.Text = 'Editor recovery'
            heading.AutoSize = True
            heading.Margin = Padding(0, 0, 0, 12)
            label = Label()
            label.AutoSize = True
            label.MaximumSize = Size(440, 0)
            label.Margin = Padding(0, 0, 0, 16)

            button = Button()
            button.Text = 'Retry editor'
            button.AccessibleName = button.Text
            button.AutoSize = True
            button.Padding = Padding(8, 3, 8, 3)
            button.FlatStyle = FlatStyle.System if contrast else FlatStyle.Flat
            if not contrast:
                button.BackColor = Color.FromArgb(238, 238, 238)
                button.ForeColor = Color.Black
                button.FlatAppearance.BorderColor = Color.FromArgb(238, 238, 238)
            button.Click += lambda s,e: self.recover(self.last_failure_browser, manual=True)
            for control in (heading, label, button):
                card.Controls.Add(control)
            self.window.native.Controls.Add(panel)
            self.overlay = panel, label, button

        panel, label, button = self.overlay
        label.Text = text
        button.Enabled = retry
        panel.Visible = True
        panel.BringToFront()
        if retry:
            button.Focus()

    def recover(self,browser=False,manual=False):
        if self.model.closing:return
        if manual and self.model.phase=='failed':self.model.phase='ready'
        old=self.model.begin()
        if old is None:return
        now=time.monotonic();self.attempts=[t for t in self.attempts if now-t<60];self.attempts.append(now)
        self.last_failure_browser=browser
        self.show('The editor view stopped. Local project and recovery checkpoints are retained. Recovering the view…')
        self.event('recovery_begin',browser=browser,old_epoch=old,epoch=self.model.epoch)
        def work():
            try:
                self.server.NATIVE_PLAYBACK.stop();self.server.PROGRAM_PREVIEW.cancel();self.model.preserve(old)
                if len(self.attempts)>3 and not manual:raise RuntimeError('Recovery attempt budget reached')
                def reload_view():
                    if self.model.closing:return
                    try:
                        self.allowed_navigation+=1
                        if browser:
                            from webview.platforms.edgechromium import EdgeChrome
                            old_control=self.window.native.webview
                            self.detach()
                            self.window.native.Controls.Remove(old_control);old_control.Dispose();self.event('controller_disposed')
                            form=self.window.native;form.browser=EdgeChrome(form,self.window,str(self.webview_storage));form.webview=form.browser.webview
                            if form.webview.CoreWebView2 is None:self.wait_for_controller(form.webview)
                            else:self.attach()
                        else:self.control.CoreWebView2.Reload()
                        if self.timer:self.timer.cancel()
                        epoch=self.model.epoch
                        def timed_out():
                            if self.model.epoch==epoch:self.timeout()
                        self.timer=threading.Timer(20,lambda:self.dispatch(timed_out));self.timer.daemon=True;self.timer.start()
                    except Exception:self.timeout()
                self.dispatch(reload_view)
            except Exception:
                logging.exception('Recovering local editor view');self.dispatch(self.timeout)
        self.worker=threading.Thread(target=work,daemon=True);self.worker.start()

    def timeout(self):
        if self.model.closing or self.model.phase=='ready':return
        self.model.phase='failed';self.event('recovery_paused')
        self.show('The editor view could not recover. The project and recovery checkpoint are retained. Retry the view or close this window safely.',True)

    def ready(self,epoch):
        if self.model.closing:return
        self.model.ready(epoch)
        def finish_ready():
            if self.model.epoch!=epoch or self.model.phase!='ready':return
            if self.timer:self.timer.cancel();self.timer=None
            self.hide()
        self.dispatch(finish_ready)
        self.initial_ready.set()

    def hide(self):
        if self.overlay:self.overlay[0].Visible=False

    def release_view(self):
        # Called from the close worker only after save and active-job approval.
        # Keep the WinForms message pump running to receive BrowserProcessExited.
        from System import Action
        self.model.closing=True
        control=self.control or self.pending_control
        if control is None:return
        form=self.window.native
        try:
            def dispose():
                if not control.IsDisposed:
                    control.Dispose()
            form.Invoke(Action(dispose))
            self.event('webview_disposed_before_exit',browser_released=self.browser_released.wait(3))
        except Exception as error:
            self.event('webview_shutdown_failed',exception_type=type(error).__name__)

    def close(self):
        self.model.closing=True
        if self.timer:self.timer.cancel()
        try:self.journal_flush()
        except Exception:
            # A storage failure must not prevent the host's remaining worker cleanup.
            logging.exception('Draining recovery checkpoint during close')
            self.event('checkpoint_close_failed')
        finally:
            self.detach();self.event('host_close')

    def journal_flush(self):self.model.journal.flush()


class RecoveryBridge:
    def __init__(self):
        self._host=None
        self._maintenance=None

    def maintenance(self,action,discard_draft=False):
        if self._maintenance is None:
            raise RuntimeError('Editor maintenance is unavailable.')
        try:
            return self._maintenance.command(action,discard_draft is True)
        except (OSError,ValueError) as error:
            return {'error':str(error)}

    def checkpoint(self,payload):
        if self._host is None:raise RuntimeError('Editor recovery is not initialized')
        data=json.loads(payload)
        if not isinstance(data,dict):raise ValueError('Invalid recovery checkpoint')
        accepted=self._host.model.checkpoint(data)
        if accepted:self._host.journal_flush()
        return {'epoch':data.get('epoch'),'sequence':data.get('sequence'),'durable':accepted}
