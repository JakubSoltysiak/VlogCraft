let renderedTarget=0,renderedDemandBlock=null;
let renderedEpoch=0,renderedRequest=0,renderedCurrent=null,renderedNext=null,renderedLoading=false;
let renderedPrefetchRefusal=null,renderedPrefetch=null;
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
  if(!item.mastered){mixSource(item.media,{},1);return;}
  if(!mixer||strips.has(item.media))return;
  const source=mixer.createMediaElementSource(item.media);
  source.connect(bus);
  strips.set(item.media,{source});
}
function releaseProgram(item){
  if(!item)return;
  item.media.onended=null;item.media.pause();releaseStrip(item.media);item.media.removeAttribute('src');item.media.load();item.media.remove();
}
function invalidateRendered(){
  renderedEpoch++;renderedRequest++;renderedLoading=false;renderedPrefetchRefusal=null;renderedPrefetch=null;
  releaseProgram(renderedCurrent);releaseProgram(renderedNext);renderedCurrent=renderedNext=null;
}
function renderedClock(){
  const item=renderedCurrent;
  if(!programmeContains(item,playhead)||item.media.seeking)return playhead;
  return Math.min(item.end,item.start+item.media.currentTime);
}
function pauseRendered(){renderedCurrent?.media.pause();}
async function fetchProgram(at,epoch,serial=null){
  const foreground=serial!==null;
  const superseded=()=>epoch!==renderedEpoch||(foreground&&serial!==renderedRequest);
  // Let a synchronous edit finish registering its save before freezing the range.
  await Promise.resolve();
  if(modified>persisted)await flushSave();
  if(superseded())throw Error('Preview superseded');
  const frame=Math.min(programmeFrame(at),Math.max(0,frameIndex(duration())-1));
  let info=await request('preview','POST',{frame,width:Number($('programResolution').value),proxies:useProxies,foreground});
  while(['queued','rendering'].includes(info.status)){
    if(superseded())throw Error('Preview superseded');
    $('programPreviewStatus').textContent='Compositing '+info.percent+'%';
    await new Promise(resolve=>setTimeout(resolve,160));
    info=await request('preview/status?id='+info.id);
  }
  if(info.status!=='ready')throw responseError(info,'Preview cancelled');
  if(superseded())throw Error('Preview superseded');
  const media=document.createElement('video');media.className='rendered-program';
  media.playsInline=true;media.preload='auto';media.hidden=true;
  $('previewStage').append(media);
  const loaded=new Promise((resolve,reject)=>{media.onloadeddata=resolve;media.onerror=()=>reject(Error('Cannot decode program preview'));});
  media.src=info.url;
  try{await loaded;}catch(error){releaseProgram({media});throw error;}
  if(superseded()){releaseProgram({media});throw Error('Preview superseded');}
  return {...info,media};
}
async function loadProgram(at){
  if(renderedLoading)return;
  renderedTarget=at;renderedDemandBlock=Math.floor(programmeFrame(at)/Math.round(sequenceRate()*8));
  const epoch=renderedEpoch,serial=++renderedRequest;
  renderedLoading=true;$('programPreviewStatus').hidden=false;
  try{
    let item;
    if(renderedPrefetch?.frame===programmeFrame(at))await renderedPrefetch.ready;
    if(epoch!==renderedEpoch||serial!==renderedRequest)return;
    if(renderedPrefetchRefusal?.frame===programmeFrame(at)){
      const {error}=renderedPrefetchRefusal;
      renderedPrefetchRefusal=null;
      throw error;
    }
    if(programmeContains(renderedNext,at)){item=renderedNext;renderedNext=null;}
    else item=await fetchProgram(at,epoch,serial);
    if(serial!==renderedRequest||!renderedEnabled()){releaseProgram(item);return;}
    const target=Math.min(renderedTarget,Math.max(0,duration()-1/sequenceRate()));
    if(!programmeContains(item,target)){
      releaseProgram(item);renderedLoading=false;return loadProgram(target);
    }
    releaseProgram(renderedCurrent);renderedCurrent=item;
    if(renderedNext&&!programmeContains(renderedNext,item.end)){releaseProgram(renderedNext);renderedNext=null;}
    const offset=Math.max(0,target-item.start);
    if(Math.abs(item.media.currentTime-offset)>1/48000)item.media.currentTime=offset;
    item.media.hidden=false;
    item.media.onended=()=>{
      if(!isPlaying)return;
      playhead=Math.min(item.end,duration());positionPlayhead();
      if(playhead>=duration()-1e-6)stopPlayback();else void loadProgram(playhead);
    };
    connectProgram(item);
    $('programPreviewStatus').textContent='Composited · '+item.media.videoHeight+'p'+(typeof hasMastering==='function'&&hasMastering()?' · Mastered programme':'')+(hdrMonitorSource&&!state.output.color?' · SDR monitor':'')+(state.output.color?' · SDR tone-mapped monitor'+(state.output.color.output==='hdr10'?' · export remains HDR10 PQ':''):'');
    if(isPlaying)await item.media.play();
  }catch(error){
    if(epoch===renderedEpoch&&serial===renderedRequest){
      $('programPreviewStatus').textContent=error.message;toast(error.message,true);stopPlayback();
    }
  }finally{if(serial===renderedRequest)renderedLoading=false;}
}

