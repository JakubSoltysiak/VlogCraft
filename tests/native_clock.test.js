const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('web/monitor.js','utf8')+fs.readFileSync('web/native_preview.js','utf8');
function transportContext(){
 const sandbox={setTimeout,performance,sequenceRate:()=>60,schedulePlaybackFrame(){}};
 vm.runInNewContext(source+'\nglobalThis.samplesAt=nativeSamplesAt;globalThis.blocks=nativePCMBlocks;',sandbox);
 return sandbox;
}
const ctx=transportContext();
test('coalesced network PCM is split below the ring capacity without losing bytes',()=>{
 const input=new Uint8Array(1536000);input[0]=123;input[input.length-1]=77;
 const parts=[...ctx.blocks(input,input.length)];
 assert.equal(parts.reduce((sum,p)=>sum+p.byteLength,0),input.byteLength);
 assert(parts.every(p=>p.byteLength<=32768&&p.byteLength%4===0));
 assert.equal(new Uint8Array(parts[0])[0],123);assert.equal(new Uint8Array(parts.at(-1)).at(-1),77);
});

test('Native reactivation waits for older start and bounds replies and their matching stop',async()=>{
 const ctx=transportContext(),calls=[],stops=[];
 const turn=()=>new Promise(resolve=>setImmediate(resolve));
 let finishOld,finishBounds;
 const oldStart=new Promise(resolve=>{finishOld=resolve;});
 const oldBounds=new Promise(resolve=>{finishBounds=resolve;});
 const controls={playbackEngine:{value:'native'},programResolution:{value:'960'},programPreviewStatus:{dataset:{}}};
 Object.assign(ctx,{
  $:name=>controls[name],state:{tracks:[],output:{width:960},assets:[]},oldBounds,
  isPlaying:false,playhead:1,frameIndex:time=>Math.round(time*60),duration:()=>10,
  flushSave:async()=>{},setInterval:()=>1,clearInterval(){},
  request:async(path,method,payload)=>{
   calls.push([path,payload.microseconds]);
   if(path==='native/stop')return new Promise(resolve=>stops.push(resolve));
   if(payload.microseconds===1000000)return oldStart;
   return {generation:8,width:960,height:540,endFrame:600};
  },
 });
 vm.runInNewContext(`
  nativeRect=()=>({x:0,y:0,width:960,height:540,dpr:1});
  nativeAudio=async()=>{};
  globalThis.prepare=nativePrepare;
  globalThis.stop=nativeStop;
  globalThis.holdPriorBounds=()=>nativeState.boundsRequest=oldBounds;
  globalThis.ready=()=>nativeState.prepared;
 `,ctx);

 const old=ctx.prepare();await turn();
 ctx.holdPriorBounds();
 const stopped=ctx.stop();
 ctx.playhead=2;
 const superseded=ctx.prepare();
 assert.equal(ctx.stop(),stopped);
 ctx.playhead=3;
 const latest=ctx.prepare();
 assert.deepEqual(calls,[['native/start',1000000],['native/stop',undefined]]);

 stops.shift()();finishOld({generation:4});await turn();
 assert.equal(ctx.ready(),false);
 assert.deepEqual(calls,[['native/start',1000000],['native/stop',undefined]]);
 finishBounds();await turn();
 assert.deepEqual(calls,[['native/start',1000000],['native/stop',undefined],['native/stop',undefined]]);
 stops.shift()();
 await Promise.all([old,stopped,superseded,latest]);
 assert.equal(ctx.ready(),true);
 assert.deepEqual(calls.at(-1),['native/start',3000000]);
 assert.equal(calls.length,4);
});

test('Native replay restarts at the exact rounded endpoint after a source trim',async()=>{
 const ctx=transportContext(),seeks=[];
 const rate=30000/1001;
 Object.assign(ctx,{
  $:()=>({value:'native'}),duration:()=>2.404,sequenceRate:()=>rate,
  frameIndex:time=>Math.round(time*rate),playhead:72/rate,record:frame=>seeks.push(frame),
  initializeMixer:()=>assert.fail('The completed transport should seek before starting playback'),
 });
 await vm.runInNewContext(`
  nativeState.prepared=true;nativeState.pendingPlay={};
  nativeSeek=async frame=>{record(frame);nativeState.pendingPlay=null;};
  nativeStartPlayback(nativeState.pendingPlay);
 `,ctx);
 assert.deepEqual(seeks,[0]);
 assert.equal(ctx.playhead,0);
});
test('audio clock excludes pause and underrun gaps without moving backward',()=>{
 const segments=[[1,2,0,48000],[3,4,48000,96000]];
 assert.equal(ctx.samplesAt(segments,.5),0);assert.equal(ctx.samplesAt(segments,1.5),24000);
 assert.equal(ctx.samplesAt(segments,2.5),48000);assert.equal(ctx.samplesAt(segments,3.5),72000);
 assert.equal(ctx.samplesAt(segments,5),96000);
});

