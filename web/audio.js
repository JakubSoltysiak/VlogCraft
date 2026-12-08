let mixer=null,bus=null,meterBuffer=null,transportClock=null;
const strips=new Map();
function initializeMixer(){
  if(!mixer){
    mixer=new AudioContext();bus=mixer.createAnalyser();bus.fftSize=512;bus.connect(mixer.destination);
    meterBuffer=new Float32Array(bus.fftSize);
  }
  return mixer.resume();
}
function transportNow(){return transportClock?transportClock.currentTime*1000:performance.now();}
function updateMeter(){
  const meter=$('masterMeter');if(!meter||!bus)return;
  bus.getFloatTimeDomainData(meterBuffer);let peak=0;
  for(let i=0;i<meterBuffer.length;i++)peak=Math.max(peak,Math.abs(meterBuffer[i]));
  updateMeter.peak=Math.max(updateMeter.peak||0,peak);
  const now=performance.now();if(now-(updateMeter.lastPaint??-Infinity)<1000/30)return;
  const db=20*Math.log10(Math.max(.001,updateMeter.peak));updateMeter.peak=0;updateMeter.lastPaint=now;
  if(Number(meter.value)!==db)meter.value=db;const title=db.toFixed(1)+' dBFS';if(meter.title!==title)meter.title=title;
}
function mixSource(media,c,gain){
  if(!mixer){media.volume=clamp(gain,0,1);return;}
  let strip=strips.get(media);
  if(!strip){
    const source=mixer.createMediaElementSource(media),bass=mixer.createBiquadFilter(),treble=mixer.createBiquadFilter();
    bass.type='lowshelf';bass.frequency.value=160;treble.type='highshelf';treble.frequency.value=4200;
    const comp=mixer.createDynamicsCompressor(),pan=mixer.createStereoPanner(),level=mixer.createGain();
    source.connect(bass);bass.connect(treble);treble.connect(comp);comp.connect(pan);pan.connect(level);level.connect(bus);
    strip={source,bass,treble,comp,pan,level};strips.set(media,strip);
  }
  media.volume=1;strip.bass.gain.value=c.bass||0;strip.treble.gain.value=c.treble||0;
  strip.comp.threshold.value=-18;strip.comp.knee.value=0;strip.comp.ratio.value=c.compress||1;
  strip.comp.attack.value=.005;strip.comp.release.value=.12;strip.pan.pan.value=c.pan||0;
  strip.level.gain.setTargetAtTime(gain,mixer.currentTime,.004);
}
function releaseStrip(media){
  const strip=strips.get(media);if(strip){for(const node of Object.values(strip))node.disconnect();strips.delete(media);}
}
function syncMediaTime(media,target,speed,force){
  const drift=target-(media.currentTime||0),hard=Math.max(.09,2/sequenceRate());
  if(force || (!media.seeking && Math.abs(drift)>hard)){
    try{media.currentTime=Math.max(0,target);}catch{}
  }
  const correction=isPlaying&&!force&&Math.abs(drift)<hard?clamp(drift*.32,-.02,.02):0;
  media.playbackRate=clamp(speed*(1+correction),.1,4);
}
function mixerControls(c,track){
  return '<details class="fx-panel"><summary>Channel strip</summary>'+
    range('Pan','pan',c.pan||0,-1,1,.02,false)+range('Low shelf (dB)','bass',c.bass||0,-18,18,.5,false)+
    range('High shelf (dB)','treble',c.treble||0,-18,18,.5,false)+
    range('Legacy compressor ratio','compress',c.compress||1,1,16,.5,false)+'</details>'+
    masteringControl('clip','normalization',c,track)+masteringControl('clip','compressor',c,track);
}

const masteringFields={
  normalization:[
    ['targetLufs','Target (LUFS)',-36,-10,.1,-18],
    ['peakLimitDbtp','Scope peak limit (dBTP)',-12,-.1,.1,-2],
    ['maxGainDb','Maximum boost (dB)',0,18,.1,9],
  ],
  compressor:[
    ['thresholdDb','Threshold (dBFS)',-48,0,.1,-18],['ratio','Ratio',1,10,.1,2.5],
    ['attackMs','Attack (ms)',.5,200,.5,15],['releaseMs','Release (ms)',10,2000,1,160],
    ['kneeDb','Knee (dB)',0,18,.1,6],['makeupDb','Makeup gain (dB)',0,12,.1,0],
  ],
  duck:[
    ['depthDb','Depth (dB)',1,30,.1,9],['thresholdDb','Activity threshold (dBFS RMS)',-70,-6,.1,-36],
    ['attackMs','Attack (ms)',5,1000,1,80],['holdMs','Hold (ms)',0,2000,1,150],
    ['releaseMs','Release (ms)',20,5000,1,350],
  ],
  limiter:[['ceilingDbtp','Ceiling (dBTP)',-12,0,.1,-1]],
};
const masteringTitles={normalization:'Loudness normalization',compressor:'Gentle compression',
  duck:'Music ducking',limiter:'Final true-peak protection'};
