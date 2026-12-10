let renderedTarget=0,renderedDemandBlock=null;
let renderedEpoch=0,renderedRequest=0,renderedCurrent=null,renderedNext=null,renderedLoading=false;
let renderedPrefetchRefusal=null,renderedPrefetch=null,renderedForeground=null;
let renderedSound=null,renderedScrubbing=false;
let renderedView=null,renderedOrder=0;
let pausedDemand=null;
// A JS division and the server's rational conversion can land one ULP apart at a cut.
function programmeFrame(at){
  const coordinate=at*sequenceRate(),nearest=Math.round(coordinate);
  return Math.abs(coordinate-nearest)<=4*Number.EPSILON*Math.max(1,Math.abs(coordinate))
    ?nearest:Math.floor(coordinate);
}
function programmeContains(item,at){
  const frame=programmeFrame(at);
  return item&&frame>=(item.firstFrame??frameIndex(item.start))&&frame<(item.lastFrame??frameIndex(item.end));
}
function programmeBlock(frame){return frame;}
function programmeDuration(){return frameIndex(duration())/sequenceRate();}
function renderedOperation(){
  renderedView??=crypto.randomUUID();
  return {owner:[renderedView,++renderedOrder],controller:new AbortController(),id:null};
}
function cancelRenderedOperation(operation){
  if(!operation)return;
  operation.controller.abort();
  if(operation.id)void request('preview/cancel','POST',{id:operation.id,owner:operation.owner}).catch(()=>{});
}
let automaticComposited=false;
function chooseAutomaticComposited(){
  if(renderedEnabled())return;
  $('playbackEngine').value='rendered';
  automaticComposited=true;
}
function renderedEnabled(){return $('playbackEngine')?.value==='rendered';}
function connectProgram(item){
  if(!item.pcm)mixSource(item.media,{},1);
}
function playProgramAudio(item,at){
  if(!item.pcm)return;
  if(!mixer||mixer.state!=='running')throw Error('The programme audio device is unavailable');
  renderedSound??=new ProgrammeAudioTransport(mixer,bus);
  if(!renderedSound.contains(item))renderedSound.start(item,at);
  if(renderedNext?.pcm&&!renderedSound.contains(renderedNext))renderedSound.append(renderedNext);
}
function releaseProgram(item){
  if(!item||item.released)return;
  item.released=true;
  item.pcm=null;
  const media=item.media;
  media.onended=media.onloadeddata=media.onerror=null;
  media.pause();releaseStrip(media);media.removeAttribute('src');media.load();media.remove();
}
function invalidateRendered(){
  clearPausedPicture();
  cancelRenderedOperation(renderedForeground);cancelRenderedOperation(renderedPrefetch);
  renderedEpoch++;renderedRequest++;renderedLoading=false;renderedPrefetchRefusal=null;renderedPrefetch=renderedForeground=null;
  renderedScrubbing=false;
  pauseRendered();
  releaseProgram(renderedCurrent);releaseProgram(renderedNext);renderedCurrent=renderedNext=null;
  if(renderedEnabled()&&duration())setProgramStatus('preparing','Preparing Composited preview…');
}
function renderedClock(){
  if(renderedSound)return renderedSound.position(playhead);
  const item=renderedCurrent;
  if(!programmeContains(item,playhead)||item.media.seeking)return playhead;
  return Math.min(item.end,item.start+item.media.currentTime);
}
function pauseRendered(at=null){
  const resume=at!==null&&renderedSound?renderedSound.position(at,true):null;
  renderedSound?.stop();renderedSound=null;
  renderedCurrent?.media.pause();
  return resume;
}
function refreshPausedRevision(){
  const demand=pausedDemand;
  if(!demand||demand.revision===modified||isPlaying)return;
  // Redraw may run before save increments the project revision. Re-admit the
  // latest picture once the synchronous edit finishes, including Undo/Redo.
  queueMicrotask(()=>{
    if(pausedDemand===demand&&state===demand.project&&demand.revision!==modified&&
       !isPlaying&&renderedEnabled())syncPreview(true);
  });
}
function clearPausedPicture(){
  if(!pausedDemand)return;
  const demand=pausedDemand;pausedDemand=null;
  clearTimeout(demand.timer);cancelRenderedOperation(demand.operation);
  const image=$('pausedProgramImage');image.hidden=true;image.removeAttribute('src');
}
function previewContext(){
  return state?.projectId?{projectId:state.projectId,epoch:recoveryEpoch,revision:modified}:{};
}
async function pictureRequest(frame,width,proxies,operation,current,audition=null){
  await Promise.resolve();
  if(modified>persisted)await flushSave();
  if(!current())return null;
  const signal=operation.controller.signal;
  let info=await request('preview','POST',{...previewContext(),frame,width,proxies,mode:'picture',foreground:true,owner:operation.owner,...(audition?{audition}:{})});
  operation.id=info.id;
  if(!current()){cancelRenderedOperation(operation);return null;}
  while(['rendering','queued'].includes(info.status)){
    info=await request('preview/status?id='+info.id+'&wait=1','GET',null,signal);
    if(!current())return null;
  }
  if(info.status!=='ready')throw responseError(info,'Picture unavailable');
  const image=new Image(),abort=()=>image.removeAttribute('src');
  signal.addEventListener('abort',abort,{once:true});
  try{image.src=info.url;await image.decode();image.renderMs=info.timingsMs?.picture;return current()?image:null;}
  finally{signal.removeEventListener('abort',abort);}
}
function demandPausedPicture(frame){
  const width=Number($('programResolution').value),project=state,revision=modified;
  if(pausedDemand?.frame===frame&&pausedDemand.width===width&&pausedDemand.project===project&&
      pausedDemand.revision===revision&&pausedDemand.proxies===useProxies)return;
  clearPausedPicture();
  const demand={frame,width,project,revision,proxies:useProxies,operation:renderedOperation()};
  pausedDemand=demand;
  const current=()=>pausedDemand===demand&&state===project&&modified===revision&&!isPlaying&&renderedEnabled();
  setProgramStatus('preparing','Preparing current picture…');
  demand.timer=setTimeout(async()=>{
    try{
      const picture=await pictureRequest(frame,width,demand.proxies,demand.operation,current);
      if(!picture||!current())return;
      const image=$('pausedProgramImage');image.src=picture.src;image.hidden=false;
      demand.ready=true;demand.renderMs=picture.renderMs;
      setProgramStatus('picture','Current picture · '+picture.naturalHeight+'p'+(state.output.color?' · SDR monitor':'')+' · Play to prepare playback');
    }catch(error){if(current())setProgramStatus('failed',error.message);}
  },35);
}
async function fetchProgrammePCM(item,signal){
  const {audioUrl,firstSample,lastSample}=item;
  if(!audioUrl||!Number.isInteger(firstSample)||!Number.isInteger(lastSample)||lastSample<=firstSample)
    throw Error('Programme PCM range is missing');
  const response=await fetch(audioUrl,{signal});
  if(!response.ok)throw Error('Cannot load original programme audio');
  const bytes=await response.arrayBuffer();signal.throwIfAborted();
  item.pcm=programmeAudioBuffer(bytes,lastSample-firstSample);
}
async function fetchProgram(at,epoch,operation,serial=null){
  const foreground=serial!==null,{signal}=operation.controller;
  const project=state;
  const superseded=()=>signal.aborted||state!==project||!renderedEnabled()||epoch!==renderedEpoch||(foreground&&serial!==renderedRequest);
  // Let a synchronous edit finish registering its save before freezing the range.
  await Promise.resolve();
  if(modified>persisted)await flushSave();
  if(superseded())throw Error('Preview superseded');
  const frame=Math.min(programmeFrame(at),Math.max(0,frameIndex(duration())-1));
  // Receive the admission receipt even if the request was superseded while posting.
  const mastered=typeof hasMastering==='function'&&hasMastering();
  const rate=sequenceRate(),upper=Math.round(rate*(foreground&&!mastered?1:4));
  let frames=upper;
  if(!mastered&&foreground&&pausedDemand?.renderMs>0){
    // One compressed picture includes worker startup. It supplies a conservative
    // first estimate until a real movie has measured all of its render stages.
    frames=Math.min(upper,Math.max(8,Math.floor(1200/pausedDemand.renderMs)));
  }else if(!mastered&&!foreground&&renderedCurrent?.timingsMs){
    const item=renderedCurrent,t=item.timingsMs;
    const ms=(t.video||0)+(t.audio||0)+(t['segment-mux']||0);
    if(ms>0){
      const coverage=Math.max(0,item.end-playhead);
      frames=Math.min(upper,Math.max(Math.round(rate*.5),Math.floor(.75*coverage*1000*(item.lastFrame-item.firstFrame)/ms)));
    }
  }
  let info=await request('preview','POST',{...previewContext(),frame,width:Number($('programResolution').value),proxies:useProxies,foreground,owner:operation.owner,frames,mode:foreground?'start':'continue'});
  operation.id=info.id;
  if(superseded()){cancelRenderedOperation(operation);throw Error('Preview superseded');}
  while(['queued','rendering'].includes(info.status)){
    if(superseded())throw Error('Preview superseded');
    if(foreground)setProgramStatus('rendering','Compositing '+Math.floor(info.percent/10)*10+'%');
    info=await request('preview/status?id='+info.id+'&wait=1','GET',null,signal);
  }
  if(superseded())throw Error('Preview superseded');
  if(info.status!=='ready')throw responseError(info,'Preview cancelled');
  if(foreground)setProgramStatus('preparing','Preparing Composited picture…');
  const media=document.createElement('video');media.className='rendered-program';
  media.playsInline=true;media.preload='auto';media.hidden=true;
  const item={...info,media};
  if(info.mastered)media.muted=true;
  $('previewStage').append(media);
  let rejectLoad;
  const loaded=new Promise((resolve,reject)=>{
    media.onloadeddata=resolve;media.onerror=()=>reject(Error('Cannot decode program preview'));
    rejectLoad=()=>reject(Error('Preview superseded'));
    signal.addEventListener('abort',rejectLoad,{once:true});
  });
  try{
    media.src=info.url;
    await Promise.all([loaded,info.mastered?fetchProgrammePCM(item,signal):null]);
    if(superseded())throw Error('Preview superseded');
    return item;
  }catch(error){releaseProgram(item);throw error;}
  finally{
    signal.removeEventListener('abort',rejectLoad);
    media.onloadeddata=media.onerror=null;
  }
}
function showRenderedProgram(item){
  clearPausedPicture();
  item.media.hidden=false;
  setProgramStatus('ready','Composited · '+item.media.videoHeight+'p'+(typeof hasMastering==='function'&&hasMastering()?' · Mastered programme':'')+(hdrMonitorSource&&!state.output.color?' · SDR monitor':'')+(state.output.color?' · SDR tone-mapped monitor'+(state.output.color.output==='hdr10'?' · export remains HDR10 PQ':''):''));
}
async function loadProgram(at){
  if(renderedLoading)return;
  renderedTarget=at;renderedDemandBlock=programmeBlock(programmeFrame(at));
  const project=state,epoch=renderedEpoch,serial=++renderedRequest;
  const current=()=>state===project&&epoch===renderedEpoch&&serial===renderedRequest&&renderedEnabled();
  renderedLoading=true;
  if(renderedCurrent){
    renderedCurrent.media.pause();renderedCurrent.media.hidden=true;
  }
  setProgramStatus('preparing','Preparing Composited preview…');
  try{
    let item;
    if(renderedPrefetch?.block===renderedDemandBlock)await renderedPrefetch.ready;
    if(!current())return;
    if(renderedPrefetchRefusal?.frame===programmeFrame(at)){
      const {error}=renderedPrefetchRefusal;
      renderedPrefetchRefusal=null;
      throw error;
    }
    if(programmeContains(renderedNext,at)){item=renderedNext;renderedNext=null;}
    else {
      const operation=renderedOperation();renderedForeground=operation;
      try{item=await fetchProgram(at,epoch,operation,serial);}
      finally{if(renderedForeground===operation)renderedForeground=null;}
    }
    if(!current()){releaseProgram(item);return;}
    const target=Math.min(renderedTarget,Math.max(0,programmeDuration()-1/sequenceRate()));
    if(!programmeContains(item,target)){
      releaseProgram(item);renderedLoading=false;return loadProgram(target);
    }
    releaseProgram(renderedCurrent);renderedCurrent=item;
    if(renderedNext&&!programmeContains(renderedNext,item.end)){releaseProgram(renderedNext);renderedNext=null;}
    const offset=Math.max(0,target-item.start);
    if(Math.abs(item.media.currentTime-offset)>1/48000)item.media.currentTime=offset;
    if(!item.pcm)item.media.onended=()=>{
      if(!isPlaying||renderedCurrent!==item)return;
      playhead=Math.min(item.end,programmeDuration());positionPlayhead();
      if((item.lastFrame??programmeFrame(item.end))>=frameIndex(duration()))stopPlayback();else void loadProgram(playhead);
    };
    connectProgram(item);
    showRenderedProgram(item);
    if(isPlaying&&!renderedScrubbing){
      playProgramAudio(item,target);
      await item.media.play().catch(error=>{if(error.name!=='AbortError')throw error;});
    }
  }catch(error){
    if(current()){
      if(renderedCurrent)renderedCurrent.media.hidden=true;
      setProgramStatus(error.code==='mastering_admission'?'unsupported':'failed',error.message);
      toast(error.message,true);stopPlayback({previewFailure:true});
    }
  }finally{if(serial===renderedRequest)renderedLoading=false;}
}

