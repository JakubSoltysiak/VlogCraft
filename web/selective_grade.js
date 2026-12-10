// Display-linear Rec.2020 controls. Each alteration stays in the grade dialog's draft.
const selectBands=['global','shadows','midtones','highlights'];
const selectLimits={};
for(const band of selectBands)for(const ch of 'rgb')selectLimits[band+'_'+ch]=[-4,4,0];
Object.assign(selectLimits,{localEV:[-4,4,0],strength:[0,1,1],yLo:[-16,100,0],yHi:[-16,100,10],
  ySoft:[0,16,0],rbLo:[-100,100,-10],rbHi:[-100,100,10],rbSoft:[0,16,0],cx:[0,1,.5],cy:[0,1,.5],
  rx:[.001,2,.4],ry:[.001,2,.4],feather:[0,1,.1]});
const selectionLabels={localEV:'Local exposure (stops)',strength:'Correction strength',yLo:'Minimum linear luminance',
  yHi:'Maximum linear luminance',ySoft:'Luminance softness',rbLo:'Minimum red minus blue',rbHi:'Maximum red minus blue',
  rbSoft:'Colour softness',cx:'Ellipse centre X',cy:'Ellipse centre Y',rx:'Horizontal radius',ry:'Vertical radius',feather:'Inward feather'};
