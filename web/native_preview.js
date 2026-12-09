/* Experimental native video + reference PCM. Unsupported operations remain explicit. */
// A transient seek can reuse the decode opportunity when its previous
// target completes. Releases and keyboard seeks bypass the wait.
const nativeScrubDeadlineMs=65;
const nativeState={available:false,blocked:false,seeking:false,seekFrame:0,prepared:false,hdr:false,busy:null,stopping:null,startRequest:null,boundsRequest:null,signature:'',generation:0,serial:0,node:null,audioAbort:null,sent:0,ack:null,start:0,metrics:null,timer:null,bounds:''};
function showPlaybackAction(playing){
 const button=$('playBtn'),label=playing?'Pause':'Play';
 if(button.ariaLabel===label)return;
 button.innerHTML=svg(playing?'pause':'play');
 button.ariaLabel=label;
}
function* nativePCMBlocks(data,length){for(let offset=0;offset<length;offset+=32768)yield data.buffer.slice(offset,Math.min(length,offset+32768));}
function nativeQualityOptions(){
 const native=nativeSelected(),select=$('programResolution'),source=$('previewSource');
 if(native&&!source.disabled){nativeState.savedPreviewSource=source.value;source.value='original';source.disabled=true;}
 else if(!native&&source.disabled){source.disabled=false;source.value=nativeState.savedPreviewSource||'auto';}
 for(const option of select.options)if(option.dataset.nativeOnly)option.disabled=!native;
 if(!native&&Number(select.value)>1920)select.value='960';
}
function nativeSelected(){return $('playbackEngine')?.value==='native';}
function nativeRect(){const r=$('previewStage').getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height,dpr:devicePixelRatio};}
function nativeBoundsRect(){
 if(!nativeState.geometryObserver){
  const dirty=()=>nativeState.geometryDirty=true;nativeState.geometryObserver=new ResizeObserver(dirty);
  nativeState.geometryObserver.observe($('previewStage'));addEventListener('resize',dirty);
  addEventListener('scroll',event=>{if(event.target===document||event.target===window||event.target?.contains?.($('previewStage')))dirty();},true);dirty();
 }
 if(nativeState.geometryDirty||nativeState.geometry?.dpr!==devicePixelRatio){nativeState.geometry=nativeRect();nativeState.geometryDirty=false;}
 return nativeState.geometry;
}
function nativeSignature(){return JSON.stringify([$('programResolution').value,state.tracks,state.output,state.assets.map(a=>[a.id,a.path,a.size,a.cacheId])]);}
function nativeDuration(){return frameIndex(duration())/sequenceRate();}
function nativeSamplesAt(segments,now){
 let samples=0;for(const [start,end,first,last] of segments||[]){if(now<start)break;samples=Math.min(last,first+Math.max(0,now-start)*48000);}return samples;
}
function nativeTraceAudio(ack){
 const trace=nativeState.completionTrace;
 if(trace?.generation!==ack.generation)return;
 const name=ack.finished?'pcm_finished_ack':ack.samples>0?'pcm_started_ack':null;
 if(!name||trace[name])return;
 const received=performance.now(),output=mixer.getOutputTimestamp?.();
 trace[name]={received_ms:received,samples:ack.samples,underruns:ack.underruns,context_end:ack.contextEnd,
  context_start:ack.segments?.[0]?.[0],output_context:output?.contextTime,output_ms:output?.performanceTime};
}
function nativeTraceStatus(metrics,endFrame){
 const trace=nativeState.completionTrace;
 if(trace.generation!==metrics.generation)return;
 const final=metrics.completed_generation===trace.generation&&metrics.completed_sequence_frame===endFrame;
 if(!final&&!metrics.eos)return;
 const row={received_ms:performance.now(),wall_seconds:metrics.wall_seconds,completed_sequence_frame:metrics.completed_sequence_frame,
  eos:metrics.eos,completion_stamps_us:metrics.completion_stamps_us};
 if(final)trace.final_picture_status??=row;
 if(metrics.eos)trace.eos_status??=row;
 if(final&&metrics.eos)trace.terminal_status??=row;
}
function nativeClock(){
 if(nativeState.seeking||nativeState.scrubbing)return nativeState.seekFrame/sequenceRate();
 const ack=nativeState.ack;if(!ack)return nativeState.start;
 let audible=mixer?.getOutputTimestamp?.(),now=mixer?.currentTime||0;
 if(audible?.performanceTime)now=audible.contextTime+(performance.now()-audible.performanceTime)/1000;
 const pending=ack.contextEnd?Math.max(0,(ack.contextEnd-now)*48000):0;
 const samples=nativeSamplesAt(ack.segments,now);
 const end=nativeDuration(),position=ack.finished&&pending<1?end:Math.min(end,nativeState.start+samples/48000);
 const trace=nativeState.completionTrace;
 if(position>=end&&trace&&trace.generation===ack.generation&&!trace.audio_clock_endpoint){
  trace.audio_clock_endpoint={observed_ms:performance.now(),pending_samples:pending,finished:ack.finished,
   output_context:audible?.contextTime,output_ms:audible?.performanceTime,context_end:ack.contextEnd};
 }
 return position;
}
function nativePause(){
 if(nativeState.startupWait)nativeState.startupWait.cancelled=true;
 nativeSetAudioPlaying(false);
 if(nativeState.prepared)void request('native/clock','POST',{generation:nativeState.generation,microseconds:Math.round(nativeClock()*1e6),playing:false}).catch(()=>{});
}
function nativeSetAudioPlaying(playing){
 const node=nativeState.node;if(!node)return;
 node.parameters?.get('monitor')?.setValueAtTime(playing?1:0,mixer.currentTime);
 node.port.postMessage({type:'play',generation:nativeState.generation,playing});
}
function nativeReleaseAudio(cancelPreparation=false){
 const owner=nativeState.audioOwner;nativeState.audioOwner=null;
 nativeState.audioAbort?.abort();nativeState.audioAbort=null;
 if(cancelPreparation&&owner)void request('native/audio-cancel','POST',owner).catch(()=>{});
 const node=nativeState.node;nativeState.node=null;if(!node)return;
 try{node.port.postMessage({type:'dispose'});}finally{node.port.onmessage=null;node.port.close();node.disconnect();}
}
function cancelNativePlay(){
 const preparing=nativeState.pendingPlay||nativeState.seekAudio===nativeState.serial||isPlaying&&nativeState.seeking;
 nativeState.pendingPlay=null;
 if(preparing&&!(nativeState.ack?.queued>0)){
  nativeState.audioPaused=true;
  nativeSetAudioPlaying(false);nativeReleaseAudio(true);nativeState.ack=null;
 }
}
function nativeStop(){
 nativeState.pendingPlay=null;
 if(nativeState.startupWait)nativeState.startupWait.cancelled=true;
 nativeState.serial++;nativeState.pendingSeek=null;nativeState.prepareSeek=null;nativeReleaseAudio();nativeState.metrics=null;nativeState.signature='';nativeState.bounds='';
 nativeState.prepared=false;nativeState.seeking=false;nativeState.scrubbing=false;nativeState.activeSeek=null;nativeState.scrubRequest=null;nativeState.ack=null;clearInterval(nativeState.timer);nativeState.timer=null;
 if(nativeState.stopping)return nativeState.stopping;
 const sendStop=()=>request('native/stop','POST',{}).catch(()=>{});
 const ownedRequests=[nativeState.startRequest,nativeState.boundsRequest].filter(Boolean);
 // Invalidate server-side preparation promptly. A late successful Start or
 // bounds update can still create or show a surface, so drain it before reuse.
 const stopped=Promise.all([sendStop(),nativeState.busy,Promise.allSettled(ownedRequests)])
  .then(([, ,replies])=>replies.some(reply=>reply.status==='fulfilled')?sendStop():undefined)
  .finally(()=>{nativeState.stopping=null;});
 nativeState.stopping=stopped;
 return stopped;
}
function nativeFail(message,code){
 nativeState.pendingPlay=null;nativePause();nativeReleaseAudio(true);isPlaying=false;showPlaybackAction(false);
 setProgramStatus(code==='mastering_admission'||code==='color_contract'?'unsupported':'failed',message);
 if(code==='mastering_admission'){
  nativeState.masteringRefusal={frame:nativePreviewFrame(),signature:nativeSignature()};
  void nativeStop();toast(message,true);return;
 }
 const videoIds=new Set((programTracks||[]).filter(t=>t.type==='video'&&!t.hidden).flatMap(t=>t.clips.map(c=>c.assetId)));
 const hdr=code==='color_contract'||state.output.color?.output==='hdr10'||state.assets.some(a=>videoIds.has(a.id)&&(a.hdr||a.colorTransfer==='smpte2084'||a.colorTransfer==='arib-std-b67'));
 if(!hdr){void nativeStop();chooseAutomaticComposited();invalidateRendered();refreshPlayers();syncPreview(true);toast('Reference fallback: '+message,true);}
 else{nativeState.blocked=true;void nativeStop();toast(message+' · Choose Composited preview for explicit SDR output.',true);}
}
async function nativeAudio(frame,serial){
 nativeReleaseAudio();const abort=new AbortController();nativeState.audioAbort=abort;
 const generation=nativeState.generation,token=(nativeState.audioToken||0)+1;
 nativeState.audioToken=token;nativeState.audioOwner={generation,token};
 nativeState.start=frame/sequenceRate();nativeState.sent=0;nativeState.ack=null;
 if(!mixer)await initializeMixer();
 if(mixer.sampleRate!==48000)throw Error('Native PCM currently requires a 48 kHz audio device');
 if(!nativeState.module){await mixer.audioWorklet.addModule('native_audio_worklet.js');nativeState.module=true;}
 if(abort.signal.aborted||serial!==nativeState.serial)return;
 const node=new AudioWorkletNode(mixer,'vlogcraft-pcm',{numberOfInputs:0,numberOfOutputs:1,outputChannelCount:[2]});
 nativeState.node=node;node.connect(bus);node.port.postMessage({type:'reset',generation});
 node.port.onmessage=event=>{
  if(node!==nativeState.node||serial!==nativeState.serial||event.data.generation!==nativeState.generation)return;
  if(event.data.error)return nativeFail(event.data.error);
  nativeState.ack=event.data;
  if(nativeState.completionTrace)nativeTraceAudio(event.data);
 };
 void(async()=>{
  let at=frame,next=null;
  const mastered=typeof hasMastering==='function'&&hasMastering();
  const open=first=>fetch('api/native/audio?generation='+generation+'&frame='+first+'&token='+token,{signal:abort.signal});
  while(at<frameIndex(duration())&&!abort.signal.aborted&&serial===nativeState.serial){
   const incoming=next?await next:{response:await open(at)};
   next=null;
   if(incoming.error)throw incoming.error;
   const response=incoming.response;
   if(!response.ok){
    const data=await response.json().catch(()=>null);
    throw responseError(data?.code==='mastering_admission'?data:null,'Native audio stream is unavailable');
   }
   const expected=Number(response.headers.get('Content-Length'));let bytes=0,left=new Uint8Array(0);
   const end=Number(response.headers.get('X-End-Frame'));
   if(!Number.isInteger(end)||end<=at)throw Error('Native audio range did not advance');
   const reader=response.body.getReader();
   for(;;){
    const result=await reader.read();if(result.done)break;bytes+=result.value.byteLength;
    const joined=new Uint8Array(left.length+result.value.length);joined.set(left);joined.set(result.value,left.length);
    const n=Math.floor(joined.length/4)*4;left=joined.slice(n);if(!n)continue;
    for(const data of nativePCMBlocks(joined,n)){
    while(nativeState.sent-(nativeState.ack?.samples||0)+data.byteLength/4>96000){
     if(abort.signal.aborted||serial!==nativeState.serial){await reader.cancel();return;}
     await new Promise(r=>setTimeout(r,5));
    }
    if(abort.signal.aborted||serial!==nativeState.serial){await reader.cancel();return;}
    const frames=data.byteLength/4;node.port.postMessage({type:'push',generation,data},[data]);nativeState.sent+=frames;
    // A mastered late prefix can take longer than the worklet's two seconds of headroom.
    // Once this range has PCM, admit at most one future eight-second response.
    if(mastered&&!next&&bytes>=48000*4&&end<frameIndex(duration())){
     next=open(end).then(response=>({response}),error=>({error}));
    }
    }
   }
   if(bytes!==expected||left.length)throw Error('Native audio sample budget was incomplete');
   at=end;
  }
  if(!abort.signal.aborted)node.port.postMessage({type:'end',generation});
 })().catch(error=>{if(!abort.signal.aborted&&error.name!=='AbortError'&&serial===nativeState.serial)nativeFail(error.message,error.code);});
}
async function nativeResumeSeekAudio(frame,serial){
 if(nativeState.audioPaused)return;
 nativeState.seekAudio=serial;
 try{
  await nativeAudio(frame,serial);
  const began=performance.now();
  while(serial===nativeState.serial&&isPlaying&&(!nativeState.ack||nativeState.ack.queued<Math.min(12000,(nativeDuration()-nativeState.start)*48000)||nativeState.seeking)){
   if(performance.now()-began>30000)throw Error('Native seek preparation timed out');
   await new Promise(r=>setTimeout(r,10));
  }
  if(serial!==nativeState.serial||!isPlaying)return;
  const startup=await nativeWaitForStartup();
  if(startup.outcome!=='cancelled'&&serial===nativeState.serial&&isPlaying)
   nativeSetAudioPlaying(true);
 }finally{
  if(nativeState.seekAudio===serial)nativeState.seekAudio=null;
 }
}
function nativeSeekCompleted(metrics,generation,frame){
 return !metrics?.waiting&&metrics?.completed_generation===generation&&metrics.completed_sequence_frame===frame;
}
async function nativeSeek(frame,scrubbing=false){
 nativeState.audioPaused=false;
 // Releasing on the same frame keeps its decoder and presentation generation.
 if(nativeState.scrubbing&&!scrubbing&&frame===nativeState.seekFrame){
  const serial=nativeState.serial;
  nativeState.scrubbing=false;nativeState.scrubRequest=null;
  await nativeState.seekBusy;
  if(serial===nativeState.serial)await nativeResumeSeekAudio(frame,serial);
  return;
 }
 if(!nativeState.scrubbing)nativePause();
 if(!scrubbing)nativeState.scrubRequest=null;
 const serial=++nativeState.serial;
 nativeState.seeking=true;nativeState.scrubbing=scrubbing;nativeState.seekFrame=frame;
 nativeReleaseAudio();nativeState.ack=null;nativeState.start=frame/sequenceRate();
 nativeState.pendingSeek={frame,serial,scrubbing};
 if(nativeState.seekBusy)return nativeState.seekBusy;
 nativeState.seekBusy=(async()=>{
  while(nativeState.pendingSeek){
   const previous=nativeState.scrubRequest;
   if(nativeState.scrubbing&&previous&&performance.now()-previous.sent<nativeScrubDeadlineMs&&
      !nativeSeekCompleted(nativeState.metrics,previous.generation,previous.frame)){
    await new Promise(resolve=>setTimeout(resolve,5));
    continue;
   }
   const {frame,serial,scrubbing}=nativeState.pendingSeek;nativeState.pendingSeek=null;
   try{
    const sent=performance.now(),generation=nativeState.generation;
    const result=await request('native/seek','POST',{frame,generation});
    if(generation!==nativeState.generation)continue;
    nativeState.generation=Math.max(nativeState.generation,result.generation);
    if(!result.stale&&scrubbing&&nativeState.scrubbing)nativeState.scrubRequest={sent,generation:result.generation,frame};
    if(serial!==nativeState.serial)continue;
    if(result.stale)throw Error('Native seek generation was replaced');
    nativeState.activeSeek=serial;
    if(scrubbing)continue;
    await nativeResumeSeekAudio(frame,serial);
   }catch(error){
    if(serial===nativeState.serial)throw error;
   }
  }
 })().finally(()=>nativeState.seekBusy=null);
 return nativeState.seekBusy;
}
function nativePreviewFrame(){return Math.min(frameIndex(playhead),Math.max(0,frameIndex(duration())-1));}
function nativePreviewSeek(frame,scrubbing){
 const seek=nativeSeek(frame,scrubbing),serial=nativeState.serial;
 void seek.catch(error=>{if(serial===nativeState.serial&&nativeState.prepared&&nativeSelected())nativeFail(error.message,error.code);});
}
async function nativePrepare(){
 if(nativeState.stopping){
  const serial=nativeState.serial;
  await nativeState.stopping;
  if(serial!==nativeState.serial||!nativeSelected()||!duration())return;
 }
 if(nativeState.busy)return nativeState.busy;
 nativePause();nativeState.audioAbort?.abort();
 const serial=++nativeState.serial,replacingSeek=nativeState.seeking||nativeState.scrubbing;
 nativeState.prepared=false;nativeState.pendingSeek=null;nativeState.prepareSeek=null;nativeState.seeking=false;
 nativeState.activeSeek=null;nativeState.scrubbing=false;nativeState.scrubRequest=null;
 setProgramStatus('preparing','Preparing Native GPU preview…');
 nativeState.busy=(async()=>{
  await Promise.resolve();
  let signature,frame,result;
  do{
   await flushSave();
   if(!nativeSelected()||serial!==nativeState.serial)return;
   signature=nativeSignature();frame=nativePreviewFrame();
   const start=request('native/start','POST',{rect:nativeRect(),width:Number($('programResolution').value),microseconds:Math.round(frame/sequenceRate()*1e6)});
   nativeState.startRequest=start;
   try{result=await start;}finally{nativeState.startRequest=null;}
   if(!nativeSelected()||serial!==nativeState.serial)return;
  }while(nativeState.prepareSeek&&signature!==nativeSignature());
  const seek=nativeState.prepareSeek;nativeState.prepareSeek=null;
  nativeState.signature=signature;nativeState.generation=result.generation;nativeState.prepared=true;nativeState.hdr=result.hdr;nativeState.metrics=null;
  // The new worker already received the paused clock at start. Let its exact
  // picture complete instead of polling against the superseded seek serial.
  if(replacingSeek||seek){nativeState.seeking=true;nativeState.seekFrame=frame;nativeState.activeSeek=serial;}
  const readyLabel='Original media · '+result.width+' × '+result.height+' preview'+(result.width<state.output.width?' (reduced)':'')+' · '+(result.hdr?'HDR PQ; HDR10+ metadata not applied':'SDR')+' · Native GPU experimental';
  if(seek&&seek.frame!==frame)nativePreviewSeek(seek.frame,seek.scrubbing);
  else if(seek?.scrubbing)nativeState.scrubbing=true;
  else if(!nativeState.audioPaused)await nativeAudio(frame,serial);
  if(!nativeSelected()||!nativeState.prepared)return;
  clearInterval(nativeState.timer);
  nativeState.timer=setInterval(async()=>{
   if(!nativeSelected()||!nativeState.prepared||nativeState.polling)return;
   const generation=nativeState.generation,serial=nativeState.serial;
   if(nativeState.seeking&&nativeState.activeSeek!==serial)return;
   nativeState.polling=true;
   try{
    const rect=nativeBoundsRect(),visible=!nativeState.seeking&&!document.querySelector('dialog[open],[data-editor-popover]:not([hidden]),.modal-overlay:not([hidden]),#dropOverlay:not([hidden]),#transferOverlay:not([hidden])')&&(isPlaying||!($('referenceButton').classList.contains('active')||$('scopeChoice').value)),bounds=JSON.stringify([rect,visible]);
    if(bounds!==nativeState.bounds){
      nativeState.bounds=bounds;
      const update=request('native/bounds','POST',{rect,visible});
      nativeState.boundsRequest=update;
      try{await update;}finally{nativeState.boundsRequest=null;}
      if(generation!==nativeState.generation||serial!==nativeState.serial||!nativeState.prepared)return;
    }
    // The seek request already placed the exact paused clock anchor.
    // Read complete status without waking the clock loop to repeat that anchor.
    const metrics=nativeState.seeking||nativeState.scrubbing?await request('native/status'):
      await request('native/clock','POST',{generation,microseconds:Math.round(nativeClock()*1e6),playing:isPlaying&&nativeState.seekAudio!==serial&&!!nativeState.ack&&!nativeState.ack.waiting});
    if(generation!==nativeState.generation||serial!==nativeState.serial||!nativeState.prepared)return;
    nativeState.metrics=metrics;
    if(nativeState.completionTrace)nativeTraceStatus(metrics,result.endFrame-1);
    if(nativeState.seeking&&nativeSeekCompleted(metrics,generation,nativeState.seekFrame))nativeState.seeking=false;
    if(nativeState.metrics.event==='error')nativeFail(nativeState.metrics.reason,nativeState.metrics.code);
    else if(metrics.completed_frames>0&&!metrics.waiting&&!nativeState.seeking&&!nativeState.startupWait)
      setProgramStatus('ready',readyLabel);
   }catch(error){if(serial===nativeState.serial&&nativeState.prepared&&nativeSelected())nativeFail(error.message,error.code);}
   finally{nativeState.polling=false;}
  },15);
 })().catch(error=>{if(serial===nativeState.serial&&nativeSelected())nativeFail(error.message,error.code);}).finally(()=>{
  nativeState.busy=null;
  if(serial!==nativeState.serial&&nativeState.prepareSeek&&nativeSelected()&&duration())syncPreview(true);
 });
 return nativeState.busy;
}
function nativePreview(force,scrubbing=false){
 if(!nativeSelected())return false;
 if(nativeState.blocked)return true;
 const refusal=nativeState.masteringRefusal;
 if(refusal){
  if(!force||refusal.frame===nativePreviewFrame()&&refusal.signature===nativeSignature())return true;
  nativeState.masteringRefusal=null;
 }
 if(!$('previewLayers').hidden)$('previewLayers').hidden=true;
 if(!nativeState.prepared){
  if(!nativeState.busy)void nativePrepare();
  else if(force)nativeState.prepareSeek={frame:nativePreviewFrame(),scrubbing};
  return true;
 }
 if(force){
  // Only a ruler's transient playhead updates can skip project serialization.
  if(!scrubbing&&nativeSignature()!==nativeState.signature){nativeState.prepared=false;void nativePrepare();}
  else nativePreviewSeek(nativePreviewFrame(),scrubbing);
 }
 return true;
}
function nativeStartupState(){
 const metrics=nativeState.metrics,startup=metrics?.startup_preparation;
 return startup&&startup.generation===nativeState.generation&&startup.generation===metrics.completed_generation&&
  startup.frame===metrics.completed_sequence_frame?startup:null;
}
async function nativeWaitForStartup(){
 const first=nativeStartupState();
 if(first?.state!=='pending')return {outcome:first?.state||'unreported',wait_ms:0,preparation:first};
 const serial=nativeState.serial,generation=nativeState.generation,started=performance.now();
 const wait={cancelled:false};nativeState.startupWait=wait;
 const status=$('programPreviewStatus'),label='Preparing native playback…',text=status.textContent,phase=status.dataset.state;
 setProgramStatus('preparing',label);
 try{
  while(!wait.cancelled&&nativeSelected()&&nativeState.prepared&&nativeState.serial===serial&&nativeState.generation===generation){
   const next=nativeStartupState(),elapsed=performance.now()-started;
   if(next?.frame!==first.frame)return {outcome:'cancelled',wait_ms:elapsed,preparation:next};
   if(next.state!=='pending')return {outcome:next.state,wait_ms:elapsed,preparation:next};
   if(elapsed>=100)return {outcome:'timeout',wait_ms:elapsed,preparation:next};
   await new Promise(resolve=>setTimeout(resolve,10));
  }
  return {outcome:'cancelled',wait_ms:performance.now()-started,preparation:first};
 }finally{
  if(nativeState.startupWait===wait){
   nativeState.startupWait=null;
   if(nativeSelected()&&nativeState.serial===serial&&nativeState.generation===generation&&status.textContent===label)
    setProgramStatus(phase,text);
  }
 }
}
async function nativePlayPause(){
 if(isPlaying||nativeState.pendingPlay){stopPlayback();return;}
 if(!duration())return;
 const intent={};nativeState.pendingPlay=intent;nativeState.audioPaused=false;showPlaybackAction(true);
 try{await nativeStartPlayback(intent);}
 finally{
  if(nativeState.pendingPlay===intent){nativeState.pendingPlay=null;if(!isPlaying)showPlaybackAction(false);}
 }
}
async function nativeStartPlayback(intent){
 const ownsPlay=()=>nativeState.pendingPlay===intent&&nativeSelected();
 nativeState.masteringRefusal=null;
 const playCall=performance.now();
 if(playhead>=nativeDuration()){playhead=0;if(nativeState.prepared)await nativeSeek(0);}
 if(!ownsPlay())return;
 await initializeMixer();
 if(!ownsPlay())return;
 if(!nativeState.prepared)await nativePrepare();
 if(!ownsPlay()||!nativeState.prepared)return;
 const started=performance.now();
 while(nativeState.seeking||nativeState.scrubbing||!nativeState.ack||nativeState.ack.queued<Math.min(12000,(nativeDuration()-nativeState.start)*48000)||!(nativeState.metrics?.completed_frames>0)||nativeState.metrics?.waiting){
  if(!ownsPlay()||!nativeState.prepared)return;
  if(!nativeState.audioAbort&&!nativeState.node&&!nativeState.seeking&&!nativeState.scrubbing)
   await nativeAudio(nativePreviewFrame(),nativeState.serial);
  if(performance.now()-started>30000)return nativeFail('Native audio preparation timed out');
  await new Promise(r=>setTimeout(r,10));
 }
 const node=nativeState.node,serial=nativeState.serial;
 const startup=await nativeWaitForStartup();
 if(startup.outcome==='cancelled'||!ownsPlay()||!nativeState.prepared||!node||node!==nativeState.node||serial!==nativeState.serial||isPlaying)return;
 isPlaying=true;
 if(nativeState.completionTrace)Object.assign(nativeState.completionTrace,{generation:nativeState.generation,play_call_ms:playCall,play_requested_ms:performance.now(),startup});
 nativeSetAudioPlaying(true);
 schedulePlaybackFrame();
}
async function setupNative(){
 const info=await request('native/capabilities');nativeState.available=info.available;
 const choice=document.createElement('option');choice.value='native';choice.textContent='Native GPU · experimental';choice.disabled=!info.available;
 $('playbackEngine').append(choice);
 for(const [value,label] of [[2560,'1440p · native preview'],[3840,'2160p · native preview']]){const o=new Option(label,value);o.dataset.nativeOnly='true';$('programResolution').add(o);}nativeQualityOptions();
}