const masteringConstraints={gain:'Maximum boost reached',peak:'Scope peak limit reached',
  'gain-and-peak':'Peak and maximum-boost limits reached',attenuation:'The loudness gate changed after gain adjustment'};
let masteringProject=null,masteringTrack=null,masteringProjectOpened=false,masteringSelectionEpoch=0;
let masteringJob=null,masteringTransaction=false,masteringSelectionStamp='';
const masteringDrafts=new Map(),masteringPanelOpen=new Set(),masteringWarnings=new Map();

function hasMastering(){return masteringActive(state);}

function paintMasteringAdmission(exportError){
  const message=hasMastering()?state.masteringAdmission?.error:'';
  const monitor=$('masteringAdmission');
  if(monitor.textContent!==(message||''))monitor.textContent=message||'';
  monitor.hidden=!message;
  const delivery=$('exportMasteringAdmission');
  const exportMessage=exportError||message||'';
  if(delivery.textContent!==exportMessage)delivery.textContent=exportMessage;
  delivery.hidden=!exportMessage;
}

function masteringSyncProject(){
  if(masteringProject===state)return;
  masteringAbandon();
  masteringProject=state;
  masteringTrack=null;
  masteringProjectOpened=false;
  masteringSelectionStamp='';
  masteringDrafts.clear();
  masteringPanelOpen.clear();
  masteringWarnings.clear();
}

function masteringAudioClips(track){
  return track.clips.some(c=>!c.audioDetached&&assetById(c.assetId)?.hasAudio);
}

function masteringTrackTarget(){
  const preferred=trackById(masteringTrack)||sel()?.track;
  if(preferred&&preferred.role!=='captions')return preferred;
  return state.tracks.find(masteringAudioClips)||state.tracks.find(track=>track.role!=='captions');
}

function masteringContextKey(scope,target,effect){return scope+'|'+target+'|'+effect;}

function masteringOwner(scope){
  if(scope==='clip')return sel()?.clip;
  if(scope==='track')return masteringTrackTarget();
  return state.output;
}

function masteringSourceOptions(track,source){
  const options=state.tracks.filter(item=>item!==track&&masteringAudioClips(item));
  const html='<option value="">Choose a track</option>'+
    options.map(item=>'<option value="'+esc(item.id)+'"'+(source===item.id?' selected':'')+'>'+esc(item.name)+'</option>').join('');
  return html+(source&&!options.some(item=>item.id===source)?
    '<option value="'+esc(source)+'" selected>Missing or empty foreground track</option>':'');
}

function masteringNote(scope,effect,owner){
  if(effect==='normalization'){
    const description=scope==='clip'?'Edited clip at its trim and speed, before effects, faders, fades and crossfades.':
      'First to last source-audio clip, including gaps and overlaps. Measures clip processing, crossfades and manual gain before track normalization and ducking. Ignores mute and solo.';
    return description+' The default Vlog dialogue target is −18 LUFS.';
  }
  if(effect==='compressor')return owner.compress>1?
    'Bypass restores the saved ratio-only compressor. Makeup gain is manual.':
    'Compresses peaks above the threshold. Makeup gain is manual.';
  if(effect==='duck')return 'Uses 20 ms RMS activity from the foreground mix with clip edits, fades and track gain. The curve stays fixed in sequence time. Mute or solo after analysis to hear music alone.';
  return 'Protects the summed programme after all gain. The delivery headroom allows for AAC overshoot.';
}