test('completion probe timestamps only the active PCM generation and leaves the endpoint exact',()=>{
 const ctx=transportContext();
 Object.assign(ctx,{frameIndex:t=>t*60,duration:()=>1,
  performance:{now:()=>1050},mixer:{currentTime:1,getOutputTimestamp:()=>({contextTime:1,performanceTime:1000})}});
 const observed=vm.runInNewContext(`
  nativeState.completionTrace={generation:2};
  const finalAck={samples:48000,underruns:0,contextEnd:1,segments:[[0,1,0,48000]],finished:true};
  nativeTraceAudio({...finalAck,generation:1});
  const ignored=!nativeState.completionTrace.pcm_finished_ack;
  nativeState.ack={...finalAck,generation:2};nativeTraceAudio(nativeState.ack);
  const end=nativeClock();
  ({ignored,end,trace:nativeState.completionTrace});
 `,ctx);
 assert.equal(observed.ignored,true);
 assert.equal(observed.end,1);
 assert.equal(observed.trace.pcm_finished_ack.received_ms,1050);
 assert.equal(observed.trace.audio_clock_endpoint.pending_samples,0);
});
test('playback waits for the current startup interval, falls back on timeout and cancels stale work',async()=>{
 const ctx=transportContext(),ticks=[],played=[];
 let now=100;
 const status={dataset:{state:'ready'},textContent:'Native GPU experimental'};
 Object.assign(ctx,{
  $:name=>({playbackEngine:{value:'native'},playBtn:{},programPreviewStatus:status}[name]),
  performance:{now:()=>now},setTimeout:cb=>ticks.push(cb),frameIndex:t=>Math.round(t*60),
  duration:()=>1,playhead:0,isPlaying:false,initializeMixer:async()=>{},svg:()=>'',requestAnimationFrame(){},animate(){},
  record:message=>played.push(message)
 });
 vm.runInNewContext(`
  nativeState.prepared=true;nativeState.generation=3;nativeState.ack={queued:12000};nativeState.completionTrace={};
  nativeState.node={port:{postMessage:record}};
  globalThis.prepare=(state,generation=3)=>nativeState.metrics={completed_frames:1,completed_generation:3,
   completed_sequence_frame:0,waiting:false,startup_preparation:{state,generation,frame:0}};
  globalThis.play=nativePlayPause;
  globalThis.trace=()=>nativeState.completionTrace;
  globalThis.newTarget=()=>nativeState.serial++;
 `,ctx);
 const turn=()=>new Promise(resolve=>setImmediate(resolve));
 ctx.prepare('pending');
 const ready=ctx.play();await turn();
 assert.deepEqual(played,[]);assert.equal(status.textContent,'Preparing native playback…');
 now=135;ctx.prepare('ready');ticks.shift()();await ready;
 assert.equal(played.length,1);assert.equal(ctx.trace().startup.wait_ms,35);
 assert.equal(ctx.trace().play_call_ms,100);assert.equal(ctx.trace().play_requested_ms,135);
 assert.equal(status.textContent,'Native GPU experimental');

 ctx.isPlaying=false;ctx.prepare('pending');
 const expired=ctx.play();await turn();now=235;ticks.shift()();await expired;
 assert.equal(played.length,2);assert.equal(ctx.trace().startup.outcome,'timeout');

 ctx.isPlaying=false;ctx.prepare('pending');
 const cancelled=ctx.play();await turn();ctx.newTarget();ticks.shift()();await cancelled;
 assert.equal(played.length,2);assert.equal(status.textContent,'Preparing native playback…');

 ctx.prepare('pending',2);await ctx.play();
 assert.equal(played.length,3);assert.equal(ctx.trace().startup.outcome,'unreported');
});
test('rapid seeks keep the newest destination and advance backend generation in order',async()=>{
 const ctx=transportContext();
 let generation=2;const seeks=[],audio=[];
 ctx.request=async(path,data,body)=>{assert.equal(path,'native/seek');seeks.push(body.frame);assert.equal(body.generation,generation);await new Promise(r=>setTimeout(r,5));return {generation:++generation};};
 ctx.isPlaying=false;
 vm.runInNewContext('nativePause=()=>{};nativeAudio=async(frame)=>recordAudio(frame);globalThis.scrub=async()=>{nativeState.generation=2;await Promise.all([nativeSeek(10),nativeSeek(20),nativeSeek(30)]);return nativeState.generation;};',Object.assign(ctx,{recordAudio:frame=>audio.push(frame)}));
 assert.equal(await ctx.scrub(),4);assert.deepEqual(seeks,[10,30]);assert.deepEqual(audio,[30]);
});