const emptySelective=()=>({values:{},keys:{},flags:{}});
function selectiveIsActive(s){
  const changed=k=>(s.keys[k]?.map(p=>p[1])??[s.values[k]??selectLimits[k][2]]).some(v=>v!==selectLimits[k][2]);
  return (s.flags.wheels!==false&&Object.keys(selectLimits).some(k=>k.includes('_')&&changed(k)))||
    (s.flags.local&&changed('localEV'));
}
function selectiveValue(s,k,tick){
  const pts=s.keys[k];if(!pts?.length)return s.values[k]??selectLimits[k][2];
  if(tick<=pts[0][0])return pts[0][1];
  for(let i=1;i<pts.length;i++)if(tick<pts[i][0]){
    const [a,x]=pts[i-1],[b,y]=pts[i];return x+(y-x)*(tick-a)/(b-a);
  }
  return pts.at(-1)[1];
}
function setupSelectiveGrade(root,target,api){
  const {clip}=target;
  const tick=()=>Math.round(120000*(clip.start+(programmeFrame(playhead)-frameIndex(clip.position))/sequenceRate()*(clip.speed??1)));
  const el=(tag,attrs,parent=root)=>{const n=document.createElement(tag);for(const [k,v] of Object.entries(attrs||{})){
    if(k==='text')n.textContent=v;else if(k==='class')n.className=v;else n.setAttribute(k,v);
  }parent.append(n);return n;};
  const section=title=>{const box=el('details',{class:'grade-section selective-controls'});el('summary',{text:title},box);return box;};
  const label=(title,parent)=>el('label',{class:'selective-field',text:title},parent);
  const btn=(title,parent,fn)=>{const n=el('button',{type:'button',class:'button secondary',text:title},parent);n.onclick=fn;return n;};
  const select=(title,parent,options)=>{const n=el('select',{},label(title,parent));for(const [v,t] of options)n.add(new Option(t,v));return n;};
  const note=(s,p)=>el('p',{class:'grade-note',text:s},p);
  let value=null, matchSerial=0, matchJob=null, matchProposal=null, matchView=null,order=0;
  const src=()=>value??emptySelective(),edit=()=>value??=emptySelective();
  const inputs=new Map(),checks=new Map();
  const wheels=section('Colour wheels and keyframes');
  const band=select('Tonal range',wheels,selectBands.map(k=>[k,k[0].toUpperCase()+k.slice(1)]));
  band.value='global';
  const pad=el('canvas',{width:124,height:124,class:'grade-wheel','aria-label':'Colour wheel. Use the channel fields below for keyboard edits.'},wheels);
  const keywrite=el('input',{type:'checkbox'},label('Write a key at this source frame',wheels));
  const keyReadout=note('',wheels);
  function invalidateMatch(){matchSerial++;if(matchJob)cancelRenderedOperation(matchJob);matchJob=null;matchProposal=null;}
  const setNum=(k,x)=>{
    const [lo,hi]=selectLimits[k];
    if(!Number.isFinite(x)||x<lo||x>hi)throw Error('Value must be between '+lo+' and '+hi);
    const s=edit(),at=Math.max(0,tick());
    if(keywrite.checked||s.keys[k]){
      const points=(s.keys[k]??[]).filter(p=>p[0]!==at);
      if(points.length>=32)throw Error('A control supports up to 32 keys');
      points.push([at,x]);s.keys[k]=points.sort((a,b)=>a[0]-b[0]);
    }else s.values[k]=x;
  };
  function field(k,title,p){
    const row=label(title,p),n=el('input',{type:'number',step:'any'},row);
    const resolve=()=>k.length===1?band.value+'_'+k:k;
    const key=resolve(),[lo,hi]=selectLimits[key];n.min=lo;n.max=hi;
    n.onchange=()=>{try{setNum(resolve(),n.valueAsNumber);invalidateMatch();refresh();api.change();}catch(e){n.reportValidity();message.textContent=e.message;refresh();}};
    const del=btn('Remove key',row,()=>{const name=resolve(),s=edit(),pts=s.keys[name]?.filter(p=>p[0]!==tick());
      if(pts?.length)s.keys[name]=pts;else delete s.keys[name];invalidateMatch();refresh();api.change();});
    inputs.set(n,{resolve,del});
  }
  function toggle(key,title,p){
    const n=el('input',{type:'checkbox'},label(title,p));checks.set(key,n);
    n.onchange=()=>{edit().flags[key]=n.checked;invalidateMatch();refresh();api.change();};
  }
  toggle('wheels','Enable wheels',wheels);
  for(const [c,name] of [['r','Red stops'],['g','Green stops'],['b','Blue stops']])field(c,name,wheels);
  btn('Reset selected range and its keys',wheels,()=>{const s=edit();for(const c of 'rgb'){
    delete s.values[band.value+'_'+c];delete s.keys[band.value+'_'+c];}invalidateMatch();refresh();api.change();});
  const local=section('Secondary correction and mask');
  for(const [k,t] of [['local','Enable local correction'],['qualifier','Use luminance and colour limits'],
    ['ellipse','Use programme-frame ellipse'],['invert','Invert combined selection']])toggle(k,t,local);
  for(const [k,t] of Object.entries(selectionLabels))field(k,t,local);
  const view=el('input',{type:'checkbox',id:'managedSelectionView'},label('Show selection in Preview draft',local));
  view.onchange=()=>{edit();api.change();};
  btn('Reset secondary and mask',local,()=>{const s=edit();for(const k of Object.keys(selectionLabels)){delete s.values[k];delete s.keys[k];}
    for(const k of ['local','ellipse','qualifier','invert'])delete s.flags[k];view.checked=false;invalidateMatch();refresh();api.change();});
  const lib=section('Creative presets');
  const builtins={neutral:['Neutral · keep technical camera interpretation',{}],warm:['Warm midtones · gentle amber balance',{midtones_r:.14,midtones_b:-.14}],
    cool:['Cool shadows · gentle blue balance',{shadows_r:-.12,shadows_b:.16}]};
  const choices=select('Preset',lib,Object.entries(builtins).map(([k,v])=>[k,v[0]]));
  note('Loading edits the draft. A user preset’s embedded LUT is added to the project library. Camera interpretation is unchanged.',lib);
  const presetName=el('input',{maxlength:64,placeholder:'Name'},label('New user preset',lib));
  const presetApi=(operation,extra={})=>request('grade/presets','POST',{...gradeOwner(),operation,...extra});
  async function refreshNames(){const reply=await presetApi('list');if(!api.current())return;
    for(const o of [...choices.options])if(o.value.startsWith('user:'))o.remove();
    for(const n of reply.names)choices.add(new Option(n,'user:'+n));}
  const run=fn=>async()=>{try{await fn();}catch(error){if(api.current())message.textContent=error.message;}};
  btn('Load into draft',lib,run(async()=>{
    const k=choices.value;
    if(k.startsWith('user:')){
      const res=await presetApi('load',{name:k.slice(5)});if(!api.current())return;
      Object.assign(state.luts??={},res.luts);api.load(res.grade);
    }else api.load({version:3,enabled:k!=='neutral',luminanceCurveNits:[18,100,400],rgbCurves:{},lut:null,
      selective:{...emptySelective(),values:{...builtins[k][1]}}});
  }));
  btn('Save draft as preset',lib,run(async()=>{await presetApi('save',{name:presetName.value,grade:api.read()});await refreshNames();}));
  btn('Remove user preset',lib,run(async()=>{if(!choices.value.startsWith('user:'))throw Error('Choose a user preset');
    await presetApi('remove',{name:choices.value.slice(5)});await refreshNames();}));
  lib.ontoggle=()=>{if(lib.open)void run(refreshNames)();};
  const matching=section('Match a reference shot');
  const other=state.tracks.filter(t=>t.type==='video'&&!t.hidden).flatMap(t=>t.clips.filter(c=>c.id!==clip.id&&['image','video'].includes(c.kind)));
  const ref=select('Reference shot',matching,other.map(c=>[c.id,assetById(c.assetId)?.name||c.name||c.id]));
  const frame=el('input',{type:'number',step:1,min:0},label('Reference project frame',matching));
  const refChanged=()=>{invalidateMatch();frame.value=frameIndex(other.find(c=>c.id===ref.value)?.position??0);};
  ref.onchange=refChanged;refChanged();frame.onchange=invalidateMatch;
  note('Compare lit-pixel RGB medians of the two isolated shots in linear Rec.2020. A match is most useful for similar compositions. The target uses the playhead frame.',matching);
  const mix=el('input',{type:'range',min:0,max:1,step:.01,value:1},label('Proposal strength',matching));
  async function stats(cid,f,serial){
    matchView??=crypto.randomUUID();
    const op=matchJob={owner:[matchView,++order],controller:new AbortController(),id:null};
    const live=()=>api.current()&&serial===matchSerial&&!op.controller.signal.aborted;
    let r=await request('preview','POST',{...previewContext(),clipId:cid,frame:f,width:160,mode:'statistics',foreground:true,owner:op.owner,proxies:false});
    op.id=r.id;if(!live()){cancelRenderedOperation(op);throw Error('Match superseded');}
    while(['queued','rendering'].includes(r.status)){r=await request('preview/status?id='+r.id+'&wait=1','GET',null,op.controller.signal);if(!live())throw Error('Match superseded');}
    if(r.status!=='ready')throw responseError(r,'Could not sample this shot');
    const res=await fetch(r.url,{signal:op.controller.signal});if(!res.ok)throw Error('Could not read local statistics');return (await res.json()).median;
  }
  const calculate=btn('Calculate proposal',matching,run(async()=>{
    invalidateMatch();const serial=matchSerial;
    await gradeAtRevision(gradeContext());
    const a=await stats(ref.value,frame.valueAsNumber,serial),b=await stats(clip.id,programmeFrame(playhead),serial);
    if(!api.current()||serial!==matchSerial)return;
    const initial=structuredClone(api.saved.selective??emptySelective());
    if(Object.keys(initial.keys).some(k=>k.startsWith('global_')))throw Error('Matching requires static global stops.');
    matchProposal={initial,delta:a.map((v,i)=>Math.log2(v/b[i]))};
    if(matchProposal.delta.some(v=>!Number.isFinite(v)))throw Error('Insufficient signal for a colour match');
    proposal();message.textContent='Proposal in draft. Compare saved and draft, adjust strength, then Apply or Cancel.';
  }));calculate.disabled=!other.length;
  function proposal(){if(!matchProposal)return;
    const {initial,delta}=matchProposal,s=structuredClone(initial);s.flags.wheels=true;
    for(const [i,ch] of [...'rgb'].entries()){
      const k='global_'+ch;s.values[k]=Math.max(-4,Math.min(4,(initial.values[k]??0)+mix.valueAsNumber*delta[i]));
    }
    const m=matchProposal;api.load({...structuredClone(api.saved),version:3,enabled:true,
      rgbCurves:api.saved.rgbCurves??{},lut:api.saved.lut??null,selective:s});matchProposal=m;
  }
  mix.oninput=proposal;
  const message=el('p',{role:'status',class:'grade-note'},root);
  function refresh(){
    const s=src();
    for(const [n,{resolve,del}] of inputs){const k=resolve();n.value=+selectiveValue(s,k,tick()).toFixed(7);
      del.disabled=!s.keys[k]?.some(p=>p[0]===tick());}
    for(const [k,n] of checks)n.checked=s.flags[k]??(k==='wheels');
    keyReadout.textContent='Source tick '+tick()+' · keyed fields interpolate linearly. Editing a keyed field updates its key at this frame.';
    const ctx=pad.getContext('2d'),r=54;ctx.clearRect(0,0,124,124);
    for(let d=0;d<360;d+=3){ctx.beginPath();ctx.arc(62,62,r,d*Math.PI/180,(d+3.1)*Math.PI/180);
      ctx.strokeStyle='hsl('+d+' 55% 52%)';ctx.lineWidth=4;ctx.stroke();}
    const rgb=[...'rgb'].map(c=>selectiveValue(s,band.value+'_'+c,tick()));
    ctx.beginPath();ctx.arc(62+r*(rgb[0]-(rgb[1]+rgb[2])/2)/1.5,62+r*(rgb[1]-rgb[2])/Math.sqrt(3),4,0,Math.PI*2);
    ctx.strokeStyle='#fff';ctx.lineWidth=2;ctx.stroke();
  }
  pad.onpointerdown=e=>{const box=pad.getBoundingClientRect(),x=((e.clientX-box.left)/box.width*124-62)/54,
    y=((e.clientY-box.top)/box.height*124-62)/54,scale=Math.max(1,Math.hypot(x,y));
    try{for(const [i,ch] of [...'rgb'].entries())setNum(band.value+'_'+ch,(x*Math.cos(i*2*Math.PI/3)+y*Math.sin(i*2*Math.PI/3))/scale);
      invalidateMatch();refresh();api.change();}catch(err){message.textContent=err.message;}};
  root.closest('dialog').addEventListener('close',invalidateMatch,{once:true});
  root.closest('dialog').refreshSelectiveClock=()=>{invalidateMatch();refresh();};
  band.onchange=refresh;
  return {get value(){return value;},set(v){value=v?structuredClone(v):null;invalidateMatch();refresh();}};
}