function masteringControl(scope,effect,owner,track=null){
  const target=owner.id||'output',key=masteringContextKey(scope,target,effect);
  const recipe=owner.mastering?.[effect],draft=masteringDrafts.get(key)||recipe||{};
  const locked=!!(owner.locked||track?.locked);
  const enabled=!!masteringRecipe(owner,effect);
  const status=locked?' · Locked':recipe?.enabled===false?' · Bypassed':enabled?' · On':' · Off';
  const analyze=effect==='normalization'||effect==='duck';
  const button=(action,label,disabled=false)=>'<button type="button" class="button secondary" data-master-action="'+
    action+'"'+(disabled?' disabled':'')+'>'+label+'</button>';
  const fields=masteringFields[effect].map(([name,label,min,max,step,preset])=>
    '<div class="property"><label for="master-'+scope+'-'+effect+'-'+name+'">'+label+'</label>'+
    '<input type="number" id="master-'+scope+'-'+effect+'-'+name+'" data-master-field="'+name+'" min="'+min+
    '" max="'+max+'" step="'+step+'" required value="'+esc(draft[name]??preset)+'"'+(locked?' disabled':'')+'></div>');
  const source=effect==='duck'?'<div class="property"><label for="masterSourceTrack">Foreground track</label>'+
    '<select id="masterSourceTrack" data-master-field="sourceId"'+(locked?' disabled':'')+'>'+
    masteringSourceOptions(owner,draft.sourceId)+'</select></div>':'';
  const frozen=effect==='duck'&&recipe?'<details class="fx-panel"><summary>Review authored envelope</summary>'+
    masteringEnvelope(recipe)+'</details>':'';
  return '<details class="fx-panel" data-master-section="'+esc(key)+'" data-master-scope="'+scope+
    '" data-master-target="'+esc(target)+'" data-master-effect="'+effect+'"'+
    (masteringPanelOpen.has(key)||enabled&&workspacePreset==='Audio'?' open':'')+'>'+
    '<summary>'+masteringTitles[effect]+status+'</summary><p class="dialog-note">'+
    masteringNote(scope,effect,owner)+'</p>'+source+fields.join('')+
    '<div class="property-actions">'+(analyze?button('analyze','Analyze',locked)+button('apply','Apply',true):
      button('apply',recipe?'Apply settings':'Enable',locked))+
    (recipe?button(recipe.enabled===false?'enable':'bypass',recipe.enabled===false?'Restore':'Bypass',locked):
      '')+(recipe?button('remove','Remove',locked):'')+
    (scope==='master'&&hasMastering()?button('measure','Measure final mix'):'')+
    '</div><div class="property-actions" data-master-progress hidden><progress max="1" value="0" aria-label="Audio analysis progress"></progress>'+
    button('cancel','Cancel')+'</div><p class="dialog-note" aria-live="polite" data-master-receipt>'+
    masteringReceipt(recipe?{recipe,applied:true}:null,scope,effect)+'</p>'+
    '<p class="dialog-note" data-master-warning role="status"></p>'+frozen+'</details>';
}

function masteringProgramControls(){
  const track=masteringTrackTarget();
  if(!track)return '<div class="section-label">FINAL MIX</div>'+masteringControl('master','limiter',state.output);
  const choice='<div class="property"><label for="masterTargetTrack">Track</label><select id="masterTargetTrack">'+
    state.tracks.filter(item=>item.role!=='captions').map(item=>'<option value="'+esc(item.id)+'"'+(item.id===track.id?' selected':'')+'>'+
      esc(item.name)+'</option>').join('')+'</select></div>';
  return '<div class="section-label">TRACK MASTERING</div>'+choice+
    masteringControl('track','normalization',track)+masteringControl('track','duck',track)+
    '<div class="section-label">FINAL MIX</div>'+masteringControl('master','limiter',state.output);
}

function masteringDb(value,unit){
  return Number.isFinite(value)?value.toFixed(1)+' '+unit:'Unavailable';
}

function masteringTime(sample){
  const seconds=sample/48000;
  return format(seconds)+'.'+String(Math.floor(1000*(seconds%1)+1e-7)).padStart(3,'0');
}

