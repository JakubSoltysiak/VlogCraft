let renderedTarget=0,renderedDemandBlock=null;
let renderedEpoch=0,renderedRequest=0,renderedCurrent=null,renderedNext=null,renderedLoading=false;
let renderedPrefetchRefusal=null,renderedPrefetch=null;
let renderedSound=null,renderedScrubbing=false;
const renderedDecoders=new Map();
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
  item.audioAbort?.abort();item.pcm=null;
  const media=item.media;
  media.onended=media.onloadeddata=media.onerror=null;
  media.pause();releaseStrip(media);media.removeAttribute('src');media.load();media.remove();
}
function cancelRenderedDecode(foregroundOnly){
  for(const [item,{foreground,cancel}] of renderedDecoders){
    if(foregroundOnly&&!foreground)continue;
    renderedDecoders.delete(item);releaseProgram(item);cancel();
  }
}
function invalidateRendered(){
  renderedEpoch++;renderedRequest++;renderedLoading=false;renderedPrefetchRefusal=null;renderedPrefetch=null;
  renderedScrubbing=false;
  pauseRendered();
  cancelRenderedDecode(false);
  releaseProgram(renderedCurrent);releaseProgram(renderedNext);renderedCurrent=renderedNext=null;
  if(renderedEnabled()&&duration())setProgramStatus('preparing','Preparing Composited preview…');
}
function renderedClock(){
  if(renderedSound)return renderedSound.position(playhead);
  const item=renderedCurrent;
  if(!programmeContains(item,playhead)||item.media.seeking)return playhead;
  return Math.min(item.end,item.start+item.media.currentTime);
}
function pauseRendered(){
  renderedSound?.stop();renderedSound=null;
  renderedCurrent?.media.pause();
}
async function fetchProgrammePCM(item){
  const {audioUrl,firstSample,lastSample}=item;
  if(!audioUrl||!Number.isInteger(firstSample)||!Number.isInteger(lastSample)||lastSample<=firstSample)
    throw Error('Programme PCM range is missing');
  const response=await fetch(audioUrl,{signal:item.audioAbort.signal});
  if(!response.ok)throw Error('Cannot load original programme audio');
  item.pcm=programmeAudioBuffer(await response.arrayBuffer(),lastSample-firstSample);
}
async function fetchProgram(at,epoch,serial=null){
  const foreground=serial!==null;
  const project=state;
  const superseded=()=>state!==project||!renderedEnabled()||epoch!==renderedEpoch||(foreground&&serial!==renderedRequest);
  // Let a synchronous edit finish registering its save before freezing the range.
  await Promise.resolve();
  if(modified>persisted)await flushSave();
  if(superseded())throw Error('Preview superseded');
  const frame=Math.min(programmeFrame(at),Math.max(0,frameIndex(duration())-1));
  let info=await request('preview','POST',{frame,width:Number($('programResolution').value),proxies:useProxies,foreground});
  while(['queued','rendering'].includes(info.status)){
    if(superseded())throw Error('Preview superseded');
    if(foreground)setProgramStatus('rendering','Compositing '+Math.floor(info.percent/10)*10+'%');
    await new Promise(resolve=>setTimeout(resolve,160));
    info=await request('preview/status?id='+info.id);
  }
  if(superseded())throw Error('Preview superseded');
  if(info.status!=='ready')throw responseError(info,'Preview cancelled');
  if(foreground)setProgramStatus('preparing','Preparing Composited picture…');
  const media=document.createElement('video');media.className='rendered-program';
  media.playsInline=true;media.preload='auto';media.hidden=true;
  const item={...info,media};
  if(info.mastered){media.muted=true;item.audioAbort=new AbortController();}
  $('previewStage').append(media);
  const loaded=new Promise((resolve,reject)=>{
    media.onloadeddata=resolve;media.onerror=()=>reject(Error('Cannot decode program preview'));
    renderedDecoders.set(item,{foreground,cancel:()=>reject(Error('Preview superseded'))});
  });
  try{
    media.src=info.url;
    await Promise.all([loaded,info.mastered?fetchProgrammePCM(item):null]);
    if(superseded())throw Error('Preview superseded');
    return item;
  }catch(error){releaseProgram(item);throw error;}
  finally{
    renderedDecoders.delete(item);
    media.onloadeddata=media.onerror=null;
  }
}
function showRenderedProgram(item){
  item.media.hidden=false;
  setProgramStatus('ready','Composited · '+item.media.videoHeight+'p'+(typeof hasMastering==='function'&&hasMastering()?' · Mastered programme':'')+(hdrMonitorSource&&!state.output.color?' · SDR monitor':'')+(state.output.color?' · SDR tone-mapped monitor'+(state.output.color.output==='hdr10'?' · export remains HDR10 PQ':''):''));
}
async function loadProgram(at){
  if(renderedLoading)return;
  renderedTarget=at;renderedDemandBlock=Math.floor(programmeFrame(at)/Math.round(sequenceRate()*8));
  const project=state,epoch=renderedEpoch,serial=++renderedRequest;
  const current=()=>state===project&&epoch===renderedEpoch&&serial===renderedRequest&&renderedEnabled();
  renderedLoading=true;
  if(renderedCurrent){
    renderedCurrent.media.pause();renderedCurrent.media.hidden=true;
  }
  setProgramStatus('preparing','Preparing Composited preview…');
  try{
    let item;
    if(renderedPrefetch?.frame===programmeFrame(at))await renderedPrefetch.ready;
    if(!current())return;
    if(renderedPrefetchRefusal?.frame===programmeFrame(at)){
      const {error}=renderedPrefetchRefusal;
      renderedPrefetchRefusal=null;
      throw error;
    }
    if(programmeContains(renderedNext,at)){item=renderedNext;renderedNext=null;}
    else item=await fetchProgram(at,epoch,serial);
    if(!current()){releaseProgram(item);return;}
    const target=Math.min(renderedTarget,Math.max(0,duration()-1/sequenceRate()));
    if(!programmeContains(item,target)){
      releaseProgram(item);renderedLoading=false;return loadProgram(target);
    }
    releaseProgram(renderedCurrent);renderedCurrent=item;
    if(renderedNext&&!programmeContains(renderedNext,item.end)){releaseProgram(renderedNext);renderedNext=null;}
    const offset=Math.max(0,target-item.start);
    if(Math.abs(item.media.currentTime-offset)>1/48000)item.media.currentTime=offset;
    if(!item.pcm)item.media.onended=()=>{
      if(!isPlaying)return;
      playhead=Math.min(item.end,duration());positionPlayhead();
      if(playhead>=duration()-1e-6)stopPlayback();else void loadProgram(playhead);
    };
    connectProgram(item);
    showRenderedProgram(item);
    if(isPlaying&&!renderedScrubbing){playProgramAudio(item,target);await item.media.play();}
  }catch(error){
    if(current()){
      if(renderedCurrent)renderedCurrent.media.hidden=true;
      setProgramStatus(error.code==='mastering_admission'?'unsupported':'failed',error.message);
      toast(error.message,true);stopPlayback();
    }
  }finally{if(serial===renderedRequest)renderedLoading=false;}
}