test('Stop cancels a cold play intent before it can start a superseded PCM stream',async()=>{
 const ctx=transportContext(),timers=[],calls=[],buttons=[];
 Object.assign(ctx,{
  $:name=>({playbackEngine:{value:'native'},playBtn:{}}[name]),
  duration:()=>1,frameIndex:t=>Math.round(t*60),playhead:0,isPlaying:false,
  initializeMixer:async()=>{},setTimeout:cb=>timers.push(cb),
  request:async(path,method,payload)=>{calls.push([path,payload]);},recordButton:value=>buttons.push(value),
 });
 vm.runInNewContext(`
  nativeState.prepared=true;nativeState.generation=4;
  nativeState.audioOwner={generation:4,token:6};nativeState.audioAbort={abort(){}};
  showPlaybackAction=recordButton;
  stopPlayback=()=>{cancelNativePlay();showPlaybackAction(false);};
  globalThis.play=nativePlayPause;
 `,Object.assign(ctx,{stopPlayback(){}}));
 const starting=ctx.play();
 await new Promise(resolve=>setImmediate(resolve));
 assert.deepEqual(buttons,[true]);
 await ctx.play(); // The second activation is Pause while the first is preparing.
 timers.shift()();
 await starting;
 assert.deepEqual(buttons,[true,false]);
 assert.equal(ctx.isPlaying,false);
 assert.equal(calls.length,1);
 assert.equal(calls[0][0],'native/audio-cancel');
 assert.equal(calls[0][1].token,6);
});

test('ruler preview seeks anchor the playhead and prepare PCM only at release',async()=>{
 const ctx=transportContext(),seeks=[],audio=[],port=[];
 ctx.isPlaying=false;
 ctx.request=async(path,method,{frame,generation})=>{
  assert.equal(path,'native/seek');seeks.push(frame);return {generation:generation+1};
 };
 Object.assign(ctx,{recordAudio:frame=>audio.push(frame),recordPort:m=>port.push(m.type)});
 vm.runInNewContext(`
  nativePause=()=>{};
  nativeAudio=async frame=>recordAudio(frame);
  nativeState.node={port:{postMessage:recordPort,close(){}},disconnect(){}};
  nativeState.ack={segments:[[0,1,0,48000]]};
  globalThis.drag=async()=>{
   await nativeSeek(120,true);
   nativeState.seeking=false;
   const held=nativeClock();
   await nativeSeek(180,true);
   await nativeSeek(180);
   return held;
  };
 `,ctx);
 assert.equal(await ctx.drag(),2);
 assert.deepEqual(port,['dispose']);
 assert.deepEqual(seeks,[120,180]);
 assert.deepEqual(audio,[180]);
});

test('a failed obsolete request cannot fail the latest seek',async()=>{
 const ctx=transportContext(),audio=[];
 ctx.isPlaying=false;
 ctx.request=async(path,method,{frame,generation})=>{
  if(frame===1)throw Error('older request failed');
  return {generation:generation+1};
 };
 ctx.recordAudio=frame=>audio.push(frame);
 vm.runInNewContext(`
  nativePause=()=>{};
  nativeAudio=async frame=>recordAudio(frame);
  globalThis.seekPair=()=>Promise.all([nativeSeek(1,true),nativeSeek(2)]);
 `,ctx);
 await ctx.seekPair();
 assert.deepEqual(audio,[2]);
});

test('the release supersedes a paced transient destination',async()=>{
 const ctx=transportContext(),seeks=[];
 // Freeze time so only a committed seek can pass the pacing check.
 ctx.performance={now:()=>1};ctx.isPlaying=false;
 ctx.request=async(path,method,{frame,generation})=>{
  seeks.push(frame);return {generation:generation+1};
 };
 vm.runInNewContext(`
  nativePause=()=>{};nativeAudio=async()=>{};
  globalThis.exercise=async()=>{
   await nativeSeek(1,true);
   const inFlight=nativeSeek(2,true);
   await nativeSeek(3);
   await inFlight;
  };
 `,ctx);
 await ctx.exercise();
 assert.deepEqual(seeks,[1,3]);
});

