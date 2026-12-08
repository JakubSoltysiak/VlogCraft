const {test}=require('node:test');
const assert=require('node:assert/strict');
const {editTimeline,captureTimelineClips,masteringEditGuard,masteringActive}=require('../web/edit_ops.js');
const {nestEdit,playbackTracks}=require('../web/nesting.js');
test('nest, move and expand preserve offsets and child source handles',()=>{
  const input=sequence();
  let uid=0;const makeId=()=>String(++uid);
  const nested=nestEdit(input,['B','C'],'nest',fps,makeId);
  const group=nested.tracks[0].clips[0];assert.equal(group.kind,'sequence');assert.equal(frame(group.position),10);
  const moved=run(nested.tracks,nested.ids,'move',{frames:4}).tracks;
  const expanded=nestEdit(moved,[group.id],'expand',fps,makeId);
  assert.deepEqual(summary(expanded.tracks),[[14,50,60],[24,70,85]]);
  assert.deepEqual(summary(playbackTracks(moved)),[[14,50,60],[24,70,85]]);
});
const fps=30000/1001;
const sec=n=>n/fps;
const frame=t=>Math.round(t*fps);
const assets=[{id:'v',duration:40,kind:'video',hasAudio:true}];
function clip(id,position,start,end){return {id,assetId:'v',kind:'video',position:sec(position),start:sec(start),end:sec(end),speed:1};}
function sequence(){return [{id:'t',type:'video',clips:[clip('A',0,20,30),clip('B',10,50,60),clip('C',20,70,85)]}];}
function run(tracks,ids,op,args){return editTimeline(tracks,assets,fps,ids,op,args);}
function summary(tracks){return tracks[0].clips.map(c=>[frame(c.position),frame(c.start),frame(c.end)]);}
test('roll, slip and slide use distinct source handles and preserve the outer edit',()=>{
  let s=sequence();
  assert.deepEqual(summary(run(s,['B'],'roll',{frames:2}).tracks),[[0,20,30],[10,50,62],[22,72,85]]);
  assert.deepEqual(summary(run(s,['B'],'slip',{frames:-3}).tracks),[[0,20,30],[10,47,57],[20,70,85]]);
  assert.deepEqual(summary(run(s,['B'],'slide',{frames:3}).tracks),[[0,20,33],[13,50,60],[23,73,85]]);
  assert.deepEqual(summary(s),[[0,20,30],[10,50,60],[20,70,85]]);
});
test('insert opens a gap inside a shot and overwrite preserves the tail',()=>{
  const add=clip('new',0,10,13);
  const s=sequence();
  const a=run(s,[],'insert',{at:4,trackId:'t',clip:add}).tracks;
  assert.deepEqual(summary(a).sort((a,b)=>a[0]-b[0]),[[0,20,24],[4,10,13],[7,24,30],[13,50,60],[23,70,85]]);
  const b=run(s,[],'overwrite',{at:8,trackId:'t',clip:add}).tracks;
  assert.deepEqual(summary(b).sort((a,b)=>a[0]-b[0]),[[0,20,28],[8,10,13],[11,51,60],[20,70,85]]);
});
test('separated camera audio follows linked movement, splits and deletes',()=>{
  const s=run(sequence(),['B'],'extractAudio',{}).tracks;
  const v=s[0].clips[1],a=s[1].clips[0];assert.ok(v.audioDetached);assert.equal(a.linkId,v.linkId);
  const moved=run(s,['B'],'move',{frames:2}).tracks;
  assert.equal(frame(moved[1].clips[0].position),12);
  const split=run(moved,['B'],'split',{at:17});assert.equal(split.ids.length,2);
  const right=split.tracks[0].clips.at(-1),audioRight=split.tracks[1].clips.at(-1);
  assert.equal(right.linkId,audioRight.linkId);assert.notEqual(right.linkId,v.linkId);
  assert.equal(run(split.tracks,[right.id],'delete',{}).tracks[1].clips.length,1);
});
test('managed curves follow video through linked edits, clipboard and nesting',()=>{
  const input=sequence(), grade={version:1,enabled:true,luminanceCurveNits:[38,165,440]};
  input[0].clips[1].managedGrade=grade;
  const copied=run(input,['B'],'duplicate',{}).tracks[0].clips.at(-1);
  assert.deepEqual(copied.managedGrade,grade);
  assert.notStrictEqual(copied.managedGrade,grade);
  const nested=nestEdit(input,['B'],'nest',fps,()=> 'nested');
  assert.deepEqual(playbackTracks(nested.tracks).flatMap(t=>t.clips).find(c=>c.managedGrade).managedGrade,grade);
  const extracted=run(input,['B'],'extractAudio',{}).tracks;
  const moved=run(extracted,['B'],'move',{frames:2}).tracks;
  const split=run(moved,['B'],'split',{at:17}).tracks;
  assert.deepEqual(split[0].clips.filter(c=>c.linkId).map(c=>c.managedGrade),[grade,grade]);
  assert.ok(split[1].clips.every(c=>!Object.hasOwn(c,'managedGrade')));
  const payload=captureTimelineClips(extracted,assets,fps,['B'],{cut:true});
  const cut=run(extracted,['B'],'delete',{}).tracks;
  const pasted=run(cut,[],'paste',{clipboard:payload,at:89}).tracks;
  assert.deepEqual(pasted[0].clips.at(-1).managedGrade,grade);
  assert.equal(pasted[0].clips.at(-1).linkId,pasted[1].clips.at(-1).linkId);
  assert.equal(Object.hasOwn(pasted[1].clips.at(-1),'managedGrade'),false);
});
test('lock and handle conflicts reject atomically',()=>{
  const s=sequence();s[0].clips[2].locked=true;const original=structuredClone(s);
  assert.throws(()=>run(s,['B'],'slide',{frames:2}),/locked/);
  assert.deepEqual(s,original);
  assert.throws(()=>run(s,['A','B'],'move',{frames:-2}),/remain/);
  assert.deepEqual(s,original);
});
test('selected clips can link and unlink without changing source times',()=>{
  const linked=run(sequence(),['A','C'],'link',{}).tracks;
  assert.equal(linked[0].clips[0].linkId,linked[0].clips[2].linkId);
  const authored={grade:'warm',look:{blue:[0,.3,.2,.77,1]},lutId:'project-lut',lutStrength:.45};
  Object.assign(linked[0].clips[0],structuredClone(authored));
  const duplicate=run(linked,['A'],'duplicate',{});
  assert.equal(duplicate.ids.length,2);
  const copy=duplicate.tracks[0].clips.find(c=>c.id===duplicate.ids[0]);
  for(const [key,value] of Object.entries(authored))assert.deepEqual(copy[key],value);
  copy.look.blue[1]=.9;
  assert.equal(linked[0].clips[0].look.blue[1],.3);
  const independent=run(linked,['A'],'unlink',{}).tracks;
  assert.equal(run(independent,['A'],'delete',{}).tracks[0].clips.length,2);
});

