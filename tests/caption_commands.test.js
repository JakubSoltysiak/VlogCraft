const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {captureTimelineClips,editTimeline,captionFrameRange}=require('../web/edit_ops.js');
const {nestEdit}=require('../web/nesting.js');
const {textContentError,visibleModernText}=require('../web/captions.js');

function fixture(fps){
  const sec=frame=>frame/fps;
  const cue=(id,first,last)=>({id,assetId:null,kind:'title',textLayout:'caption',
    text:'Łódź <film> % "Kenya"\nDrugi plan',position:sec(first),start:0,end:sec(last-first),speed:1});
  const footage={id:'video',type:'video',clips:[{id:'scene',assetId:'camera',kind:'video',position:0,start:0,end:sec(20),speed:1}]};
  const lane={id:'caps',type:'video',role:'captions',clips:[cue('first',0,1),cue('adjacent',1,2),cue('after-gap',5,9)]};
  const tracks=[lane,footage],assets=[{id:'camera',kind:'video',duration:30}];
  let serial=0;
  const id=()=>'fresh-'+(++serial);
  const edit=(ids,op,args,input=tracks)=>editTimeline(input,assets,fps,ids,op,args,id);
  const range=clip=>captionFrameRange(clip,fps);
  return {lane,footage,tracks,assets,cue,edit,range,id};
}

for(const fps of [30000/1001,60000/1001,30]){
  test('caption placement is exact and independent at '+fps,()=>{
    const {tracks,lane,footage,cue,edit,range}=fixture(fps);
    assert.deepEqual(lane.clips.map(range),[[0,1],[1,2],[5,9]]);
    const before=structuredClone(tracks);
    assert.throws(()=>edit(['first'],'move',{frames:1}),/overlap.*frame 1/);
    assert.throws(()=>edit(['adjacent'],'trimLeft',{frames:-1}),/overlap/);
    assert.throws(()=>edit(['first'],'trimRight',{frames:-1}),/remain/);
    assert.throws(()=>edit([],'place',{at:15,trackId:footage.id,clip:cue('new',0,1)}),/caption lane/);
    assert.throws(()=>edit([],'place',{at:5,trackId:lane.id,clip:footage.clips[0]}),/regular track/);
    assert.deepEqual(tracks,before);
    assert.deepEqual(edit(['adjacent'],'trimRight',{frames:1}).tracks[0].clips.map(range),[[0,1],[1,3],[5,9]]);
    assert.deepEqual(edit(['scene'],'move',{frames:4}).tracks[0],lane);
    assert.deepEqual(edit(['scene'],'rippleDelete').tracks[0],lane);
  });

  test('caption Duplicate, Paste and explicit ripple use fresh identities at '+fps,()=>{
    const {tracks,lane,footage,assets,edit,range}=fixture(fps);
    const clipboard=captureTimelineClips(tracks,assets,fps,['first']);
    const copy=edit(['adjacent'],'duplicate');
    assert.deepEqual(range(copy.tracks[0].clips.at(-1)),[2,3]);
    assert.notEqual(copy.ids[0],'adjacent');
    assert.throws(()=>edit([],'paste',{clipboard,trackId:footage.id,at:12}),/caption lane/);
    assert.throws(()=>edit(['first'],'duplicate'),/overlap/);
    const pasted=edit([],'paste',{clipboard,at:9});
    assert.notEqual(pasted.ids[0],'first');
    assert.deepEqual(range(pasted.tracks[0].clips.at(-1)),[9,10]);
    const ripple=edit([],'paste',{clipboard,at:6,ripple:true});
    assert.deepEqual(ripple.tracks[0].clips.map(range).sort((a,b)=>a[0]-b[0]),[[0,1],[1,2],[5,6],[6,7],[7,10]]);
    assert.deepEqual(ripple.tracks[1],footage);
    const deleted=edit(['adjacent'],'rippleDelete');
    assert.deepEqual(deleted.tracks[0].clips.map(range),[[0,1],[4,8]]);
    assert.deepEqual(deleted.tracks[1],footage);
    lane.clips[2].locked=true;
    assert.throws(()=>edit(['adjacent'],'rippleDelete'),/Unlock downstream/);
    assert.throws(()=>edit([],'paste',{clipboard,at:6,ripple:true}),/locked/);
  });
}

test('caption lane rejects incompatible linking, nesting and legacy association selections',()=>{
  const fps=30,{tracks,footage,cue,edit,id}=fixture(fps);
  footage.clips.push({...cue('legacy',2,3),textLayout:undefined,captionFor:'scene'});
  assert.throws(()=>edit(['first','scene'],'duplicate'),/legacy caption association/);
  assert.throws(()=>edit(['first','adjacent'],'link'),/unavailable for caption cues/);
  assert.throws(()=>nestEdit(tracks,['first'],'nest',fps,id),/top-level caption lane/);
  assert.throws(()=>edit(['first','nest'],'move',{frames:1},[...tracks,{id:'branch',type:'video',clips:[
    {id:'nest',kind:'sequence',position:0,start:0,end:1,speed:1},
  ]}]),/nested sequences/);
});

