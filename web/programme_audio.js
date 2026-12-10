/* Play original timeline PCM on one clock while preview picture ranges change. */
const programmeSampleRate=48000;

function programmeAudioBuffer(bytes,count){
  const view=new DataView(bytes);
  const tag=offset=>String.fromCharCode(...new Uint8Array(bytes,offset,4));
  if(bytes.byteLength<44||tag(0)!=='RIFF'||tag(8)!=='WAVE')throw Error('Invalid programme PCM');
  let validFormat=false;
  for(let offset=12;offset+8<=bytes.byteLength;){
    const name=tag(offset),size=view.getUint32(offset+4,true);
    offset+=8;
    if(offset+size>bytes.byteLength)break;
    if(name==='fmt '&&size>=16){
      validFormat=view.getUint16(offset,true)===1&&view.getUint16(offset+2,true)===2&&
        view.getUint32(offset+4,true)===programmeSampleRate&&view.getUint16(offset+14,true)===16;
    }
    if(name==='data'&&validFormat&&size===count*4){
      const buffer=new AudioBuffer({numberOfChannels:2,length:count,sampleRate:programmeSampleRate});
      for(let channel=0;channel<2;channel++){
        const samples=buffer.getChannelData(channel);
        for(let i=0;i<count;i++)samples[i]=view.getInt16(offset+i*4+channel*2,true)/32768;
      }
      return buffer;
    }
    offset+=size+(size%2);
  }
  throw Error('Programme PCM sample budget was incomplete');
}

class ProgrammeAudioTransport {
  constructor(context,output){
    this.context=context;this.output=output;this.scheduled=[];
  }
  schedule(item,sample,when){
    const node=this.context.createBufferSource();
    node.buffer=item.pcm;node.connect(this.output);
    node.onended=()=>node.disconnect();
    const offset=(sample-item.firstSample)/programmeSampleRate;
    node.start(when,offset);
    this.scheduled.push({firstSample:item.firstSample,lastSample:item.lastSample,sample,when,node,
      start:item.start,end:item.end,until:when+(item.lastSample-sample)/programmeSampleRate});
  }
  start(item,at){
    this.stop();
    const sample=Math.min(item.lastSample-1,Math.max(item.firstSample,Math.round(at*programmeSampleRate)));
    // Leave three 128-frame Web Audio render quanta to submit the start time.
    const when=Math.ceil((this.context.currentTime+.008)*programmeSampleRate)/programmeSampleRate;
    this.schedule(item,sample,when);
  }
  append(item){
    const previous=this.scheduled.at(-1);
    if(!previous||item.firstSample!==previous.lastSample||this.context.currentTime>=previous.until)return false;
    this.schedule(item,item.firstSample,previous.until);
    return true;
  }
  contains(item){
    return this.scheduled.some(range=>range.firstSample===item.firstSample);
  }
  position(fallback,submitted=false){
    if(!this.scheduled.length)return fallback;
    // Display follows audible output. A resume must continue after the samples
    // already submitted to the endpoint, including those still in hardware buffers.
    const stamp=submitted?null:this.context.getOutputTimestamp?.();
    const now=stamp?.performanceTime?Math.min(this.context.currentTime,
      stamp.contextTime+Math.max(0,performance.now()-stamp.performanceTime)/1000):this.context.currentTime;
    while(this.scheduled.length>1&&now>=this.scheduled[0].until)this.scheduled.shift();
    const range=this.scheduled[0];
    if(now>=range.until)return range.end;
    const elapsed=Math.max(0,now-range.when)*programmeSampleRate;
    const fraction=(range.sample-range.firstSample+elapsed)/(range.lastSample-range.firstSample);
    return range.start+fraction*(range.end-range.start);
  }
  stop(){
    for(const {node} of this.scheduled){
      node.onended=null;node.stop();node.disconnect();
    }
    this.scheduled=[];
  }
}