const photo={id:'p',kind:'image'};
const music={id:'music',kind:'audio',duration:40,hasAudio:true};
function place(tracks,at,command='insert',extra={}){
  let id=0;
  return editTimeline(tracks,[...assets,photo,music],fps,[],command,{
    at,trackId:'t',clip:{...clip('photo'+at,0,0,5*fps),assetId:photo.id,kind:'image'},...extra,
  },()=>`insert-${++id}`);
}
const starts=t=>Object.fromEntries(t.clips.map(c=>[c.id,frame(c.position)]));

test('append and free placement preserve existing positions, while ripple opens five seconds in frames',()=>{
  const input=sequence(),span=frame(5);
  assert.deepEqual(starts(place(input,10,'append').tracks[0]),{A:0,B:10,C:20,photo10:35});
  assert.deepEqual(starts(place(input,10,'place').tracks[0]),{A:0,B:10,C:20,photo10:10});
  assert.deepEqual(starts(place(input,0).tracks[0]),{A:span,B:10+span,C:20+span,photo0:0});
  assert.deepEqual(starts(place(input,10).tracks[0]),{A:0,B:10+span,C:20+span,photo10:10});
  assert.deepEqual(starts(place(input,35).tracks[0]),{A:0,B:10,C:20,photo35:35});
  const once=place(input,10).tracks;
  const again=place(once,10,'insert',{clip:{...once[0].clips.at(-1),id:'another'}}).tracks;
  assert.deepEqual(starts(again[0]),{A:0,B:10+2*span,C:20+2*span,photo10:10+span,another:10});
  assert.deepEqual(starts(input[0]),{A:0,B:10,C:20});
});