function renderedPreview(force){
  if(!renderedEnabled())return false;
  $('previewLayers').hidden=true;
  if(force){
    renderedTarget=playhead;referenceChanged();
    const block=Math.floor(programmeFrame(playhead)/Math.round(sequenceRate()*8));
    if(renderedLoading&&renderedDemandBlock!==block){
      // A newer seek owns adoption. It may immediately use the displayed or cached range.
      renderedRequest++;renderedLoading=false;
    }
  }
  if(!duration())return true;
  const item=renderedCurrent;
  if(!programmeContains(item,playhead)){
    item?.media.pause();
    if(!renderedLoading)void loadProgram(playhead);
    return true;
  }
  connectProgram(item);
  if(force && Math.abs(item.media.currentTime-(playhead-item.start))>.001)item.media.currentTime=playhead-item.start;
  if(isPlaying&&item.media.paused&&!renderedLoading&&!item.media.ended)void item.media.play().catch(e=>toast(e.message,true));
  if(!isPlaying)item.media.pause();
  if(isPlaying&&!renderedNext&&!renderedPrefetch&&item.end<duration()-1e-6&&renderedPrefetchRefusal?.frame!==programmeFrame(item.end)){
    const epoch=renderedEpoch,frame=programmeFrame(item.end);
    const ready=fetchProgram(item.end,epoch).then(next=>{
      if(epoch===renderedEpoch&&renderedCurrent===item)renderedNext=next;else releaseProgram(next);
    }).catch(error=>{
      if(epoch!==renderedEpoch)return;
      if(error.code==='mastering_admission')renderedPrefetchRefusal={frame,error};
      else toast(error.message,true);
    }).finally(()=>{if(renderedPrefetch?.ready===ready)renderedPrefetch=null;});
    renderedPrefetch={frame,ready};
  }
  return true;
}
function setupRenderedPreview(){
  const change=()=>{
    nativeQualityOptions();stopPlayback();nativeState.blocked=false;nativeState.masteringRefusal=null;if(!nativeSelected())void nativeStop();invalidateRendered();refreshPlayers();
    if(!renderedEnabled())void request('preview/cancel','POST',{}).catch(e=>toast(e.message,true));
    $('previewLayers').hidden=renderedEnabled();
    $('programResolution').hidden=!renderedEnabled();$('programPreviewStatus').hidden=!renderedEnabled();
    syncPreview(true);
  };
  $('playbackEngine').onchange=()=>{
    automaticComposited=false;
    change();
  };
  $('programResolution').onchange=change;
}
