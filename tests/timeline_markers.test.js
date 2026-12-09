const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');

function node(){
 return {children:[],dataset:{},style:{},value:'',focused:false,
  append(...items){this.children.push(...items);},
  replaceChildren(...items){this.children=items;},
  setAttribute(name,value){this[name]=value;},
  focus(){this.focused=true;},
  showModal(){this.open=true;},close(){this.open=false;},
  querySelector(selector){
   if(selector==='[aria-pressed=true]')return this.children.flatMap(row=>row.children).find(item=>item['aria-pressed']==='true');
   return {offsetWidth:151};
  }};
}

function editor(){
 const elements={timelineScroller:{...node(),scrollLeft:0,clientWidth:400}};
 let id=0;
 const context=vm.createContext({
  document:{getElementById:name=>elements[name]??null,createDocumentFragment:node,createElement:node,
   body:{append(dialog){
    elements[dialog.id]=dialog;
    for(const [,id] of dialog.innerHTML.matchAll(/id="([^"]+)"/g))elements[id]=node();
   }}},
  crypto:{randomUUID:()=>String(++id)},structuredClone,performance,
  renderedEnabled:()=>false,
  noop:()=>{},recordSeek:(...values)=>events.seeks.push(values),recordToast:message=>events.messages.push(message),
  recordSave:()=>events.saves++,previewInvalidated:()=>events.invalidated++
 });
 const events={seeks:[],messages:[],saves:0,invalidated:0};
 for(const path of ['timebase','recovery','markers','app']){
  let source=fs.readFileSync('web/'+path+'.js','utf8');
  if(path==='app')source=source.slice(0,source.lastIndexOf('(async()=>{setup();try{'));
  vm.runInContext(source,context);
 }
 const run=source=>vm.runInContext(source,context);
 run(`
  state={name:'Fractional project',output:{fps:'30000/1001'},tracks:[{id:'video',clips:[]}],markers:[]};
  globalThis.sequenceEnd=60;
  globalThis.invalidateRendered=previewInvalidated;
  renderTimeline=redraw=positionPlayhead=noop;
  syncPreview=(force,scrubbing)=>recordSeek(playhead,force,scrubbing);
  save=recordSave;toast=recordToast;
 `);
 return {run,events,elements,markers:()=>JSON.parse(run('JSON.stringify(state.markers)'))};
}

test('marker edits share project history and leave the clip snapshot intact',()=>{
 const {run,events,elements,markers}=editor();
 run('playhead=atFrame(143);addTimelineMarker()');
 const [original]=markers();
 assert.deepEqual(original,{id:'1',label:'Marker 1',positionTick:572572});
 assert.equal(run('Object.hasOwn(undoStack[0],"tracks")'),false);
 run('snapshot();state.tracks[0].clips.push({id:"unrelated"});save()');
 for(const id of ['timelineMarkerLabel','timelineMarkerTimecode','timelineMarkerMessage'])elements[id]=node();
 elements.timelineMarkerLabel.value='<b>Żółw</b>';
 elements.timelineMarkerTimecode.value='00:00:05:01';
 run('editTimelineMarker({preventDefault:noop})');
 assert.deepEqual(markers(),[{...original,label:'<b>Żółw</b>',positionTick:604604}]);
 assert.equal(run('state.tracks[0].clips[0].id'),'unrelated');
 const moving=markers();
 elements.timelineMarkerTimecode.value='00:00:05:30';
 run('editTimelineMarker({preventDefault:noop})');
 assert.match(elements.timelineMarkerMessage.textContent,/timecode/);
 assert.deepEqual(markers(),moving);
 assert.equal(events.saves,3);
 run('undoStack=JSON.parse(JSON.stringify(undoStack.map(recoveryHistoryEntry)))');
 run('restoreHistory(undoStack,redoStack)');
 assert.deepEqual(markers(),[original]);
 assert.equal(run('state.tracks[0].clips[0].id'),'unrelated');
 run('restoreHistory(undoStack,redoStack)');
 assert.deepEqual(markers(),[original]);
 assert.equal(run('state.tracks[0].clips.length'),0);
 run('restoreHistory(undoStack,redoStack)');
 assert.deepEqual(markers(),[]);
 run('restoreHistory(redoStack,undoStack);restoreHistory(redoStack,undoStack);restoreHistory(redoStack,undoStack)');
 assert.deepEqual(markers(),moving);
 assert.equal(run('state.tracks[0].clips[0].id'),'unrelated');
});

