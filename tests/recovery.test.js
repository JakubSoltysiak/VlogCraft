const {test}=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
test('draft bridge coalesces while retaining stable snapshots and excludes credentials',async()=>{
 const calls=[];let release;
 const context=vm.createContext({state:{desktop:true,name:'first',tracks:[],output:{},apiKey:'secret'},modified:1,
  playhead:2,zoom:70,selectedId:null,selectedAssetId:null,insTab:'clip',snap:true,useProxies:false,undoStack:[{tracks:[],apiKey:'secret'}],redoStack:[],
  $:id=>({value:id==='playbackEngine'?'native':'960'}),toast:()=>{},
  window:{pywebview:{api:{checkpoint:payload=>{calls.push(JSON.parse(payload));return new Promise(resolve=>release=()=>resolve({epoch:0,sequence:calls.at(-1).sequence,durable:true}));}}}}});
 vm.runInContext(fs.readFileSync('web/rendered_preview.js','utf8')+fs.readFileSync('web/recovery.js','utf8'),context);
 vm.runInContext('recoveryCheckpoint(true)',context);
 await new Promise(resolve=>setImmediate(resolve));
 for(let n=0;n<100;n++){context.state.name='edit'+n;context.modified++;vm.runInContext('recoveryCheckpoint(true)',context);}
 assert.equal(calls.length,1);assert.equal(calls[0].document.name,'first');assert(!JSON.stringify(calls).includes('secret'));
 release();await new Promise(resolve=>setImmediate(resolve));assert.equal(calls.length,2);assert.equal(calls[1].document.name,'edit99');
 release();await vm.runInContext('recoverySettled()',context);
 assert.equal(vm.runInContext('recoveryPending',context),null);assert.equal(vm.runInContext('recoveryFlight',context),null);
 assert.equal(vm.runInContext('recoveryAckSequence',context),101);
});

test('UI-only coalescing retains the latest pending unsaved document',async()=>{
 const calls=[];let release;
 const c=vm.createContext({state:{desktop:true,name:'first',tracks:[],output:{}},modified:1,playhead:0,zoom:70,selectedId:null,selectedAssetId:null,insTab:'clip',snap:true,useProxies:false,undoStack:[],redoStack:[],
  $:()=>({value:'native'}),toast:()=>{},window:{pywebview:{api:{checkpoint:p=>{const message=JSON.parse(p);calls.push(message);return new Promise(resolve=>release=()=>resolve({epoch:0,sequence:message.sequence,durable:true}));}}}}});
 vm.runInContext(fs.readFileSync('web/rendered_preview.js','utf8')+fs.readFileSync('web/recovery.js','utf8'),c);vm.runInContext('recoveryCheckpoint(true)',c);await new Promise(resolve=>setImmediate(resolve));
 c.state.name='unsaved';c.modified=2;vm.runInContext('recoveryCheckpoint(true);playhead=7;recoveryCheckpoint(false)',c);
 c.state.name='later mutation';release();await new Promise(resolve=>setImmediate(resolve));
 assert.equal(calls[1].document.name,'unsaved');assert.equal(calls[1].ui.playhead,7);assert.equal(calls[1].revision,2);assert(calls[1].ui.history);
 release();await vm.runInContext('recoverySettled()',c);
});

test('a failed bridge retains the draft and does not enter an automatic retry loop',async()=>{
 let attempts=0,warnings=0;
 const c=vm.createContext({state:{desktop:true,name:'retain',tracks:[],output:{}},modified:1,playhead:0,zoom:70,selectedId:null,selectedAssetId:null,insTab:'clip',snap:true,useProxies:false,undoStack:[],redoStack:[],
  $:()=>({value:'native'}),toast:()=>warnings++,window:{pywebview:{api:{checkpoint:async p=>{attempts++;if(attempts===1)throw Error('injected');const m=JSON.parse(p);return {epoch:0,sequence:m.sequence,durable:true};}}}}});
 vm.runInContext(fs.readFileSync('web/rendered_preview.js','utf8')+fs.readFileSync('web/recovery.js','utf8'),c);vm.runInContext('recoveryCheckpoint(true)',c);await vm.runInContext('recoverySettled()',c);
 await new Promise(resolve=>setImmediate(resolve));assert.equal(attempts,1);assert.equal(warnings,1);
 assert.equal(JSON.parse(vm.runInContext('recoveryPending.document',c)).name,'retain');
 vm.runInContext('recoveryCheckpoint(false)',c);await vm.runInContext('recoverySettled()',c);assert.equal(attempts,2);
 assert.equal(vm.runInContext('recoveryPending',c),null);
});

test('native gzip history round-trips all eighty snapshots and Unicode',async()=>{
 const c=vm.createContext({CompressionStream,DecompressionStream,Response,Blob,btoa,atob,Uint8Array});
 vm.runInContext(fs.readFileSync('web/rendered_preview.js','utf8')+fs.readFileSync('web/recovery.js','utf8'),c);
 const original=JSON.stringify({undo:Array.from({length:80},(_,n)=>({name:'Łódź '+n,tracks:[{clips:[{id:'c',opacity:n/80}]}],output:{fps:'60000/1001'}})),redo:[]});
 c.input=original;const compressed=await vm.runInContext('recoveryEncodeHistory(input)',c);
 assert.equal(compressed.encoding,'gzip-base64');assert(compressed.data.length<original.length/2);
 c.history=compressed;const restored=await vm.runInContext('recoveryDecodeHistory(history)',c);assert.deepEqual(JSON.parse(JSON.stringify(restored)),JSON.parse(original));
 c.history={encoding:'gzip-base64',data:'invalid!'};await assert.rejects(vm.runInContext('recoveryDecodeHistory(history)',c));
});