test('preparing an edit supersedes an unfinished seek and plays the exact new paused picture',async()=>{
 const ctx=transportContext(),seeks=[],starts=[],statuses=[],playing=[],failures=[],timeouts=[];
 let tick,finishOld;
 const oldReply=new Promise(resolve=>finishOld=resolve);
 const completion=(generation,frame)=>({completed_generation:generation,completed_sequence_frame:frame,completed_frames:1,waiting:false});
 let picture=completion(6,120);
 const controls={playbackEngine:{value:'native'},programResolution:{value:'960'},previewLayers:{},emptyPreview:{},
  programPreviewStatus:{dataset:{}},referenceButton:{classList:{contains:()=>false}},scopeChoice:{value:''},playBtn:{}};
 Object.assign(ctx,{
  $:name=>controls[name],state:{tracks:[],output:{width:960},assets:[]},document:{querySelector:()=>null},
  isPlaying:false,playhead:2,mixer:null,frameIndex:time=>Math.round(time*60),duration:()=>10,
  flushSave:async()=>{},initializeMixer:async()=>{},svg:()=>'',animate(){},requestAnimationFrame(){},
  setInterval:callback=>{tick=callback;return 1;},clearInterval(){},setTimeout:callback=>timeouts.push(callback),
  recordPlay:message=>{if(message.type==='play'&&message.playing)playing.push(message.generation);},
  recordFailure:message=>failures.push(message),
  request:async(path,method,body)=>{
   if(path==='native/start'){starts.push(body.microseconds);return {generation:8,width:960,height:540,endFrame:600};}
   if(path==='native/seek'){seeks.push([body.frame,body.generation]);return body.frame===120?oldReply:{generation:body.generation+1};}
   if(path==='native/status'){statuses.push(picture.completed_sequence_frame);return picture;}
   if(path==='native/clock'||path==='native/bounds')return picture;
   assert.fail(path);
  }
 });
 vm.runInNewContext(`
  nativeRect=nativeBoundsRect=()=>({x:0,y:0,width:960,height:540,dpr:1});
  nativeFail=recordFailure;
  nativeAudio=async frame=>{
   nativeState.start=frame/60;
   nativeState.ack={queued:12000};
   nativeState.node={port:{postMessage:recordPlay,close(){}},disconnect(){}};
  };
  nativeState.prepared=true;nativeState.generation=5;nativeState.signature=nativeSignature();
  globalThis.edit=()=>{
   const old=nativeSeek(120,true),queued=nativeSeek(150,true);
   state.tracks=[{id:'edited'}];playhead=3;
   nativePreview(true);
   return {old,queued,preparing:nativeState.busy};
  };
  globalThis.play=nativePlayPause;
  globalThis.seek=nativeSeek;
  globalThis.transport=()=>({generation:nativeState.generation,seeking:nativeState.seeking,clock:nativeClock()});
 `,ctx);

 const edit=ctx.edit();
 await edit.preparing;
 assert.deepEqual(starts,[3000000]);
 await tick();
 assert.deepEqual(statuses,[120], 'restart polling was blocked by the superseded seek');
 assert.equal(ctx.transport().clock,3);

 const resumed=ctx.play();
 await new Promise(resolve=>setImmediate(resolve));
 assert.deepEqual(playing,[], 'old generation must not allow playback');
 picture=completion(8,179);
 await tick();
 for(const wake of timeouts.splice(0))wake();
 await new Promise(resolve=>setImmediate(resolve));
 assert.deepEqual(playing,[], 'wrong picture in the new generation must not allow playback');
 picture=completion(8,180);
 await tick();
 for(const wake of timeouts.splice(0))wake();
 await resumed;
 assert.deepEqual(playing,[8]);
 assert.equal(ctx.transport().seeking,false);

 ctx.isPlaying=false;
 const newest=ctx.seek(240);
 finishOld({generation:6});
 await Promise.all([edit.old,edit.queued,newest]);
 assert.deepEqual(seeks,[[120,5],[240,8]]);
 assert.equal(ctx.transport().generation,9);
 assert.deepEqual(failures,[]);
});