function renderedPreview(force,scrubbing=false){
  if(!renderedEnabled())return false;
  $('previewLayers').hidden=true;
  const at=Math.min(playhead,Math.max(0,duration()-1/sequenceRate()));
  if(force){
    renderedScrubbing=scrubbing&&hasMastering();
    renderedTarget=at;referenceChanged();
    const block=Math.floor(programmeFrame(at)/Math.round(sequenceRate()*8));
    if(renderedLoading&&renderedDemandBlock!==block){
      // A newer seek owns adoption. It may immediately use the displayed or cached range.
      renderedRequest++;renderedLoading=false;cancelRenderedDecode(true);
    }
  }
  if(!duration())return true;
  const item=renderedCurrent;
  if(!programmeContains(item,at)){
    item?.media.pause();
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
  if(playing&&item.media.paused&&!renderedLoading&&!item.media.ended)void item.media.play().catch(e=>toast(e.message,true));
  if(!playing)item.media.pause();
  if(playing&&!renderedNext&&!renderedPrefetch&&item.end<duration()-1e-6&&renderedPrefetchRefusal?.frame!==programmeFrame(item.end)){
    const epoch=renderedEpoch,project=state,frame=programmeFrame(item.end);
    const ready=fetchProgram(item.end,epoch).then(next=>{
      if(project===state&&epoch===renderedEpoch&&renderedCurrent===item){
        renderedNext=next;
        if(isPlaying&&next.pcm)renderedSound?.append(next);
      }else releaseProgram(next);
    }).catch(error=>{
      if(project!==state||epoch!==renderedEpoch||!renderedEnabled())return;
      if(error.code==='mastering_admission')renderedPrefetchRefusal={frame,error};
      else toast(error.message,true);
    }).finally(()=>{if(renderedPrefetch?.ready===ready)renderedPrefetch=null;});
    renderedPrefetch={frame,ready};
  }
  return true;
}
function setupRenderedPreview(){
  const change=()=>{
    nativeQualityOptions();stopPlayback();nativeState.blocked=false;nativeState.masteringRefusal=null;if(!nativeSelected())void nativeStop();
    refreshPlayers();
    if(!renderedEnabled())void request('preview/cancel','POST',{}).catch(e=>toast(e.message,true));
  };
  $('playbackEngine').onchange=()=>{
    automaticComposited=false;
    change();
  };
  $('programResolution').onchange=change;
}