function withSoundtrack(){
  let s=run(sequence(),['B'],'extractAudio',{}).tracks;
  s=run(s,['C'],'extractAudio',{}).tracks;
  s.push({id:'music',type:'audio',clips:[{...clip('track',0,20,80),assetId:'music',kind:'audio'}]});
  return s;
}

test('ripple splits separated camera audio with its video and leaves independent audio fixed',()=>{
  const input=withSoundtrack(),original=structuredClone(input),span=frame(5);
  const {tracks:[video,audio,soundtrack],changed}=place(input,14);
  const head=video.clips[1],tail=video.clips.find(c=>c.id.startsWith('insert-'));
  const audioHead=audio.clips[0],audioTail=audio.clips.find(c=>c.id.startsWith('insert-'));
  assert.equal(head.end,tail.start);
  assert.equal(frame(tail.start),54);
  assert.equal(tail.end,original[0].clips[1].end);
  assert.equal(frame(tail.position),14+span);
  assert.deepEqual([audioHead.position,audioHead.start,audioHead.end,audioHead.linkId],[head.position,head.start,head.end,head.linkId]);
  assert.deepEqual([audioTail.position,audioTail.start,audioTail.end,audioTail.linkId],[tail.position,tail.start,tail.end,tail.linkId]);
  assert.notEqual(head.linkId,tail.linkId);
  assert.equal(frame(audio.clips[1].position),20+span);
  assert.deepEqual([...changed.keys()],[video.id,audio.id]);
  assert.deepEqual(soundtrack,original[2]);
  assert.deepEqual(input,original);
});

test('ripple rejects locked, inconsistent, unavailable, nested or colliding edits atomically',()=>{
  const trials=[
    [s=>{s[1].locked=true;},/locked/],
    [s=>{s[1].clips[0].locked=true;},/locked/],
    [s=>{s[1].clips[0].position=sec(15);},/separate linked/],
    [s=>{s[1].clips[0].start+=.001;},/Align the linked camera audio/],
    [s=>{s[1].clips.shift();},/separate linked/],
    [s=>{s[1].clips.push({...clip('bed',170,0,24),assetId:'music',kind:'audio'});},/overlap/],
    [s=>{s[0].clips[1].fadeIn=1;},/fade or wipe/],
    [s=>{s[0].clips.at(-1).kind='sequence';},/Expand the sequence/],
  ];
  for(const [mutate,message] of trials){
    const input=withSoundtrack();mutate(input);
    const original=structuredClone(input);
    assert.throws(()=>place(input,14),message);
    assert.deepEqual(input,original);
  }
  const input=withSoundtrack();
  assert.throws(()=>place(input,14,'insert',{removed:new Set(['p'])}),/Restore or relink/);
  assert.throws(()=>place(input,14,'insert',{trackId:'music'}),/compatible stream/);
});

test('a downstream transition moves intact and insertion through its cut or handles is rejected',()=>{
  const input=withSoundtrack(),span=frame(5);
  input[0].clips[2].transitionIn={from:'B',kind:'dissolve',frames:6,audio:'equal-power'};
  const original=structuredClone(input);
  const {tracks:[video]}=place(input,11);
  const outgoing=video.clips.find(c=>c.id.startsWith('insert-'));
  const incoming=video.clips.find(c=>c.id==='C');
  assert.equal(incoming.transitionIn.from,outgoing.id);
  assert.equal(frame(incoming.position),20+span);
  assert.equal(frame(outgoing.position+outgoing.end-outgoing.start),20+span);
  for(const at of [18,20,22])assert.throws(()=>place(input,at),/transition/);
  assert.deepEqual(input,original);
});