test('ruler grouping, stepping and deleted media leave exact marker positions available',()=>{
 const {run,events,markers}=editor();
 run('playhead=0;addTimelineMarker();playhead=atFrame(3);addTimelineMarker();playhead=atFrame(901);addTimelineMarker()');
 assert.equal(run('timelineRulerMarkers(0,60).children.length'),2);
 assert.equal(run('timelineRulerMarkers(0,60).children[0].className'),'timeline-marker grouped');
 run('zoom=190');
 assert.equal(run('timelineRulerMarkers(0,60).children.length'),3);
 assert.equal(run('timelineRulerMarkers(1,60).children.length'),1);
 const third=markers()[2];
 run('sequenceEnd=3;playhead=0;nextTimelineMarker();nextTimelineMarker();nextTimelineMarker()');
 assert.deepEqual(events.seeks.map(call=>call[0]),[atTick(12012),atTick(third.positionTick)]);
 assert.equal(run('duration()'),3);
 assert.equal(events.saves,3);
 assert.equal(run('undoStack.length'),3);
 assert.equal(run('previousTimelineMarker()'),true);
 assert.equal(run('playhead'),atTick(12012));
 run('state={name:"Other project",tracks:[],output:{fps:60}}');
 assert.equal(run('timelineRulerMarkers(0,60).children.length'),0);
 assert.equal(run('nextTimelineMarker()'),false);
});

test('changing the sequence rate keeps the original marker tick through rename and another jump',()=>{
 const {run,elements,markers}=editor();
 run('playhead=atFrame(1);addTimelineMarker();state.output.fps=24;playhead=0;nextTimelineMarker()');
 assert.equal(run('playhead'),atTick(4004));
 for(const id of ['timelineMarkerLabel','timelineMarkerTimecode','timelineMarkerMessage'])elements[id]=node();
 elements.timelineMarkerLabel.value='Opening';
 elements.timelineMarkerTimecode.value=run('timecode(playhead)');
 run('editTimelineMarker({preventDefault:noop})');
 assert.deepEqual(markers(),[{id:'1',label:'Opening',positionTick:4004}]);
 run('addTimelineMarker()');
 assert.equal(markers()[1].positionTick,4004);
 assert.equal(run('previousTimelineMarker()'),false);
});

test('the marker list selects, jumps and undoes deletion with labels displayed as text',()=>{
 const {run,elements,events,markers}=editor();
 run('playhead=atFrame(30);addTimelineMarker();playhead=atFrame(60);addTimelineMarker();openTimelineMarkers()');
 const list=elements.timelineMarkerList;
 assert.equal(list.children.length,2);
 list.children[0].children[0].onclick();
 elements.timelineMarkerLabel.value='<b>Opening</b> 🦉';
 elements.timelineMarkerForm.onsubmit({preventDefault(){}});
 assert.equal(list.children[0].children[0].children[0].textContent,'<b>Opening</b> 🦉');
 assert.equal(list.children[0].children[0].children[1].textContent,'00:00:01:00');
 elements.jumpTimelineMarker.onclick();
 assert.equal(elements.timelineMarkersDialog.open,false);
 assert.deepEqual(events.seeks.at(-1),[atTick(120120),true,false]);
 assert.equal(events.saves,3);
 run('openTimelineMarkers()');
 elements.removeTimelineMarker.onclick();
 assert.equal(markers().length,1);
 assert.equal(markers()[0].label,'Marker 2');
 run('restoreHistory(undoStack,redoStack)');
 assert.equal(markers()[0].label,'<b>Opening</b> 🦉');
 run('restoreHistory(redoStack,undoStack)');
 assert.equal(markers().length,1);
});

const atTick=tick=>tick/120000;