test('Unicode and literal punctuation remain plain text and exceeding the cue limit is explicit',()=>{
  assert.equal(textContentError('Łódź <film> % "Kenya"\nDrugi plan',true),'');
  assert.equal(textContentError('🎥'.repeat(4096),true),'');
  assert.match(textContentError('🎥'.repeat(4097),true),/4,096|4096/);
  assert.match(textContentError('Caption\n \nPart two',true),/blank lines/);
  assert.match(textContentError('Caption'+String.fromCharCode(0),true),/control character/);
});

test('burn-off only removes independent captions from accurate-route admission',()=>{
  const {tracks,footage,cue}=fixture(30);
  assert.equal(visibleModernText(tracks,{}),true);
  assert.equal(visibleModernText(tracks,{captionBurnIn:false}),false);
  footage.clips.push({...cue('title',2,3),textLayout:'title'});
  assert.equal(visibleModernText(tracks,{captionBurnIn:false}),true);
  footage.hidden=true;
  assert.equal(visibleModernText(tracks,{captionBurnIn:false}),false);
});

function authoringContext(request){
  const source=(file)=>fs.readFileSync('web/'+file+'.js','utf8');
  let serial=0;
  const nodes={playbackEngine:{value:'interactive'}};
  const context=vm.createContext({structuredClone,crypto:{randomUUID:()=>String(++serial)},requestFixture:request,nodes,
    projectEditState:({name,tracks,output,markers})=>({name,tracks,output,markers}),
    validTimelineMarkerHistory:markers=>markers,timelineMarkerEnd:()=>0});
  vm.runInContext(['edit_ops','timebase','timeline','captions','rendered_preview'].map(source).join('\n')+source('app').split('(async()=>{setup();')[0]+
    `
      state={desktop:true,name:'Caption study',assets:[],tracks:[],output:{fps:'60000/1001'},markers:[]};
      redraw=()=>{};
      invalidateRendered=()=>{};
      jumpToCaption=()=>{};
      showTextClip=()=>{};
      flushSave=async()=>{};
      save=()=>{modified++;};
      sequenceEnd=9;
      globalThis.document={getElementById:id=>nodes[id]};
      globalThis.messages=[];
      toast=value=>messages.push(value);
      request=requestFixture;
    `,context);
  return context;
}

test('subtitle import is one history entry, while cancelled and overlapping imports keep history intact',async()=>{
  let cues=[{first:0,last:1,text:'Pierwszy'},{first:1,last:2,text:'Drugi'}],cancelled=true;
  const calls=[];
  const context=authoringContext(async(path,method,payload)=>{
    calls.push(path);
    if(path==='captions/import')return {cancelled,cues,format:'srt'};
    if(path==='captions/check'){assert.deepEqual(Array.from(payload.tracks[0].clips,c=>c.text),['Pierwszy','Drugi']);return {ok:true};}
    throw Error(path);
  });
  const run=expression=>vm.runInContext(expression,context);
  await run('importCaptions()');assert.equal(run('undoStack.length'),0);
  cancelled=false;
  await run('importCaptions()');assert.equal(run('undoStack.length'),1);
  assert.deepEqual(calls,['captions/import','captions/import','captions/check']);
  const imported=run('JSON.stringify(state.tracks)');
  assert.equal(run('captionLane().clips.length'),2);
  run('restoreHistory(undoStack,redoStack)');assert.equal(run('state.tracks.length'),0);
  run('restoreHistory(redoStack,undoStack)');assert.equal(run('JSON.stringify(state.tracks)'),imported);
  cues=[{first:0,last:2,text:'Overlap'}];
  await run('importCaptions()');assert.equal(run('JSON.stringify(state.tracks)'),imported);
  assert.equal(run('undoStack.length'),1);
  assert.match(context.messages.at(-1),/overlap/);
});

test('a late layout check cannot mutate a newer edit or a reopened project',async()=>{
  let release;
  const context=authoringContext(()=>new Promise(resolve=>{release=resolve;}));
  const run=expression=>vm.runInContext(expression,context);
  const pending=run('addCaption()');run("state={...state,name:'Switched'}");
  release({ok:true});
  await pending;
  assert.equal(run('state.tracks.length'),0);
  assert.equal(run('undoStack.length'),0);
  assert.match(context.messages.at(-1),/project changed/);
});

test('HDR text monitoring requires an explicit Composited choice',()=>{
  const context=authoringContext(()=>({ok:true}));
  const run=expression=>vm.runInContext(expression,context);
  run("accurateTextMonitor=true; hdrMonitorSource=true;");
  assert.equal(run('textMonitorNeedsHdrChoice()'),true);
  run('chooseAutomaticComposited()');
  assert.equal(run('textMonitorNeedsHdrChoice()'),true);
  run('automaticComposited=false');
  assert.equal(run('textMonitorNeedsHdrChoice()'),false);
});