function renderedPreview(force,scrubbing=false){
  if(!renderedEnabled())return false;
  $('previewLayers').hidden=true;
  const at=Math.min(playhead,Math.max(0,programmeDuration()-1/sequenceRate()));
  if(force){
    renderedScrubbing=scrubbing&&hasMastering();
    renderedTarget=at;referenceChanged();
    const block=programmeBlock(programmeFrame(at));
    if(renderedPrefetch&&renderedPrefetch.block!==block&&!programmeContains(renderedCurrent,at)){
      cancelRenderedOperation(renderedPrefetch);renderedPrefetch=null;renderedPrefetchRefusal=null;
    }
    if(renderedLoading&&renderedDemandBlock!==block){
      // A newer seek owns adoption. It may immediately use the displayed or cached range.
      renderedRequest++;renderedLoading=false;cancelRenderedOperation(renderedForeground);renderedForeground=null;
    }
  }
  if(!duration())return true;
  const item=renderedCurrent;
  if(!programmeContains(item,at)){
    item?.media.pause();
    if(item)item.media.hidden=true;
    if(!isPlaying){
      demandPausedPicture(programmeFrame(at));return true;
    }
    if(pausedDemand&&(!pausedDemand.ready||pausedDemand.frame!==programmeFrame(at)))clearPausedPicture();
    if(!renderedLoading)void loadProgram(playhead);
    return true;
  }
  connectProgram(item);
  const playing=isPlaying&&!renderedScrubbing;
  if(item.pcm){
    // Audio determines the sequence position. Correct muted picture drift
    // without interrupting the already-scheduled sample ranges.
    if(playing&&!renderedLoading){
      try{playProgramAudio(item,at);}
      catch(error){setProgramStatus('failed',error.message);toast(error.message,true);stopPlayback();return true;}
      if(force||!item.media.ended)syncMediaTime(item.media,at-item.start,1,force);
    }else if(force)item.media.currentTime=at-item.start;
  }else if(force&&Math.abs(item.media.currentTime-(at-item.start))>.001)item.media.currentTime=at-item.start;
  if(item.media.hidden&&!renderedLoading)showRenderedProgram(item);
  if(playing&&item.media.paused&&!renderedLoading&&!item.media.ended)void item.media.play().catch(e=>{
    if(e.name!=='AbortError'&&item===renderedCurrent&&isPlaying)toast(e.message,true);
  });
  if(!playing)item.media.pause();
  const frame=item.lastFrame??programmeFrame(item.end);
  if(playing&&!renderedNext&&!renderedPrefetch&&frame<frameIndex(duration())&&renderedPrefetchRefusal?.frame!==frame){
    const epoch=renderedEpoch,project=state;
    const operation=renderedOperation();
    operation.block=programmeBlock(frame);
    operation.ready=fetchProgram(item.end,epoch,operation).then(next=>{
      if(renderedPrefetch===operation&&project===state&&epoch===renderedEpoch&&renderedCurrent===item){
        renderedNext=next;
        if(isPlaying&&next.pcm)renderedSound?.append(next);
      }else releaseProgram(next);
    }).catch(error=>{
      if(operation.controller.signal.aborted||project!==state||epoch!==renderedEpoch||!renderedEnabled())return;
      if(error.code==='mastering_admission')renderedPrefetchRefusal={frame,error};
      else toast(error.message,true);
    }).finally(()=>{if(renderedPrefetch===operation)renderedPrefetch=null;});
    renderedPrefetch=operation;
  }
  return true;
}
function setupRenderedPreview(){
  const change=()=>{
    nativeQualityOptions();stopPlayback();nativeState.blocked=false;nativeState.masteringRefusal=null;if(!nativeSelected())void nativeStop();
    refreshPlayers();
  };
  $('playbackEngine').onchange=()=>{
    automaticComposited=false;
    change();
  };
  $('programResolution').onchange=change;
}
