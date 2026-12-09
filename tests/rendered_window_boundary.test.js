const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

test('fractional-rate joins use the same half-open frame for requests, adoption and media clock',async()=>{
  const rate=30000/1001,at=16.016+8.008;
  assert.ok(at<24.024); // Observed JS and Python representations of frame 720.
  const context={sequenceRate:()=>rate,frameIndex:t=>Math.round(t*rate),
    $:id=>id==='playbackEngine'?{value:'rendered'}:{dataset:{}},duration:()=>124.124,
    playhead:at,isPlaying:false,state:{output:{}},hdrMonitorSource:false,calls:0};
  vm.runInNewContext(fs.readFileSync('web/monitor.js','utf8')+fs.readFileSync('web/rendered_preview.js','utf8')+`
    releaseProgram=()=>{};connectProgram=()=>{};
    globalThis.use=async()=>{
      const item={start:24.024,end:32.032,firstFrame:720,lastFrame:960,media:{currentTime:0}};
      renderedNext=item;
      fetchProgram=async()=>{calls++;throw Error('spurious boundary request');};
      await loadProgram(playhead);
      return [renderedCurrent===item,programmeFrame(playhead),programmeFrame(playhead-1/48000),
              programmeFrame(item.end),renderedClock()];
    };
  `,context);
  const [used,frame,previous,next,clock]=await context.use();
  assert.equal(used,true);
  assert.deepEqual([frame,previous,next],[720,719,960]);
  assert.ok(Math.abs(clock-at)<1e-12);
  assert.equal(context.calls,0);
});

test('a late Composited admission is cancelled by its specific owner before decoding',async()=>{
  const calls=[];
  let admit;
  const context={AbortController,crypto:require('node:crypto'),state:{},modified:0,persisted:0,useProxies:true,
    sequenceRate:()=>30,frameIndex:t=>Math.round(t*30),duration:()=>24,
    $:id=>({value:id==='playbackEngine'?'rendered':640}),
    request:async(path,method,payload)=>{
      calls.push([path,method,payload]);
      if(path==='preview')return new Promise(resolve=>admit=resolve);
    }};
  vm.runInNewContext(fs.readFileSync('web/rendered_preview.js','utf8')+`
    globalThis.begin=()=>{
      const owner=renderedOperation();
      return {ready:fetchProgram(12,renderedEpoch,owner),cancel:()=>cancelRenderedOperation(owner)};
    };
  `,context);
  const operation=context.begin();
  await new Promise(resolve=>setImmediate(resolve));
  operation.cancel();
  admit({id:'obsolete',status:'queued'});
  await assert.rejects(operation.ready,/Preview superseded/);
  assert.deepEqual(calls.map(call=>call[0]),['preview','preview/cancel']);
  assert.equal(calls[1][2].id,'obsolete');
  assert.equal(calls[1][2].owner,calls[0][2].owner);
});