test('a user seek during native start owns the next picture and PCM',async()=>{
 const ctx=transportContext(),seeks=[],audio=[],played=[],failures=[],timeouts=[];
 const controls={playbackEngine:{value:'native'},programResolution:{value:'960'},previewLayers:{},emptyPreview:{},
  programPreviewStatus:{dataset:{}},referenceButton:{classList:{contains:()=>false}},scopeChoice:{value:''},playBtn:{}};
 let finishStart,tick,picture;
 Object.assign(ctx,{
  $:name=>controls[name],state:{tracks:[],output:{width:960},assets:[]},document:{querySelector:()=>null},
  isPlaying:false,playhead:2,mixer:null,frameIndex:time=>Math.round(time*60),duration:()=>10,
  renderedEnabled:()=>false,
  frameTime:time=>Math.round(time*60)/60,clamp:(time,lo,hi)=>Math.max(lo,Math.min(time,hi)),
  positionPlayhead(){},recoveryCheckpoint(){},flushSave:async()=>{},initializeMixer:async()=>{},
  svg:()=>'',animate(){},requestAnimationFrame(){},
  setInterval:callback=>{tick=callback;return 1;},clearInterval(){},setTimeout:callback=>timeouts.push(callback),
  recordAudio:(frame,generation)=>{
   audio.push([frame,generation]);
   return {port:{postMessage:message=>{if(message.type==='play'&&message.playing)played.push([frame,message.generation]);},close(){}},disconnect(){}};
  },
  recordFailure:message=>failures.push(message),
  request:async(path,method,body)=>{
   if(path==='native/start')return new Promise(resolve=>finishStart=resolve);
   if(path==='native/seek'){seeks.push([body.frame,body.generation]);return {generation:body.generation+1};}
   if(['native/status','native/clock','native/bounds','native/stop'].includes(path))return picture;
   assert.fail(path);
  }
 });
 const appSeek=fs.readFileSync('web/app.js','utf8').match(/^function seek\([^\n]*\{[\s\S]*?^\}/m)[0];
 vm.runInNewContext(appSeek+`
  nativeRect=nativeBoundsRect=()=>({x:0,y:0,width:960,height:540,dpr:1});
  nativeFail=recordFailure;
  nativeAudio=async frame=>{
   nativeReleaseAudio();nativeState.start=frame/60;
   nativeState.ack={generation:nativeState.generation,queued:12000};
   nativeState.node=recordAudio(frame,nativeState.generation);
  };
  nativeState.prepared=true;nativeState.generation=5;nativeState.signature=nativeSignature();
  globalThis.syncPreview=nativePreview;
  globalThis.edit=()=>{
   state.tracks=[{id:'edited'}];nativePreview(true);return nativeState.busy;
  };
  globalThis.play=nativePlayPause;
  globalThis.stop=nativeStop;
  globalThis.seekDone=()=>nativeState.seekBusy;
 `,ctx);

 const turn=()=>new Promise(resolve=>setImmediate(resolve));
 const preparing=ctx.edit();
 await turn();
 assert.equal(typeof finishStart,'function');
 ctx.seek(3,{scrubbing:true});ctx.seek(4,{scrubbing:true});ctx.seek(4);
 const resumed=ctx.play();
 finishStart({generation:8,width:960,height:540,endFrame:600});
 await preparing;await ctx.seekDone();
 assert.deepEqual(seeks,[[240,8]],'only the final seek should reach the new worker');
 assert.deepEqual(audio,[[240,9]],'PCM must start once at the final seek');

 picture={completed_generation:8,completed_sequence_frame:120,completed_frames:1,waiting:false};
 await tick();
 for(const wake of timeouts.splice(0))wake();
 await turn();
 assert.deepEqual(played,[]);
 picture={...picture,completed_generation:9,completed_sequence_frame:240};
 await tick();
 for(const wake of timeouts.splice(0))wake();
 await resumed;
 assert.deepEqual(played,[[240,9]]);

 ctx.isPlaying=false;ctx.state.tracks=[];
 const changingMode=vm.runInNewContext('nativePreview(true);nativeState.busy',ctx);
 await turn();
 ctx.seek(5);controls.playbackEngine.value='rendered';const stopping=ctx.stop();
 finishStart({generation:12,width:960,height:540,endFrame:600});
 await Promise.all([changingMode,stopping]);
 assert.deepEqual(seeks,[[240,8]]);
 assert.deepEqual(audio,[[240,9]]);
 assert.deepEqual(played,[[240,9]]);
 assert.deepEqual(failures,[]);
});
