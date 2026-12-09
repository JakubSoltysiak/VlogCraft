const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const refusal={code:'mastering_admission',error:'Mastering needs 65 audible clips. The limit is 64.'};
const app=fs.readFileSync('web/app.js','utf8');
const responseError=app.split('\n').find(line=>line.startsWith('function responseError('));
const monitor=fs.readFileSync('web/monitor.js','utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));

test('Native shows the audio refusal and stays selected until the user seeks or retries',async()=>{
 const status={dataset:{}},engine={value:'native'},toasts=[];
 const context={
  AbortController,
  AudioWorkletNode: class {
   port={postMessage(){},close(){}};
   connect(){}
   disconnect(){}
  },
  $:id=>({programPreviewStatus:status,playbackEngine:engine,playBtn:{},programResolution:{value:'960'},
          previewLayers:{},emptyPreview:{}}[id]),
  mixer:{sampleRate:48000,audioWorklet:{addModule:async()=>{}}},bus:{},
  sequenceRate:()=>30,frameIndex:at=>Math.round(at*30),duration:()=>20,
  state:{tracks:[],output:{},assets:[]},playhead:12,isPlaying:true,
  fetch:async()=>({ok:false,json:async()=>refusal}),
  request:async path=>assert.equal(path,'native/stop'),
  svg:substitution=>substitution,toast:message=>toasts.push(message),
  refreshPlayers:()=>assert.fail('automatic fallback'),setInterval,clearInterval,
 };
 vm.runInNewContext(responseError+'\n'+monitor+fs.readFileSync('web/native_preview.js','utf8')+`
  globalThis.prepareAudio=()=>nativeAudio(nativePreviewFrame(),nativeState.serial);
  globalThis.refresh=()=>nativePreview(true);
  nativePrepare=()=>{globalThis.preparations=(globalThis.preparations||0)+1;};
 `,context);
 await context.prepareAudio();
 await tick();
 assert.equal(status.textContent,refusal.error);
 assert.equal(engine.value,'native');
 assert.deepEqual(toasts,[refusal.error]);
 assert.equal(context.isPlaying,false);
 context.refresh();
 assert.equal(context.preparations,undefined);
 context.playhead=0;
 context.refresh();
 assert.equal(context.preparations,1);
});

test('Composited retains a refused prefetched range until it reaches that boundary',async()=>{
 const status={dataset:{}},toasts=[];
 let requests=0,stops=0;
 const context={
  $:id=>({programPreviewStatus:status,playbackEngine:{value:'rendered'},previewLayers:{},
          programResolution:{value:'960'}}[id]),
  duration:()=>20,sequenceRate:()=>30,frameIndex:at=>Math.round(at*30),
  isPlaying:true,playhead:4,persisted:1,modified:1,useProxies:true,
  state:{output:{}},
  AbortController,crypto:require('node:crypto'),
  request:async()=>{requests++;return {status:'error',...refusal};},
  stopPlayback:()=>stops++,toast:message=>toasts.push(message),
 };
 vm.runInNewContext(responseError+'\n'+monitor+fs.readFileSync('web/rendered_preview.js','utf8')+`
  connectProgram=()=>{};
  renderedCurrent={start:0,end:8,media:{currentTime:4,paused:false,pause(){}}};
  globalThis.refresh=()=>renderedPreview(false);
  globalThis.reachBoundary=()=>loadProgram(8);
 `,context);
 context.refresh();
 await tick();
 context.refresh();
 await tick();
 assert.deepEqual(toasts,[]);
 assert.equal(requests,1);
 await context.reachBoundary();
 assert.equal(status.textContent,refusal.error);
 assert.deepEqual(toasts,[refusal.error]);
 assert.equal(stops,1);
 assert.equal(requests,1);
});