const clipboardAssets=[...assets,photo,music];
function clipboardFixture(){
  const tracks=withSoundtrack();
  Object.assign(tracks[0].clips[1],{opacity:.7,grade:'warm',look:{red:[0,.6,.4,.7,1]},lutId:'project-lut',lutStrength:.5,keys:{scale:[{time:.25,value:1.2,mode:'smooth'}]}});
  tracks[0].clips.push({...clip('still',45,0,15),assetId:photo.id,kind:'image'});
  tracks.push({id:'overlay',type:'video',name:'Overlay',clips:[]});
  return tracks;
}
function capture(tracks,ids,options){
  return captureTimelineClips(tracks,clipboardAssets,fps,ids,options);
}
function paste(tracks,clipboard,at,options){
  return editTimeline(tracks,clipboardAssets,fps,[],'paste',{clipboard,at,...options});
}

test('clipboard anchors the earliest selection to the playhead with fresh clip and link identities',()=>{
  const input=clipboardFixture(),original=structuredClone(input);
  const payload=capture(input,['still','B']);
  const first=paste(input,payload,79);
  const second=paste(first.tracks,payload,160);
  const video=first.tracks[0].clips.at(-2),still=first.tracks[0].clips.at(-1),audio=first.tracks[1].clips.at(-1);
  assert.equal(video.position,sec(79));
  assert.equal(audio.position,sec(79));
  assert.equal(still.position,sec(114));
  assert.equal(video.linkId,audio.linkId);
  assert.notEqual(video.linkId,input[0].clips[1].linkId);
  assert.notEqual(video.linkId,second.tracks[0].clips.at(-2).linkId);
  assert.deepEqual(video,{...input[0].clips[1],id:video.id,linkId:video.linkId,position:sec(79)});
  assert.deepEqual(audio,{...input[1].clips[0],id:audio.id,linkId:video.linkId,position:sec(79)});
  assert.equal(still.assetId,photo.id);
  assert.equal(new Set([...first.ids,...second.ids]).size,6);
  assert.deepEqual(second.tracks[2],original[2]);
  assert.deepEqual(input,original);
  video.keys.scale[0].value=2;
  assert.equal(second.tracks[0].clips.at(-2).keys.scale[0].value,1.2);
  assert.equal(input[0].clips[1].keys.scale[0].value,1.2);
});

test('clipboard placement uses the compatible destination and rejects locks and overlaps atomically',()=>{
  const input=clipboardFixture();
  const payload=capture(input,['still']);
  const result=paste(input,payload,10,{trackId:'overlay'});
  assert.deepEqual(result.tracks[3].clips,[{...input[0].clips.at(-1),id:result.ids[0],position:sec(10)}]);
  input[3].locked=true;
  const original=structuredClone(input);
  assert.throws(()=>paste(input,payload,5),/overlap.*Choose another playhead/);
  assert.throws(()=>paste(input,payload,10,{trackId:'music'}),/same type/);
  assert.throws(()=>paste(input,payload,10,{trackId:'overlay'}),/locked/);
  assert.throws(()=>paste(input,payload,80,{removed:new Set(['p'])}),/Restore or relink/);
  assert.deepEqual(input,original);
});