function masteringReceipt(data,scope,effect){
  if(!data)return '';
  const r=data.recipe;
  const interval=(r||data).rangeLast!=null?masteringTime((r||data).rangeFirst)+' to '+
    masteringTime((r||data).rangeLast):'';
  if(effect==='duck'){
    if(r)return '<strong>'+(data.applied?'Frozen curve':'Proposed curve')+'</strong> · '+r.regions+
      ' activity region(s) · '+interval+' · up to '+r.depthDb+' dB attenuation.';
    return esc([data.reason,interval].filter(Boolean).join(' · '));
  }
  if(effect==='limiter'&&data.truePeakDbtp!==undefined){
    return '<strong>Final PCM</strong> · '+masteringDb(data.lufs,'LUFS')+' · '+
      masteringDb(data.truePeakDbtp,'dBTP')+' · '+interval+(data.reason?' · '+esc(data.reason):'');
  }
  if(effect!=='normalization')return '';
  const before=masteringDb(r?.lufs??data.lufs,'LUFS')+' · '+masteringDb(r?.truePeakDbtp??data.truePeakDbtp,'dBTP');
  const range=scope==='clip'&&r?' · '+((r.rangeLast-r.rangeFirst)/48000).toFixed(3)+' s of edited audio':' · '+interval;
  if(!r)return '<strong>Measured</strong> · '+before+range+' · '+esc(data.reason||'');
  const sign=r.gainDb>=0?'+':'';
  return '<strong>Measured</strong> · '+before+range+'<br><strong>'+(data.applied?'Stored':'Proposed')+
    '</strong> · '+sign+r.gainDb.toFixed(2)+' dB · target '+r.targetLufs.toFixed(1)+' LUFS<br>'+
    '<strong>After static gain</strong> · '+masteringDb(r.achievedLufs,'LUFS')+' · '+
    masteringDb(r.achievedTruePeakDbtp,'dBTP')+(r.constraint?' · '+esc(masteringConstraints[r.constraint]):'');
}

function masteringEnvelope(recipe){
  const first=recipe.rangeFirst,last=recipe.rangeLast,span=last-first;
  const points=recipe.points.filter(([sample])=>first<=sample&&sample<=last);
  function at(sample){
    const following=recipe.points.findIndex(([position])=>position>=sample);
    if(following<=0)return 0;
    const [a,x]=recipe.points[following-1],[b,y]=recipe.points[following];
    return x+(y-x)*(sample-a)/(b-a);
  }
  points.unshift([first,at(first)]);points.push([last,at(last)]);
  const step=Math.max(1,Math.floor(points.length/240));
  const shown=points.filter((_,index)=>index%step===0||index===points.length-1)
    .map(([sample,gain])=>((sample-first)*300/span).toFixed(1)+','+(2-52*gain/recipe.depthDb).toFixed(1)).join(' ');
  return '<svg class="mastering-envelope" viewBox="0 0 300 56" role="img" aria-label="Frozen ducking envelope, zero to minus '+
    recipe.depthDb+' dB"><polyline points="'+shown+'" fill="none" stroke="currentColor" stroke-width="2"/></svg>'+
    '<p class="dialog-note">'+masteringTime(first)+' to '+masteringTime(last)+' · top 0 dB · bottom −'+recipe.depthDb+' dB</p>';
}

function masteringRead(panel){
  const fields=[...panel.querySelectorAll('[data-master-field]')];
  for(const field of fields){
    if(!field.checkValidity()){
      field.reportValidity();throw Error('Enter mastering settings within the displayed range.');
    }
  }
  return Object.fromEntries(fields.map(field=>[field.dataset.masterField,field.type==='number'?field.valueAsNumber:field.value]));
}

function masteringSaveDraft(panel){
  masteringDrafts.set(panel.dataset.masterSection,Object.fromEntries(
    [...panel.querySelectorAll('[data-master-field]')].map(field=>[field.dataset.masterField,
      field.type==='number'?field.valueAsNumber:field.value])));
  paintMasteringJob(panel);
}

function masteringActivePanel(job){
  for(const panel of document.querySelectorAll('[data-master-section]')){
    if(panel.dataset.masterSection===job?.key)return panel;
  }
  return null;
}

function masteringAbandon(){
  const job=masteringJob;
  masteringJob=null;
  if(job&&!job.finished&&job.id)
    void request('audio/mastering/cancel','POST',{id:job.id,epoch:job.epoch}).catch(()=>{});
}

function masteringIsCurrent(job){
  return !!job&&job===masteringJob&&job.state===state&&job.epoch===recoveryEpoch&&job.selection===masteringSelectionEpoch&&
    masteringOwner(job.scope)?.id===job.owner&&job.revision===modified;
}

function masteringCanApply(panel,job){
  if(!masteringIsCurrent(job)||!job?.result?.recipe)return false;
  const options=Object.fromEntries([...panel.querySelectorAll('[data-master-field]')].map(field=>
    [field.dataset.masterField,field.type==='number'?field.valueAsNumber:field.value]));
  return JSON.stringify(options)===JSON.stringify(job.options);
}