test('startup waits for the desktop bridge before acknowledging initial recovery',async()=>{
 const window=new EventTarget(), events=[];
 const c=vm.createContext({window,state:{desktop:true,name:'First edit',tracks:[],output:{}},
  modified:0,playhead:0,zoom:70,selectedId:null,selectedAssetId:null,insTab:'clip',snap:true,useProxies:false,
  undoStack:[],redoStack:[],$:()=>({value:''}),toast:()=>{},
  request:async path=>{events.push(path);return {epoch:2,restore:null};}});
 vm.runInContext(fs.readFileSync('web/rendered_preview.js','utf8')+fs.readFileSync('web/recovery.js','utf8'),c);
 const startup=vm.runInContext('recoveryInitialize()',c);
 await new Promise(resolve=>setImmediate(resolve));
 assert.deepEqual(events,['desktop/recovery']);
 window.pywebview={api:{checkpoint:async payload=>{
  const m=JSON.parse(payload);events.push('checkpoint');assert.equal(m.document.name,'First edit');
  return {durable:true,epoch:m.epoch,sequence:m.sequence};
 }}};
 window.dispatchEvent(new Event('pywebviewready'));await startup;
 assert.deepEqual(events,['desktop/recovery','checkpoint','desktop/recovery/ready']);
 assert.equal(vm.runInContext('recoveryAckSequence',c),1);
});


test('recovery restores project inspector, snap and source controls consistently',async()=>{
 const tabs=['clip','project'].map(tab=>({dataset:{tab},classList:{toggle(name,value){this.active=value}},
  setAttribute(name,value){this[name]=value}}));
 const nodes={programResolution:{value:'960',options:[{value:'960'}]},playbackEngine:{value:'live',options:[{value:'live'},{value:'rendered'}]},previewSource:{value:'auto',options:[{value:'auto'},{value:'original'}]},snapBtn:{classList:{toggle(name,value){this.active=value}},setAttribute(name,value){this[name]=value}}};
 const c=vm.createContext({state:{desktop:true},modified:0,window:{pywebview:{api:{checkpoint:async payload=>{
  const {epoch,sequence}=JSON.parse(payload);return {epoch,sequence,durable:true};}}}},document:{querySelectorAll:()=>tabs},$:id=>nodes[id],
  playhead:0,zoom:70,selectedId:null,selectedAssetId:null,insTab:'clip',snap:true,useProxies:true,undoStack:[],redoStack:[],
  clamp:(v,a,b)=>Math.max(a,Math.min(b,v)),duration:()=>10,redraw:()=>{},nativeQualityOptions:()=>{},positionPlayhead:()=>{},syncPreview:()=>{},toast:()=>{},
  request:async path=>path==='desktop/recovery'?{epoch:4,restore:{insTab:'project',snap:false,useProxies:false,source:'original',engine:'rendered',resolution:'960',playhead:3,undo:[{tracks:[],name:'legacy'}],redo:[]}}:{ready:true}});
 vm.runInContext(fs.readFileSync('web/rendered_preview.js','utf8')+fs.readFileSync('web/recovery.js','utf8'),c);await vm.runInContext('recoveryInitialize()',c);
 assert.equal(c.insTab,'project');assert.equal(c.playhead,3);assert.equal(tabs[1].classList.active,true);
 assert.deepEqual(tabs.map(tab=>tab['aria-pressed']),['false','true']);
 assert.equal(nodes.snapBtn.classList.active,false);assert.equal(nodes.snapBtn['aria-pressed'],'false');assert.equal(nodes.previewSource.value,'original');
 assert.equal(c.undoStack[0].name,'legacy');
});

test('opening Export after renderer recovery reconnects to an active checkpoint job',async()=>{
 const nodes=new Map(),painted=[],polls=[];
 const active={status:'rendering',stage:'checkpoint-verify',percent:45,resumable:true};
 const stopped={status:'cancelled',resumable:true,jobId:'original-export'};
 let job=active;
 const node=id=>{
  if(!nodes.has(id))nodes.set(id,{dataset:{},options:[],hidden:true,querySelector:()=>null,
   add(option){this.options.push(option);},replaceChildren(...options){this.options=options;}});
  return nodes.get(id);
 };
 const c=vm.createContext({$:node,localStorage:{getItem:()=>null},state:{tracks:[],output:{width:3840,height:2160,fps:60,encoder:'libx265'}},
  openModal:()=>{},initColorControls:()=>{},initCapturePrivacy:()=>{},resumeCheckpointExport:()=>{},duration:()=>3,rateOptions:()=>'',renderPoll:null,
  Option:function(label,value){this.value=value;this.dataset={};},toast:message=>assert.fail(message),
  request:async path=>path==='jobs'?{export:job}:path==='encoders'?{libx265:'HEVC'}:{available:true},
  paintExportJob:record=>painted.push(record),beginJobPoll:which=>{polls.push(which);c.renderPoll=1;}});
 vm.runInContext(fs.readFileSync('web/captions.js','utf8')+fs.readFileSync('web/studio.js','utf8'),c);
 c.updateExportWorkflow=()=>{};
 await c.openExport();
 assert.deepEqual(painted,[active]);
 assert.deepEqual(polls,['export']);
 assert.equal(node('cancelRender').hidden,false);
 assert.equal(node('startRender').disabled,true);
 await c.openExport();
 assert.deepEqual(polls,['export']);
 job=stopped;
 await c.openExport();
 assert.equal(painted.at(-1),stopped);
 assert.equal(node('cancelRender').hidden,true);
 assert.equal(node('startRender').disabled,false);
});
