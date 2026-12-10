"""Bounded, cancellable preview ranges with dependency-aware persistent caching."""
from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import worker_process
import tempfile
import threading
import time

import mastering_dsp
import mastering_settings
import preview_dependencies
import project_store
import render_engine
import timing
from programme_preview import ProgrammePreview


def _cache_path(path):
    return project_store.io_path(path)


def request_owner(value):
    if value is None:return None
    if (not isinstance(value,list) or len(value)!=2 or not isinstance(value[0],str)
            or not 1<=len(value[0])<=40 or type(value[1]) is not int or value[1]<1):
        raise ValueError('Invalid preview request owner')
    return tuple(value)


class PreviewCache:
    def __init__(self,folder,*,max_files=12,max_bytes=512*1024**2):
        self.folder=_cache_path(folder)
        self.render_folder=worker_process.render_staging_parent(folder)
        self.premix=mastering_dsp.PremixCache(worker_process.render_staging_parent(Path(folder).parent))
        self.programme_preview=ProgrammePreview()
        self.guard=threading.RLock()
        self.condition=threading.Condition(self.guard)
        self.jobs=OrderedDict()
        self.requests=OrderedDict()
        self.closed=False
        self.max_files=max_files;self.max_bytes=max_bytes
        self.protected=set()
        self.counters={'hits':0,'misses':0,'diskHits':0,'invalidated':0,'evicted':0}
        self.worker=threading.Thread(target=self._work,name='program-preview',daemon=True)
        self.worker.start()

    @staticmethod
    def _stat(path):
        try:
            s=path.stat()
            return (s.st_size,s.st_mtime_ns,s.st_ctime_ns,s.st_ino)
        except FileNotFoundError:return None

    @staticmethod
    def _digest(path):
        h=hashlib.sha256()
        with path.open('rb') as file:
            while block:=file.read(1024*1024):h.update(block)
        return h.hexdigest()

    @staticmethod
    def _owned(path):
        return len(path.stem)==64 and all(c in '0123456789abcdef' for c in path.stem)

    @staticmethod
    def _discard(path):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            return False
        return True

    def foreground_busy(self):
        with self.guard:
            return any(j['_foreground'] and j['status'] in ('queued','rendering') for j in self.jobs.values())

    def prepare(self,state,frame,width=1280,proxy_paths=None,*,foreground=False,owner=None,mode='range',frames=None):
        rate=timing.rate(state['output']['fps'])
        total=timing.frame_at(render_engine.sequence_duration(state),rate)
        if type(frame) is not int or not 0<=frame<total:raise ValueError('Seek inside the sequence')
        statistics=mode=='statistics'
        if width not in ((160,) if statistics else (640,960,1280,1920)):raise ValueError('Choose a supported preview width')
        if mode not in ('range','picture','statistics','start','continue'):raise ValueError('Unknown preview mode')
        # Fixed blocks remain readable by older clients. New transport starts at
        # the requested picture; successors start at the prior exclusive endpoint.
        picture=mode in ('picture','statistics')
        block={'range':round(rate*8),'picture':1,'statistics':1,'start':max(1,round(rate)), 'continue':max(1,round(rate*4))}[mode]
        if mode=='start' and frames is not None and mastering_settings.active(state):
            block=max(1,round(rate*4))
        if frames is not None:
            if mode not in ('start','continue') or type(frames) is not int or not 1<=frames<=block:
                raise ValueError('Requested buffer is outside its playback preparation window')
            block=frames
        first=frame//block*block if mode=='range' else frame
        last=min(first+block,total)
        if mode=='start':
            # A previously completed range may already contain the seek. Recheck
            # the full dependency projection before attaching its PCM and movie.
            with self.guard:
                options=[(j['lastFrame'],j['firstFrame'],j['id']) for j in self.jobs.values()
                         if j['status']=='ready' and not j['picture'] and j['_width']==width
                         and j['firstFrame']<=frame<j['lastFrame']<=total and self._fingerprint(j)==j.get('_fingerprint')]
            for b,a,ident in sorted(options,reverse=True):
                projected,_=preview_dependencies.project(state,a,b,width,proxy_paths)
                if projected==ident:
                    first,last=a,b
                    break
        if not picture and mastering_settings.active(state):
            mastering_dsp.check_admission(state,timing.sample_at(last,rate))
        key,snapshot=preview_dependencies.project(state,first,last,width,proxy_paths,picture=picture)
        with self.guard:
            if self.closed:raise ValueError('Preview service is closed')
            if owner:
                view,request=owner
                if request<self.requests.get(view,0):return {'id':key,'status':'cancelled'}
                self.requests[view]=request;self.requests.move_to_end(view)
                if len(self.requests)>8:self.requests.popitem(last=False)
            # Never evict a derivative that the user has explicitly linked as source.
            self.protected={_cache_path(a['path']) for a in state['assets']}
            for job in list(self.jobs.values()):
                if job['status'] not in ('queued','rendering'):continue
                if job['id']==key:continue
                owners=job['_owners']
                if owner and owners and not any(o[0]==owner[0] for o in owners):continue
                if foreground:
                    if owner:owners.difference_update([o for o in owners if o[0]==owner[0]])
                    if not owners:self._cancel(job)
                    continue
                if job['lastFrame']>total:
                    changed=True
                else:
                    expected,_=preview_dependencies.project(state,job['firstFrame'],job['lastFrame'],job['_width'],proxy_paths,picture=job['picture'])
                    changed=expected!=job['id']
                if changed:
                    if owner:owners.difference_update([o for o in owners if o[0]==owner[0]])
                    if not owners:self._cancel(job);self.counters['invalidated']+=1
            if key in self.jobs:
                job=self.jobs[key]
                if job['status']=='ready' and self._fingerprint(job)!=job.get('_fingerprint'):
                    job['status']='error';self.counters['invalidated']+=1
                if job['status'] not in ('error','cancelled'):
                    if owner:
                        owners=job['_owners']
                        owners.difference_update([o for o in owners if o[0]==owner[0]])
                        owners.add(owner)
                    job['_foreground']|=foreground
                    self.jobs.move_to_end(key);self.counters['hits']+=1
                    return self.status(key)|{'cacheHit':True}
                del self.jobs[key]
            try:
                self.folder.mkdir(parents=True,exist_ok=True)
            except OSError as error:
                raise ValueError(f'Cannot write preview cache: {error}') from error
            job={'id':key,'status':'queued','percent':0,'firstFrame':first,'lastFrame':last,
                 'start':float(first/rate),'end':float(last/rate),'fps':str(rate),
                 'cancel':threading.Event(),'process':None,'path':self.folder/(key+('.stats' if statistics else '.png' if picture else '.mp4')),
                 'statistics':statistics,
                 '_queuedAt':time.monotonic(),'timingsMs':{},
                 'picture':picture,'error':None,'_width':width,'_owners':{owner} if owner else set(),
                 '_foreground':foreground,'mastered':'_programme' in snapshot}
            if job['mastered']:
                job.update(firstSample=timing.sample_at(first,rate),lastSample=timing.sample_at(last,rate),
                           audioUrl='/preview/'+key+'.wav')
            self.jobs[key]=job
            if self._restore(job):
                self.counters['hits']+=1;self.counters['diskHits']+=1;self._prune()
                return self.status(key)|{'cacheHit':True}
            self.counters['misses']+=1
            pending=[j for j in self.jobs.values() if j['status'] in ('queued','rendering') and j is not job]
            if len(pending)>=3:
                # Bound admission without evicting another window's live demand.
                del self.jobs[key]
                raise ValueError('Preview workers are busy. Retry when a current request finishes.')
            if mode in ('start','continue') and job['mastered']:snapshot['_readAheadAudio']=True
            job['_snapshot']=snapshot
            self._prune()
            self.condition.notify_all()
            return self.status(key)|{'cacheHit':False}

    def _fingerprint(self,job):
        path=job['path']
        return self._stat(path), self._stat(path.with_suffix('.wav')) if job['mastered'] else None

    def _restore(self,job):
        path=job['path'];manifest=path.with_suffix('.json')
        try:
            stat,pcm=self._fingerprint(job)
            if not stat or stat[0]>self.max_bytes or manifest.stat().st_size>16384:return False
            data=json.loads(manifest.read_bytes())
            if data['format']!=preview_dependencies.FORMAT or data['id']!=job['id']:return False
            if data['bytes']!=stat[0] or data['sha256']!=self._digest(path):return False
            if job['mastered'] and (not pcm or pcm[0]+stat[0]>self.max_bytes or
                    data['pcmBytes']!=pcm[0] or data['pcmSha256']!=self._digest(path.with_suffix('.wav'))):return False
            job.update(status='ready',percent=100,_fingerprint=(stat,pcm))
            return True
        except (OSError,ValueError,KeyError,TypeError):return False

    def _cancel(self,job):
        job['cancel'].set();job.pop('_snapshot',None)
        process=job['process']
        if process and process.poll() is None:
            try:process.terminate()
            except OSError:pass
        job['status']='cancelled'
        self.condition.notify_all()

    def _work(self):
        while True:
            with self.condition:
                while not self.closed and not any(j['status']=='queued' for j in self.jobs.values()):self.condition.wait()
                if self.closed:return
                job=max((j for j in self.jobs.values() if j['status']=='queued'),key=lambda j:j['_foreground'])
                snapshot=job.pop('_snapshot');job['status']='rendering'
                job['timingsMs']['queue']=round((time.monotonic()-job['_queuedAt'])*1000,2)
            self._render(job,snapshot)

    def _render(self,job,state):
        with self.guard:
            if job['cancel'].is_set():return
            job['status']='rendering'
        try:
            with tempfile.TemporaryDirectory(dir=self.render_folder,prefix='range-') as directory:
                work=Path(directory);dest=work/('program'+job['path'].suffix);pcm=dest.with_suffix('.wav') if job['mastered'] else None
                if job['statistics']:
                    import hdr_render
                    from shot_statistics import summarize
                    raw=work/'frame.f32'
                    command=hdr_render.command(state,job['start'],job['end'],raw,work,'analysis')
                    self._execute(job,command,work)
                    dest.write_text(json.dumps(summarize(raw,state['output'])),encoding='utf8')
                elif job['picture']:
                    command=render_engine.segment_command(state,job['start'],job['end'],dest,work,'frame')
                    self._execute(job,command,work)
                else:render_engine.render_range(state,job['start'],job['end'],dest,work,'preview',
                                           lambda command,cwd:self._execute(job,command,cwd),
                                           lambda name:job.update(_stage=name),
                                           **({'programme':state['_programme'], 'programme_pcm':pcm,
                                               'programme_audio':(lambda a,b,out,d,r:self.programme_preview.write(
                                                   state['_programmeKey'],state['_programme'],a,b,out,d,r,
                                                   job['cancel'].is_set,self.premix)) if state.get('_readAheadAudio') else None,
                                               'cancelled':job['cancel'].is_set,'premix_cache':self.premix}
                                              if '_programme' in state else {}))
                size=dest.stat().st_size
                if size+(pcm.stat().st_size if pcm else 0)>self.max_bytes:
                    raise ValueError('Preview cache budget exceeded; choose a lower monitor resolution')
                if self.render_folder is None:
                    # The system temporary directory can be on another volume.
                    # Copy to the cache volume before the final atomic rename.
                    with tempfile.TemporaryDirectory(dir=self.folder,prefix='publish-') as staging:
                        local=Path(staging)/dest.name
                        shutil.copyfile(dest,local)
                        local_pcm=local.with_suffix('.wav') if pcm else None
                        if pcm:shutil.copyfile(pcm,local_pcm)
                        self._publish(job,local,size,local_pcm)
                else:
                    self._publish(job,dest,size,pcm)
        except mastering_dsp.AdmissionError as error:
            with self.guard:
                if not job['cancel'].is_set():job.update(error.response(),status='error')
                self.condition.notify_all()
        except Exception as error:
            with self.guard:
                if not job['cancel'].is_set():job.update(status='error',error=str(error))
                self.condition.notify_all()

    def _publish(self,job,dest,size,pcm=None):
        path=job['path'];manifest=path.with_suffix('.json');audio=path.with_suffix('.wav')
        metadata={'format':preview_dependencies.FORMAT,'id':job['id'],
                  'bytes':size,'sha256':self._digest(dest)}
        if pcm:
            metadata.update(pcmBytes=pcm.stat().st_size,pcmSha256=self._digest(pcm))
        with self.guard:
            if job['cancel'].is_set():return
            if path in self.protected or manifest in self.protected or (pcm and audio in self.protected):
                raise ValueError('Preview cache destination is linked as a source')
            # The movie is the last file published. A failed sidecar write
            # cannot leave a new movie behind, and readers validate both files.
            project_store.atomic_write(manifest,json.dumps(metadata).encode())
            try:
                if pcm:os.replace(pcm,audio)
                os.replace(dest,path)
            except OSError:
                self._discard(manifest)
                if pcm:self._discard(audio)
                raise
            job.update(status='ready',percent=100,_fingerprint=self._fingerprint(job))
            self._prune()
            self.condition.notify_all()

    def _execute(self,job,command,cwd):
        begin=time.monotonic()
        offset,weight={'video':(0,85),'audio':(85,10),'segment-mux':(95,4)}.get(job.get('_stage'),(0,85))
        command=[command[0],'-progress','pipe:1',*command[1:]]
        with tempfile.TemporaryFile() as errors:
            with self.guard:
                if job['cancel'].is_set():raise RuntimeError('Preview cancelled')
                process=worker_process.popen(command,cwd=cwd,stdout=subprocess.PIPE,stderr=errors,
                                             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                job['process']=process
            try:
                for line in process.stdout:
                    if line.startswith(b'out_time_us='):
                        try:seconds=int(line.split(b'=')[1])/1e6
                        except ValueError:continue
                        percent=offset+weight*seconds/(job['end']-job['start'])
                        with self.guard:job['percent']=max(job['percent'],min(99,round(percent)))
                result=process.wait()
                if job['cancel'].is_set():raise RuntimeError('Preview cancelled')
                if result:
                    errors.seek(0,2);errors.seek(max(0,errors.tell()-1600))
                    raise RuntimeError(errors.read().decode(errors='replace'))
            finally:
                if process.poll() is None:process.kill();process.wait()
                process.stdout.close()
                with self.guard:
                    job['process']=None
                    stage=job.get('_stage','picture' if job['picture'] else 'render')
                    job['timingsMs'][stage]=round(job['timingsMs'].get(stage,0)+(time.monotonic()-begin)*1000,2)

    def _prune(self):
        try:entries=list(self.folder.iterdir())
        except OSError:entries=[]
        files={}
        for path in entries:
            if path.suffix not in ('.mp4','.png','.stats') or not self._owned(path) or path in self.protected:continue
            try:files[path]=path.stat()
            except OSError:continue
        sizes={path:info.st_size for path,info in files.items()}
        for path in files:
            audio=self._stat(path.with_suffix('.wav'))
            if audio:sizes[path]+=audio[0]
        total=sum(sizes.values())
        order={j['path']:n for n,j in enumerate(self.jobs.values())}
        # Previous-session files precede the current in-memory LRU.
        for path in sorted(files,key=lambda p:(p in order,order.get(p,0),files[p].st_mtime_ns)):
            if len(files)<=self.max_files and total<=self.max_bytes:break
            if not self._discard(path):continue
            for sidecar in (path.with_suffix('.json'),path.with_suffix('.wav')):
                if sidecar not in self.protected:self._discard(sidecar)
            total-=sizes.pop(path)
            files.pop(path)
            old=self.jobs.get(path.stem)
            if old and old['status'] not in ('queued','rendering'):self.jobs.pop(path.stem,None)
            self.counters['evicted']+=1
        for path in entries:
            if path.suffix not in ('.json','.wav') or not self._owned(path) or path in self.protected:continue
            try:orphan=not any(path.with_suffix(s).exists() for s in ('.mp4','.png','.stats'))
            except OSError:continue
            if orphan:self._discard(path)
        for key,job in list(self.jobs.items()):
            if len(self.jobs)<=self.max_files+4:break
            if job['status'] not in ('queued','rendering','ready'):del self.jobs[key]

    def status(self,key,*,wait=False):
        with self.condition:
            job=self.jobs.get(key)
            if not job:raise ValueError('Preview range expired')
            if wait:self.condition.wait_for(lambda:job['status'] not in ('queued','rendering'),.15)
            return {k:v for k,v in job.items() if k not in ('cancel','process','path') and not k.startswith('_')}|{'url':'/preview/'+job['path'].name}

    def metrics(self):
        with self.guard:return dict(self.counters)

    def path(self,key,*,pcm=False):
        with self.guard:
            job=self.jobs.get(key)
            if not job or job['status']!='ready' or (pcm and not job['mastered']):raise ValueError('Preview range is not ready')
            self.jobs.move_to_end(key)
            return job['path'].with_suffix('.wav') if pcm else job['path']

    def cancel(self,key=None,owner=None):
        with self.guard:
            if key is not None:
                job=self.jobs.get(key)
                if job and owner and owner in job['_owners'] and job['status'] in ('queued','rendering'):
                    job['_owners'].discard(owner)
                    if not job['_owners']:self._cancel(job)
                return
            for job in self.jobs.values():
                if job['status'] in ('queued','rendering'):self._cancel(job)

    def close(self):
        with self.guard:
            self.closed=True
            for job in self.jobs.values():
                if job['status'] in ('queued','rendering'):self._cancel(job)
            self.condition.notify_all()
        self.worker.join()
        self.programme_preview.blocks.clear()
        self.premix.close()
