const {test}=require('node:test');
const assert=require('node:assert/strict');
const {editTimeline}=require('../web/edit_ops.js');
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
  assert.equal(run(linked,['A'],'duplicate',{}).ids.length,2);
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
