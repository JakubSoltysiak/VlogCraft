const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

test('mastered Native retains one future range and aborts both requests on reseek',async()=>{
  const requests=[],signals=[],messages=[];
  let finish;
  const waiting=new Promise(resolve=>{finish=resolve;});
  let first=true;
  const context={
    AbortController,Uint8Array,setTimeout,
    hasMastering:()=>true,duration:()=>24,sequenceRate:()=>30,frameIndex:s=>Math.round(s*30),
    AudioWorkletNode:class{
      port={postMessage:m=>messages.push(m.type),close(){}};
      connect(){}
      disconnect(){}
    },
    mixer:{sampleRate:48000,audioWorklet:{addModule:async()=>{}}},bus:{},
    fetch:async(url,{signal})=>{
      const frame=Number(new URL(url,'http://localhost/').searchParams.get('frame'));
      requests.push(frame);signals.push(signal);
      if(frame!==0)return new Promise((_,reject)=>signal.addEventListener('abort',()=>reject(new DOMException('Aborted','AbortError'))));
      return {ok:true,headers:{get:k=>k==='X-End-Frame'?'240':String(8*48000*4)},body:{
        getReader:()=>({read:async()=>{
          if(first){first=false;return {value:new Uint8Array(48000*4)};}
          await waiting;
          throw new DOMException('Aborted','AbortError');
        },cancel:async()=>{}})
      }};
    }
  };
  vm.runInNewContext(fs.readFileSync('web/native_preview.js','utf8')+
    '\nglobalThis.start=()=>nativeAudio(0,nativeState.serial);globalThis.stop=()=>{nativeState.serial++;nativeReleaseAudio();};',context);
  await context.start();
  await new Promise(resolve=>setImmediate(resolve));
  assert.deepEqual(requests,[0,240]);
  context.stop();
  finish();
  await new Promise(resolve=>setImmediate(resolve));
  assert.ok(signals.every(signal=>signal.aborted));
  assert.equal(messages.at(-1),'dispose');
  assert.deepEqual(requests,[0,240]);
});