function paintMasteringJob(panel=masteringActivePanel(masteringJob)){
  if(!panel)return;
  const job=masteringJob?.key===panel.dataset.masterSection?masteringJob:null;
  const progress=panel.querySelector('[data-master-progress]');
  progress.hidden=!job||job.finished;
  progress.querySelector('progress').value=job?.progress||0;
  panel.querySelector('[data-master-action="analyze"]')?.toggleAttribute('disabled',
    !!(job&&!job.finished)||!!masteringOwner(panel.dataset.masterScope)?.locked||
    (panel.dataset.masterScope==='clip'&&!!sel()?.track.locked));
  panel.querySelector('[data-master-action="measure"]')?.toggleAttribute('disabled',!!(job&&!job.finished));
  const effect=panel.dataset.masterEffect,scope=panel.dataset.masterScope;
  if(['normalization','duck'].includes(effect))
    panel.querySelector('[data-master-action="apply"]').disabled=!masteringCanApply(panel,job);
  const receipt=panel.querySelector('[data-master-receipt]');
  const recipe=masteringOwner(scope)?.mastering?.[effect];
  if(job&&!masteringIsCurrent(job)){
    receipt.textContent='Selection or project edits changed. Analyze again before applying.';
  }else if(job?.result){
    receipt.innerHTML=masteringReceipt(job.result,scope,effect);
  }else if(job?.message){
    receipt.textContent=job.message;
  }else{
    receipt.innerHTML=masteringReceipt(recipe?{recipe,applied:true}:null,scope,effect);
  }
}

async function startMasteringAnalysis(panel,mode){
  const {masterSection:key,masterScope:scope,masterTarget:target}=panel.dataset;
  const options=mode==='mix'?{}:masteringRead(panel);
  if(mode==='duck'&&!options.sourceId)throw Error('Choose a foreground track for the music ducking analysis.');
  masteringAbandon();
  const job={key,scope,target,options,state,epoch:recoveryEpoch,selection:masteringSelectionEpoch,
    owner:masteringOwner(scope)?.id,revision:modified,progress:0,message:'Preparing audio'};
  masteringJob=job;
  paintMasteringJob(panel);
  try{
    await flushSave();
    if(!masteringIsCurrent(job))return;
    let status=await request('audio/mastering/start','POST',{mode,scope,target,options,epoch:job.epoch});
    job.id=status.id;
    if(!masteringIsCurrent(job)){
      void request('audio/mastering/cancel','POST',{id:job.id,epoch:job.epoch}).catch(()=>{});
      return;
    }
    while(masteringIsCurrent(job)){
      job.finished=['complete','error','cancelled'].includes(status.status);
      Object.assign(job,{result:status.result,progress:status.progress,message:status.message});
      paintMasteringJob();
      if(job.finished)return;
      await new Promise(resolve=>setTimeout(resolve,250));
      if(!masteringIsCurrent(job))break;
      status=await request('audio/mastering/job?id='+encodeURIComponent(job.id)+'&epoch='+job.epoch);
    }
    await request('audio/mastering/cancel','POST',{id:job.id,epoch:job.epoch}).catch(()=>{});
  }catch(error){
    job.finished=true;
    job.message=error.message;
    if(masteringJob===job)paintMasteringJob();
  }finally{
    if(masteringJob===job&&!masteringIsCurrent(job))masteringAbandon();
    paintMasteringJob(panel.isConnected?panel:undefined);
  }
}

async function editMastering(panel,action){
  const {masterScope:scope,masterTarget:target,masterEffect:effect,masterSection:key}=panel.dataset;
  const owner=masteringOwner(scope),job=masteringJob;
  const epoch=recoveryEpoch,revision=modified,project=state,selection=masteringSelectionEpoch;
  const proof=effect==='normalization'||effect==='duck';
  const recipe=action==='apply'&&!proof?masteringRead(panel):undefined;
  const id=action==='apply'&&proof?job?.id:undefined;
  if(!owner)throw Error('Select an audio mastering target.');
  if(action==='apply'&&proof&&!masteringCanApply(panel,job))throw Error('Analyze the current settings before applying.');
  if(masteringTransaction)return;
  masteringTransaction=true;
  const stillSelected=()=>state===project&&recoveryEpoch===epoch&&modified===revision&&
    selection===masteringSelectionEpoch&&masteringOwner(scope)===owner;
  try{
    await flushSave();
    if(!stillSelected())throw Error('The mastering target changed. Select it again.');
    const result=await request('audio/mastering/validate','POST',{action,scope,target,effect,recipe,id,epoch});
    if(!stillSelected())throw Error('The mastering target changed. Select it again.');
    if(JSON.stringify(owner.mastering??null)===JSON.stringify(result.mastering??null))return;
    stopPlayback();
    snapshot();
    if(result.mastering)owner.mastering=result.mastering;
    else delete owner.mastering;
    masteringDrafts.delete(key);masteringAbandon();masteringWarnings.clear();
    save();redraw();
    toast(masteringTitles[effect]+({apply:' applied',enable:' restored',bypass:' bypassed',remove:' removed'}[action]));
  }finally{
    masteringTransaction=false;
  }
}