test('clipboard preserves a complete transition and caption association and rejects a partial selection',()=>{
  const input=clipboardFixture(),[video,audio,,overlay]=input;
  video.clips[2].transitionIn={from:'B',kind:'dissolve',frames:6,ease:'smooth',audio:'equal-power'};
  overlay.clips.push({...clip('caption',10,0,10),kind:'title',assetId:null,text:'A caption',captionFor:'B'});
  assert.throws(()=>capture(input,['C']),/both clips.*transition/);
  assert.throws(()=>capture(input,['C','B'],{cut:true}),/caption and its associated clip/);
  const payload=capture(input,['B','C','caption']);
  const result=paste(input,payload,110);
  const [outgoing,incoming]=result.tracks[0].clips.slice(-2);
  assert.deepEqual(incoming.transitionIn,{...video.clips[2].transitionIn,from:outgoing.id});
  assert.equal(result.tracks[1].clips.at(-2).linkId,outgoing.linkId);
  assert.equal(result.tracks[1].clips.at(-1).linkId,incoming.linkId);
  assert.equal(result.tracks[3].clips.at(-1).captionFor,outgoing.id);
  assert.equal(result.tracks[3].clips.at(-1).position,sec(110));
  assert.throws(()=>editTimeline(input,clipboardAssets,24,[],'paste',{clipboard:payload,at:110}),/current sequence frame rate/);
  audio.locked=true;
  assert.doesNotThrow(()=>capture(input,['B','C','caption']));
  assert.throws(()=>capture(input,['B','C','caption'],{cut:true}),/locked/);
});

test('ripple paste opens one span across the copied tracks and splits existing linked clips atomically',()=>{
  const input=clipboardFixture(),original=structuredClone(input);
  const payload=capture(input,['B','still']);
  const result=paste(input,payload,14,{ripple:true});
  const [video,audio,soundtrack]=result.tracks;
  const videoTail=video.clips.find(c=>frame(c.position)===64);
  const audioTail=audio.clips.find(c=>frame(c.position)===64);
  assert.equal(frame(videoTail.start),54);
  assert.equal(audioTail.start,videoTail.start);
  assert.equal(audioTail.linkId,videoTail.linkId);
  assert.notEqual(videoTail.linkId,input[0].clips[1].linkId);
  assert.equal(frame(video.clips.find(c=>c.id===result.ids[1]).position),49);
  assert.deepEqual(soundtrack,original[2]);
  assert.deepEqual(input,original);
  input[1].locked=true;
  assert.throws(()=>paste(input,capture(input,['still']),14,{ripple:true}),/locked/);
  assert.deepEqual(input[0],original[0]);
});

test('clipboard rejects unsupported or unlinked camera media without dropping a component',()=>{
  const input=clipboardFixture();
  input[0].clips[0].kind='sequence';
  assert.throws(()=>capture(input,['A','still']),/Expand nested sequences/);
  assert.throws(()=>capture(input,['still','other']),/selection changed/);
  delete input[0].clips[1].linkId;
  assert.throws(()=>capture(input,['B']),/Link the separated camera audio/);
});

test('clipboard UI commands take one edit snapshot for cut and paste, and clear after a project switch',()=>{
  const fs=require('node:fs'),vm=require('node:vm');
  const original=clipboardFixture(),snapshots=[],messages=[];
  const context=vm.createContext({structuredClone,state:{tracks:structuredClone(original),assets:clipboardAssets,output:{}},
    selectedId:'B',playhead:sec(80),autoAppendMedia:true,sequenceRate:()=>fps,frameIndex:frame,
    uid:()=>crypto.randomUUID().replaceAll('-',''),sel:()=>null,redraw:()=>{},save:()=>{},toast:message=>messages.push(message)});
  context.snapshot=()=>snapshots.push(structuredClone(context.state.tracks));
  for(const name of ['edit_ops','edit_commands','clip_clipboard'])vm.runInContext(fs.readFileSync(`web/${name}.js`,'utf8'),context);
  assert.equal(context.copyTimelineClips(),true);
  assert.equal(snapshots.length,0);
  assert.match(messages.at(-1),/including 1 linked clip/);
  context.state.tracks[1].locked=true;
  assert.equal(context.cutTimelineClips(),false);
  assert.equal(snapshots.length,0);
  assert.match(messages.at(-1),/locked/);
  context.state.tracks[1].locked=false;
  assert.deepEqual(context.state.tracks,original);
  assert.equal(context.cutTimelineClips(),true);
  assert.equal(snapshots.length,1);
  assert.deepEqual(snapshots[0],original);
  assert.equal(context.state.tracks[0].clips.some(c=>c.id==='B'),false);
  assert.equal(context.state.tracks[1].clips.length,1);
  assert.equal(context.pasteTimelineClips(),true);
  assert.equal(snapshots.length,2);
  assert.equal(snapshots[1][1].clips.length,1);
  assert.deepEqual(context.state.tracks[2],original[2]);
  context.invalidateTimelineClipboard();
  assert.equal(context.pasteTimelineClips(),false);
  assert.match(messages.at(-1),/cleared after switching projects/);
  assert.equal(snapshots.length,2);
});

