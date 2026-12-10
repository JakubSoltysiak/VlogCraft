const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

const code=fs.readFileSync('web/programme_audio.js','utf8');
function study(){
  const nodes=[];
  const context={currentTime:3.1,createBufferSource(){
    const node={connect(){},disconnect(){this.disconnected=true;},start(when,offset){this.when=when;this.offset=offset;},
      stop(){this.stopped=true;}};
    nodes.push(node);return node;
  }};
  const transport=vm.runInNewContext(code+'\nnew ProgrammeAudioTransport(context,{})',{context,performance:{now:()=>1000}});
  return {transport,context,nodes};
}

test('scheduled programme joins have no gap or repetition on the original sample clock',()=>{
  const {transport,context,nodes}=study();
  const original={start:16.016,end:24.024,firstSample:768768,lastSample:1153152,pcm:{}};
  const proxy={start:24.024,end:32.032,firstSample:1153152,lastSample:1537536,pcm:{}};
  const seek=23.88;
  transport.start(original,seek);
  assert.ok(Math.abs(transport.position(0)-seek)<1e-12);
  assert.equal(transport.append(proxy),true);
  const expected=nodes[0].when+(original.lastSample-Math.round(seek*48000))/48000;
  assert.equal(nodes[1].when,expected);
  assert.equal(nodes[1].offset,0);
  context.currentTime=expected;
  assert.equal(transport.position(0),proxy.start);
  assert.equal(transport.contains(original),false);
  transport.stop();
  assert.ok(nodes[1].stopped&&nodes[1].disconnected);
  assert.equal(transport.position(.25),.25);
});

test('pause resumes at the first unsubmitted sample through a queued boundary',()=>{
  const {transport,context,nodes}=study();
  const a={start:0,end:1,firstSample:0,lastSample:48000,pcm:{}};
  const b={start:1,end:2,firstSample:48000,lastSample:96000,pcm:{}};
  transport.start(a,0);transport.append(b);
  context.currentTime=nodes[1].when+.025;
  // The DAC is still playing the previous item, 60 ms behind the submitted cursor.
  context.getOutputTimestamp=()=>({contextTime:context.currentTime-.060,performanceTime:1000});
  assert.ok(Math.abs(transport.position(0)-.965)<1e-10);
  const after=transport.position(0,true);
  assert.equal(Math.round(after*48000),49200);
  transport.stop();transport.start(b,after);
  assert.equal(Math.round(nodes.at(-1).offset*48000),1200);
});

test('a late prefetch freezes the programme at its end until a new range starts',()=>{
  const {transport,context,nodes}=study();
  const first={start:0,end:8.008,firstSample:0,lastSample:384384,pcm:{}};
  const second={start:8.008,end:16.016,firstSample:384384,lastSample:768768,pcm:{}};
  transport.start(first,8);
  context.currentTime=nodes[0].when+.01;
  assert.equal(transport.append(second),false);
  assert.equal(transport.position(0),first.end);
  transport.start(second,second.start);
  assert.ok(nodes[0].stopped&&nodes[0].disconnected);
  assert.equal(transport.position(0),second.start);
});

test('the WAV reader preserves stereo PCM samples and rejects a different payload length',()=>{
  const wav=Buffer.alloc(64);
  wav.write('RIFF',0);wav.writeUInt32LE(56,4);wav.write('WAVEfmt ',8);
  wav.writeUInt32LE(16,16);wav.writeUInt16LE(1,20);wav.writeUInt16LE(2,22);
  wav.writeUInt32LE(48000,24);wav.writeUInt16LE(16,34);
  wav.write('JUNK',36);wav.writeUInt32LE(3,40);
  wav.write('data',48);wav.writeUInt32LE(8,52);
  wav.writeInt16LE(-32768,56);wav.writeInt16LE(8192,58);
  wav.writeInt16LE(0,60);wav.writeInt16LE(32767,62);
  const bytes=Uint8Array.from(wav).buffer;
  const context={bytes,AudioBuffer:class{
    constructor({length,numberOfChannels,sampleRate}){
      assert.equal(sampleRate,48000);
      this.channels=Array.from({length:numberOfChannels},()=>new Float32Array(length));
    }
    getChannelData(i){return this.channels[i];}
  }};
  const channels=vm.runInNewContext(code+'\nprogrammeAudioBuffer(bytes,2).channels',context);
  assert.deepEqual(Array.from(channels[0]),[-1,0]);
  assert.deepEqual(Array.from(channels[1]),[.25,32767/32768]);
  assert.throws(()=>vm.runInNewContext('programmeAudioBuffer(bytes,1)',context),/sample budget/);
});

test('Composited natural end stops at the programme frame and replays from zero',async()=>{
  const rate=30000/1001,end=330/rate,commands=[];
  const app=fs.readFileSync('web/app.js','utf8');
  const functions=app.slice(app.indexOf('async function playPause()'),app.indexOf('function followTimelinePlayhead()'));
  let rawDuration;
  const context={playhead:end,isPlaying:true,state:{},nativeState:{},mixer:{state:'running'},transportClock:null,
    playAt:0,playStart:0,pendingPlayback:null,playbackFrame:null,
    duration:()=>rawDuration,sequenceRate:()=>rate,frameIndex:t=>Math.round(t*rate),
    renderedEnabled:()=>true,renderedClock:()=>end,nativeSelected:()=>false,
    managedMonitorRefusal:()=>false,textMonitorNeedsHdrChoice:()=>false,$:()=>({value:'rendered'}),
    initializeMixer:async()=>{},transportNow:()=>0,showPlaybackAction(){},updateMeter(){},
    recoveryCheckpoint(){},positionPlayhead:()=>commands.push(['position',context.playhead]),
    syncPreview:()=>commands.push([context.isPlaying?'start':'sync']),requestAnimationFrame:()=>1};
  context.stopPlayback=()=>{commands.push(['stop']);context.isPlaying=false;};
  vm.runInNewContext(fs.readFileSync('web/rendered_preview.js','utf8')+functions+`
    renderedEnabled=()=>true;renderedClock=()=>${end};
    globalThis.advance=animate;globalThis.play=playPause;
  `,context);
  for(const duration of [11,end+.004]){
    rawDuration=duration;commands.length=0;
    context.advance();
    assert.equal(context.playhead,end);
    assert.deepEqual(commands,[['stop'],['position',end],['sync']]);
    await context.play();
    assert.equal(context.playhead,0);
    assert.equal(context.isPlaying,true);
    assert.deepEqual(commands,[['stop'],['position',end],['sync'],['start']]);
  }
});