async function refreshMasteringWarnings(panel){
  const {masterScope:scope,masterTarget:target,masterEffect:effect}=panel.dataset;
  const owner=masteringOwner(scope),recipe=owner?.mastering?.[effect];
  if(!recipe||!['normalization','duck'].includes(effect))return;
  const key=scope+'|'+target+'|'+modified;
  if(!masteringWarnings.has(key)){
    const epoch=recoveryEpoch,project=state,revision=modified;
    const run=async()=>{
      await saveInFlight.catch(()=>{});
      if(revision!==modified||project!==state)return {};
      if(persisted<revision)await flushSave();
      if(revision!==modified||project!==state||recoveryEpoch!==epoch)return {};
      return (await request('audio/mastering/freshness','POST',{scope,target,epoch})).warnings;
    };
    masteringWarnings.set(key,run().catch(()=>({})));
    if(masteringWarnings.size>18)masteringWarnings.delete(masteringWarnings.keys().next().value);
  }
  const warnings=await masteringWarnings.get(key);
  if(panel.isConnected){
    const warning=warnings[effect]||'';
    const summary=panel.firstElementChild;
    summary.textContent=summary.textContent.replace(/ · Analysis stale$/,'')+(warning?' · Analysis stale':'');
    panel.querySelector('[data-master-warning]').textContent=warning;
  }
}

function openTrackMastering(trackId){
  masteringSyncProject();masteringAbandon();masteringSelectionEpoch++;
  masteringProjectOpened=true;masteringTrack=trackId;
  document.querySelector('[data-tab="project"]').click();
  $('masterTargetTrack')?.focus();
}

function bindMasteringControls(){
  const stamp=JSON.stringify([insTab,editingIds(),masteringTrackTarget()?.id]);
  if(stamp!==masteringSelectionStamp){
    masteringAbandon();masteringSelectionEpoch++;masteringSelectionStamp=stamp;
  }
  const target=$('masterTargetTrack');
  if(target)target.onchange=()=>{
    masteringAbandon();masteringSelectionEpoch++;masteringTrack=target.value;renderInspector();
    $('masterTargetTrack')?.focus({preventScroll:true});
  };
  document.querySelectorAll('[data-master-section]').forEach(panel=>{
    panel.ontoggle=()=>{
      if(panel.isConnected){
        if(panel.open){masteringPanelOpen.add(panel.dataset.masterSection);void refreshMasteringWarnings(panel);}
        else masteringPanelOpen.delete(panel.dataset.masterSection);
      }
    };
    panel.querySelectorAll('[data-master-field]').forEach(field=>field.oninput=()=>masteringSaveDraft(panel));
    panel.querySelectorAll('[data-master-action]').forEach(button=>button.onclick=async()=>{
      const action=button.dataset.masterAction;
      try{
        if(action==='cancel'){
          if(masteringJob?.id)
            await request('audio/mastering/cancel','POST',{id:masteringJob.id,epoch:masteringJob.epoch});
          else masteringAbandon();
        }else if(action==='analyze'||action==='measure')
          await startMasteringAnalysis(panel,action==='measure'?'mix':panel.dataset.masterEffect);
        else{
          await editMastering(panel,action);
          if(!panel.isConnected&&document.activeElement===document.body){
            masteringActivePanel({key:panel.dataset.masterSection})?.firstElementChild.focus({preventScroll:true});
          }
        }
      }catch(error){toast(error.message,true);}
    });
    queueMicrotask(()=>{if(panel.isConnected)void refreshMasteringWarnings(panel);});
    paintMasteringJob(panel);
  });
}

function masteringExportMeasurement(job){
  if(!job?.masteringMeasurement)return '';
  const report=job.masteringMeasurement;
  return 'Decoded AAC '+masteringDb(report.lufs,'LUFS')+' · '+masteringDb(report.truePeakDbtp,'dBTP')+
    (Number.isFinite(report.ceilingDbtp)?' · ceiling '+masteringDb(report.ceilingDbtp,'dBTP'):'');
}