test('linked audio separation and splitting retain clip mastering independently of manual edits',()=>{
  const input=sequence(), source=input[0].clips[0];
  const recipe={version:1,normalization:{gainDb:4},compressor:{ratio:2,makeupDb:0}};
  source.mastering=recipe;
  source.keys={volume:[{time:sec(22),value:.55,mode:'linear'}]};
  let id=0;const makeId=()=>String(++id);
  const separated=editTimeline(input,assets,fps,['A'],'extractAudio',{},makeId);
  const [picture,sound]=separated.tracks.map(t=>t.clips[0]);
  assert.equal(picture.mastering,undefined);
  assert.deepEqual(sound.mastering,recipe);
  assert.equal(picture.linkId,sound.linkId);
  const split=editTimeline(separated.tracks,assets,fps,['A'],'split',{at:5},makeId);
  const sounds=split.tracks[1].clips;
  assert.equal(sounds.length,2);
  assert.ok(sounds.every(c=>c.mastering.normalization.gainDb===4&&c.keys.volume[0].value===.55));
  assert.deepEqual(source.mastering,recipe);
});

test('clipboard placement rejects double normalization before taking a history snapshot',()=>{
  const fs=require('node:fs'),vm=require('node:vm');
  const input=clipboardFixture(),snapshots=[],messages=[];
  const copied=input[0].clips.find(c=>c.id==='B');
  copied.mastering={version:1,normalization:{gainDb:4}};
  input[0].mastering={version:1,normalization:{gainDb:0,enabled:false}};
  const context=vm.createContext({structuredClone,state:{tracks:structuredClone(input),assets:clipboardAssets,output:{}},
    selectedId:'B',playhead:sec(80),autoAppendMedia:true,sequenceRate:()=>fps,frameIndex:frame,
    uid:()=>crypto.randomUUID().replaceAll('-',''),sel:()=>null,redraw:()=>{},save:()=>{},toast:message=>messages.push(message)});
  context.snapshot=()=>snapshots.push(structuredClone(context.state.tracks));
  for(const name of ['edit_ops','edit_commands','clip_clipboard'])vm.runInContext(fs.readFileSync('web/'+name+'.js','utf8'),context);
  assert.equal(context.copyTimelineClips(),true);
  context.state.tracks[0].mastering={version:1,normalization:{gainDb:2}};
  const before=structuredClone(context.state.tracks);
  assert.equal(context.pasteTimelineClips(),false);
  assert.deepEqual(context.state.tracks,before);
  assert.equal(snapshots.length,0);
  assert.match(messages.at(-1),/Bypass normalization/);
  context.state.tracks[0].mastering.normalization.enabled=false;
  assert.equal(context.pasteTimelineClips(),true);
  assert.equal(snapshots.length,1);
  assert.ok(masteringActive(context.state));
});

test('inactive settings keep legacy layouts while active mastering rejects nested or wider sources',()=>{
  const input=sequence();
  const output={mastering:{version:1,limiter:{ceilingDbtp:-1,enabled:false}}};
  const surround=assets.map(asset=>({...asset,audioChannels:6,audioChannelLayout:'5.1'}));
  assert.doesNotThrow(()=>masteringEditGuard(input,output,surround));
  delete output.mastering.limiter.enabled;
  assert.throws(()=>masteringEditGuard(input,output,surround),/mono or stereo/);
  let id=0;const nested=nestEdit(input,['B','C'],'nest',fps,()=>String(++id));
  assert.throws(()=>masteringEditGuard(nested.tracks,output,assets),/Bypass mastering before nesting/);
});
