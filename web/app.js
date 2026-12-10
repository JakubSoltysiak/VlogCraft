/* VlogCraft Studio 3 — native-local browser UI. No external JS dependencies. */
'use strict';
const $ = id => document.getElementById(id);
const svg = name => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const esc = s => String(s ?? '').replace(/[&<>"']/g, m => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[m]));
const uid = () => (crypto.randomUUID?.() ?? (Date.now().toString(16)+Math.random().toString(16).slice(2))).replaceAll('-','');
const round = v => Math.round(v*1000)/1000;
const clamp = (v,lo,hi) => Math.max(lo,Math.min(hi,Number(v)));
const format = t => {t=Math.max(0,t||0);let s=Math.floor(t);return `${String(Math.floor(s/3600)).padStart(2,'0')}:${String(Math.floor(s%3600/60)).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`;};
const fileSize = b => b>=1024**3?(b/1024**3).toFixed(2)+' GB':b>=1024**2?(b/1024**2).toFixed(0)+' MB':(b/1024).toFixed(0)+' KB';
const seekUrl = aid => {
  const representation=useProxies?(readyProxies.has(aid)?'1':'pending'):'0';
  return `/media/${encodeURIComponent(aid)}?proxy=${representation}&v=${encodeURIComponent(assetById(aid)?.cacheId||aid)}`;
};
const assetMap = () => Object.fromEntries((state?.assets||[]).map(a=>[a.id,a]));
const lengthOf = c => (c.end-c.start)/(c.speed||1);
const endOf = c => c.position+lengthOf(c);
const duration = () => sequenceEnd;
let state=null, zoom=70, playhead=0, selectedId=null,selectedAssetId=null,insTab='clip',isPlaying=false,playStart=0,playAt=0;
let acknowledgedUndo=[],acknowledgedRedo=[];
let undoStack=[],redoStack=[],saveTimer=null,saveInFlight=Promise.resolve(),modified=0,persisted=0;
let lastPreviewKey='',activePlayers=new Map(),snap=true,clipGesture=null,transferStop=false,transferId=null,toastTimeout=null;
let transferFinishing=false;
let renderPoll=null,proposalToken=null,proposalSnapshot=null,aiWritePending=false;
let timelineScrollManualUntil=0;
let librarySelection=new Set();
let autoAppendMedia=true, libraryDragAsset=null, libraryDropPreview=null, libraryDropNodes=[];
let editorPreferenceWrite=Promise.resolve();
const libraryDragType='application/x-vlogcraft';
const defaultTrackHeight=56;
let activeOverlay;
let activeDecision;

function askEditor({title, message, action, field, danger=false, restore=document.activeElement}) {
 if(activeDecision) return Promise.resolve(null);
 const dialog=document.createElement('dialog');
 dialog.className='decision-dialog';
 dialog.setAttribute('aria-labelledby','decisionTitle');
 if(message)dialog.setAttribute('aria-describedby','decisionMessage');
 dialog.innerHTML=`<form class="decision-form">
  <h2 id="decisionTitle">${esc(title)}</h2>
  ${message?`<p class="dialog-note" id="decisionMessage">${esc(message)}</p>`:''}
  ${field?`<div class="property"><label for="decisionInput">${esc(field.label)}</label>
    <input id="decisionInput" type="text" maxlength="${field.maxLength}" required autofocus></div>`:''}
  <div class="property-actions">
   <button class="button secondary" type="button" ${field?'':'autofocus'}>Cancel</button>
   <button class="button ${danger?'danger':'primary'}" type="submit">${esc(action)}</button>
  </div>
 </form>`;
 const input=dialog.querySelector('input');
 if(input)input.value=field.value;
 return new Promise(resolve=>{
  let answer=null;
  dialog.querySelector('[type=button]').onclick=()=>dialog.close();
  dialog.querySelector('form').onsubmit=event=>{
   event.preventDefault();
   if(input&&!input.value.trim()){
    input.setCustomValidity('Enter a name.');
    input.reportValidity();
    return;
   }
   answer=input?input.value.trim():true;
   dialog.close();
  };
  if(input)input.oninput=()=>input.setCustomValidity('');
  dialog.onclose=()=>{
   activeDecision=null;
   dialog.remove();
   if(restore?.isConnected&&!restore.disabled)restore.focus({preventScroll:true});
   resolve(answer);
  };
  activeDecision=dialog;
  document.body.append(dialog);
  dialog.showModal();
  input?.select();
 });
}
function responseError(data,fallback){return Object.assign(new Error(data?.error||fallback),{code:data?.code});}
async function request(path,method='GET',body=null,signal){const o={method,cache:'no-store',signal};if(body!==null){o.headers={'Content-Type':'application/json'};o.body=JSON.stringify(body);}const r=await fetch('/api/'+path,o);let data=await r.json().catch(()=>({error:'Unexpected response from local editor'}));if(!r.ok)throw responseError(data,`HTTP ${r.status}`);return data;}
function toast(message,warning=false){const box=$('toast');box.textContent=message;box.className='toast visible'+(warning?' warn':'');clearTimeout(toastTimeout);toastTimeout=setTimeout(()=>box.className='toast',4200);}
function setSaveStatus(txt){$('saveStatus').textContent=txt;}
function save(){
 modified++;recoveryCheckpoint(true);setSaveStatus('Unsaved changes');clearTimeout(saveTimer);saveTimer=setTimeout(()=>void flushSave(),600);
 if(typeof refreshPausedRevision==='function')refreshPausedRevision();
}
async function flushSave(){clearTimeout(saveTimer);saveTimer=null;const project=state,s=structuredClone(project);if(s){delete s.luts;delete s.assets;delete s.masteringAdmission;}const savedUndo=undoStack.slice(),savedRedo=redoStack.slice();let rev=modified;if(s){s._desktopEpoch=recoveryEpoch;s._editRevision=rev;}
 const next=saveInFlight.catch(()=>{}).then(async()=>{if(!state)return;const saved=await request('state','POST',s);acknowledgedUndo=savedUndo;acknowledgedRedo=savedRedo;persisted=Math.max(rev,persisted);if(persisted>=modified)setSaveStatus('All changes saved');
  if(state===project&&rev===modified){state.masteringAdmission=saved.masteringAdmission;paintMasteringAdmission();}return saved;});
 saveInFlight=next;try{await next;}catch(e){setSaveStatus('Save error');toast('Could not save: '+e.message,true);}return next;}
function editHistoryEntry(markerOnly=false,libraryOnly=false){
 if(libraryOnly)return structuredClone({libraryOnly:true,mediaLibrary:state.output.mediaLibrary||null});
 return structuredClone(markerOnly?{markers:state.markers,markerOnly:true}:projectEditState(state));
}
function snapshot({markerOnly=false,libraryOnly=false}={}){
 if(!markerOnly&&!libraryOnly)invalidateRendered();
 undoStack.push(editHistoryEntry(markerOnly,libraryOnly));if(undoStack.length>80)undoStack.shift();redoStack=[];
}
function restoreHistory(from,to){
 if(!from.length)return;
 const s=from.pop(),markerOnly=s.markerOnly===true;
 if(s.libraryOnly===true){
  to.push(editHistoryEntry(false,true));
  if(s.mediaLibrary)state.output.mediaLibrary=s.mediaLibrary;
  else delete state.output.mediaLibrary;
  renderAssets();save();return;
 }
 to.push(editHistoryEntry(markerOnly));state.markers=validTimelineMarkerHistory(s.markers);
 if(markerOnly){renderTimeline(true);renderTimelineMarkerDialog();save();return;}
 invalidateRendered();state.tracks=s.tracks;state.name=s.name;state.output=s.output;selectedId=null;
 playhead=Math.min(playhead,Math.max(duration(),timelineMarkerEnd()));redraw();save();
}
function sel(){for(const t of state.tracks){const c=t.clips.find(c=>c.id===selectedId);if(c)return {clip:c,track:t};}return null;}
function trackById(id){return state.tracks.find(t=>t.id===id);}
function assetById(id){return state.assets.find(a=>a.id===id);}
function thumbnailUrl(asset,restore=true){
 const id=encodeURIComponent(asset.id),version=encodeURIComponent(asset.cacheId||asset.id);
 return '/thumb/'+id+'?v='+version+(restore&&!asset.missing?'&restore=1':'');
}
function defaultTrack(kind){return [...state.tracks].reverse().find(t=>t.type===kind&&t.role!=='captions');}
function clipFromAsset(asset, position=0, trackType=null){
 const kind=trackType==='audio'?'audio':asset.kind;
 const clip={id:uid(),assetId:asset.id,kind,position,start:0,end:asset.kind==='image'?5:Math.max(1/sequenceRate(),asset.duration||5),
   speed:1,volume:1,opacity:1,scale:1,x:0,y:0,grade:'neutral',fit:'contain',fadeIn:0,fadeOut:0,locked:false};
 applyAssetInputDefault(clip,asset);
 return clip;
}
function canPlace(a,track){return !!(a&&track&&track.role!=='captions'&&(track.type==='audio'?a.hasAudio:a.kind!=='audio'));}
function placementArgs(a,track,at,marks){
 if(!a||a.missing)throw Error('Relink the missing source before placing it');
 if(!canPlace(a,track))throw Error('That file type cannot go on this track');
 const clip=clipFromAsset(a,0,track.type);
 if(marks)Object.assign(clip,marks);
 applyDefaultMotion(clip);
 return {trackId:track.id,at,clip,removed:new Set(state.output.removedMedia)};
}
function placeAsset(a,track,command,at,marks,{follow=false}={}){
 try{
  const args=placementArgs(a,track,at,marks);
  return commitEdit(command,args,[],change=>{
   const destination=change.tracks.find(t=>t.id===track.id);
   const inserted=destination.clips.find(c=>c.id===args.clip.id);
   applyDefaultBoundary(destination,inserted);
   if(follow){stopPlayback();playhead=inserted.position;}
  });
 }catch(error){toast(error.message,true);return false;}
}
function addAsset(a,track,pos){
 track??=defaultTrack(a.kind==='audio'?'audio':'video');
 return placeAsset(a,track,pos==null?'append':'place',pos==null?undefined:frameIndex(pos),null,{follow:true});
}
function addLibraryAsset(a){
 const track=defaultTrack(a.kind==='audio'?'audio':'video');
 if(placeAsset(a,track,autoAppendMedia?'append':'insert',frameIndex(playhead),null,{follow:true}))
  toast((autoAppendMedia?'Added ':'Inserted ')+a.name+' on '+track.name);
}
function renderAssets(){
 if(!state)return;
 const removed=new Set(state.output.removedMedia||[]);
 const archived=$('showRemovedMedia').checked;
 const available=state.assets.filter(a=>removed.has(a.id)===archived);
 const list=mediaAssetList(available,archived);
 paintMediaLibrary(archived);
 const count=archived?state.assets.length-available.length:available.length;
 const removedCount=archived?available.length:state.assets.length-count;
 const empty=!archived&&!count;
 const panel=$('assetList');
 const scroll=panel.scrollTop, oldFocus=document.activeElement;
 const focusedCard=oldFocus?.closest('[data-asset]');
 const key=focusedCard&&['select','source','add','relink'].find(name=>Object.hasOwn(oldFocus.dataset,name));
 const focusIndex=focusedCard?[...panel.children].indexOf(focusedCard):-1;
 panel.classList.toggle('list-view',$('libraryView').value==='list');
 $('mediaLibrary').dataset.libraryState=archived?'removed':empty?'empty':'media';
 $('mediaCount').textContent=archived?removedCount+' removed':count?count+(count===1?' item':' items'):'';
 $('libraryWelcome').hidden=!empty;
 $('libraryActions').hidden=archived;
 $('linkBtn').classList.toggle('primary',empty);
 $('linkBtn').classList.toggle('secondary',!empty);
 $('libraryBrowser').hidden=!available.length;
 $('libraryArchive').hidden=!archived&&!removedCount;
 $('emptyPreviewHint').textContent=count?'Add media to the timeline to see it here.':'Import media to begin editing.';
 $('firstImport').hidden=!!count;
 panel.hidden=empty;
 const markup=list.map(a=>{
  const kind=a.kind[0].toUpperCase()+a.kind.slice(1);
  const details=[kind,a.width&&a.height?a.width+' × '+a.height:'',a.kind!=='image'?format(a.duration):'',fileSize(a.size)].filter(Boolean).join(' · ');
  const info=[a.name,details,a.hdr?'HDR':'',a.missing?'Offline':''].filter(Boolean).join(' · ');
  const thumb=a.kind==='audio'?svg('music'):`<img loading="lazy" decoding="async" draggable="false" src="${esc(thumbnailUrl(a,!archived))}" alt="" onerror="this.hidden=true">`;
  const actions=archived?'':a.missing?`<button data-relink="${a.id}" type="button" aria-label="Relink ${esc(a.name)}">Relink</button>`:
   `<button data-source="${a.id}" type="button" aria-label="Open ${esc(a.name)} in Source Monitor">Source</button>
    <button data-add="${a.id}" type="button" aria-label="Add ${esc(a.name)} to timeline">Add</button>`;
  return `<article class="asset-card" data-asset="${a.id}" draggable="${!archived&&!a.missing}">
   <button class="asset-select" type="button" data-select aria-label="${esc(info)}" title="${esc(info)}" aria-pressed="false">
    <span class="asset-thumb">${thumb}<span class="asset-status"><span class="asset-badge">${kind}</span>${a.hdr?'<span class="asset-badge asset-hdr">HDR</span>':''}${a.missing?'<span class="asset-badge asset-offline">Offline</span>':''}</span></span>
    <span class="asset-text"><span class="asset-name">${esc(a.name)}</span><span class="asset-description">${esc(details)}</span></span>
   </button>${actions?`<div class="asset-actions">${actions}</div>`:''}</article>`;
 }).join('');
 const emptyMarkup=empty?'':available.length?
  '<div class="empty-media"><h3>No matching media</h3><p>Choose another collection or clear the current filters.</p><button class="library-quiet-action" type="button" id="clearLibraryFilters">Clear filters</button></div>':
  '<div class="empty-media"><h3>No removed media</h3><p>Items you remove from the library appear here.</p></div>';
 const content=markup||emptyMarkup;
 if(panel._markup!==content){panel._markup=content;panel.innerHTML=content;}
 panel.scrollTop=scroll;
 syncLibrarySelection();
 updateLibrarySelectionControls();
 if(focusedCard&&!oldFocus.isConnected){
  const card=panel.querySelector('[data-asset="'+focusedCard.dataset.asset+'"]');
  const fallback=panel.children[Math.min(focusIndex,panel.children.length-1)]?.querySelector('[data-select]');
  const emptyFocus=empty?$('linkBtn'):archived&&!available.length?$('showRemovedMedia'):$('clearLibraryFilters');
  ((key&&card?.querySelector('[data-'+key+']'))||card?.querySelector('[data-select]')||fallback||emptyFocus||panel).focus();
 }
}
function syncLibrarySelection(){
 let visibleSelected=false;
 for(const card of $('assetList').querySelectorAll('[data-asset]')){
  const selected=librarySelection.has(card.dataset.asset);
  visibleSelected||=selected;
  card.classList.toggle('selected',selected);
  card.querySelector('[data-select]').setAttribute('aria-pressed',String(selected));
 }
 const button=$('libraryRemove');
 button.hidden=!visibleSelected;
 button.disabled=!visibleSelected;
 const restoring=$('showRemovedMedia').checked;
 const label=restoring?'Restore selected media':'Remove selected media';
 button.title=label;
 button.setAttribute('aria-label',label);
 $('librarySelectionIcon').setAttribute('href',restoring?'#i-undo':'#i-trash');
}
function selectLibraryAsset(id,extend){
 if(!extend)librarySelection=new Set([id]);
 else if(librarySelection.has(id))librarySelection.delete(id);
 else librarySelection.add(id);
 syncLibrarySelection();
 updateLibrarySelectionControls();
}
function changeLibrarySelection(){
 const removed=new Set(state.output.removedMedia||[]);
 const entries=new Set([...$('assetList').querySelectorAll('[data-asset]')].map(el=>el.dataset.asset)
   .filter(id=>librarySelection.has(id)));
 if(!entries.size)return;
 const restoring=$('showRemovedMedia').checked;
 if(!restoring){
  const used=[];
  function collect(tracks){
   for(const track of tracks)for(const c of track.clips){
    if(entries.has(c.assetId))used.push(track.name);
    if(c.kind==='sequence')collect(c.children);
   }
  }
  collect(state.tracks);
  if(used.length){toast('Selected media is in use by '+used.length+' timeline clip(s) on '+[...new Set(used)].join(', ')+'. Remove those clips before removing the media.',true);return;}
 }
 snapshot();
 for(const id of entries){
  if(restoring)removed.delete(id);else removed.add(id);
 }
 state.output.removedMedia=[...removed].sort();
 for(const id of entries)librarySelection.delete(id);
 const focusRemove=document.activeElement===$('libraryRemove');
 renderAssets();save();
 if(focusRemove)($('assetList').querySelector('[data-select]')||
  (restoring?$('showRemovedMedia'):$('assetList').hidden?$('linkBtn'):$('searchAssets'))).focus();
}
function renderProjectInspector(){
 const out=state.output;
 const preset=sequenceDimensions.find(([, ,width,height])=>width===out.width&&height===out.height);
 const tracks=state.tracks.length,media=state.assets.length-(out.removedMedia||[]).length;
 return `<div class="section-label">PROJECT</div>
 <div class="property"><label for="sequenceName">Name</label><input id="sequenceName" data-proj="name" value="${esc(state.name)}" maxlength="160"></div>
 <div class="section-label" data-title="Sequence format">SEQUENCE</div>
 <div class="property"><label for="sequenceAspect">Canvas</label><select id="sequenceAspect" aria-describedby="sequenceSizeHelp">
 ${sequenceDimensions.map(([id,label])=>`<option value="${id}" ${preset?.[0]===id?'selected':''}>${label}</option>`).join('')}
 <option value="custom" ${!preset?'selected':''}>Custom dimensions</option></select></div>
 <div id="sequenceCustom" ${preset?'hidden':''}>
 <div class="property"><label for="sequenceWidth">Width (px)</label><input id="sequenceWidth" type="number" min="16" max="16384" step="2" value="${out.width}"></div>
 <div class="property"><label for="sequenceHeight">Height (px)</label><input id="sequenceHeight" type="number" min="16" max="16384" step="2" value="${out.height}"></div>
 <div class="property-actions"><button type="button" class="button secondary" id="applySequenceSize">Apply size</button></div></div>
 <div class="property"><label for="sequenceFps">Frame rate (fps)</label><select id="sequenceFps" data-proj="fps">${rateOptions(out.fps)}</select></div>
 <p id="sequenceSizeHelp" class="inspector-note">Review clip framing after changing the canvas. Clip fit and transforms stay as set.</p>
 <div class="section-label">DURATION</div>
 <dl class="project-totals"><div><dt>Length</dt><dd class="inspector-timecode">${timecode(duration())}</dd></div><div><dt>Tracks</dt><dd>${tracks}</dd></div><div><dt>Assets</dt><dd>${media}</dd></div></dl>
 <div class="section-label">STORAGE</div>
 <button type="button" class="button secondary" id="storageUsage">Storage usage…</button>`;
}
const field=(label,key,value,min,max,step=.1)=>`<div class="property"><label for="clip-${key}">${label}</label><input id="clip-${key}" data-prop="${key}" type="number" min="${min}" max="${max}" step="${step}" value="${round(value)}"></div>`;
const range=(label,key,value,min,max,step=.05,percent=true)=>`<div class="property"><label for="clip-${key}">${label}</label><div class="range-line"><input id="clip-${key}" data-prop="${key}" type="range" min="${min}" max="${max}" step="${step}" value="${value}"><output for="clip-${key}">${percent?Math.round(value*100)+'%':round(value)}</output></div></div>`;
function renderInspector(refresh=false,viewRecorded=false){
 gradeDialogContextChanged();
 masteringSyncProject();
 const current=sel(), ids=editingIds();
 const context={project:state,tab:insTab,key:insTab==='project'?'project':ids.join('|'),
  selection:ids.join('|'),clip:current?.clip,track:current?.track,inputColor:JSON.stringify(current?.clip.inputColor)};
 let html='';
 if(insTab==='project'){
 html=renderProjectInspector();
 if(workspacePreset==='Audio'||masteringProjectOpened)html+=masteringProgramControls();
 }else{
 if(!current)html=sequenceSummary()+(workspacePreset==='Audio'?masteringProgramControls():'');
 else if(ids.length>1)html='<div class="inspector-identity"><h3>'+ids.length+' clips selected</h3></div><button id="selectionCommands" class="button secondary">Edit selection…</button>';
 else if(current.clip.kind==='sequence')html='<div class="inspector-identity"><h3>Nested sequence</h3><p>Move the sequence as one clip. Expand it to edit its original tracks and keyframes.</p></div><button class="button secondary" id="expandNested">Expand sequence</button>';
 else {
 const {clip:c,track:t}=current,a=assetById(c.assetId);const kind=c.kind,caption=t.role==='captions';
 html=`<div class="prop-asset">${a&&a.kind!=='audio'?`<img class="prop-thumb" src="${esc(thumbnailUrl(a))}" alt="" onerror="this.style.visibility='hidden'">`:`<div class="prop-thumb prop-thumb-symbol" aria-hidden="true">${kind==='title'?'T':svg('music')}</div>`}<div class="prop-text"><div class="prop-name">${esc(a?.name || (caption?'Caption cue':'Title graphic'))}</div><div class="prop-time">${esc(t.name)} · ${format(lengthOf(c))}</div></div></div>`;
 if(kind==='title')html+='<div class="section-label" data-title="'+(caption?'Caption':'Title')+'">TEXT</div>'+textEditForm(c,t);
 if(!c.textLayout)html+='<div class="section-label">TIMING</div><div class="inspector-field-pair">'+
   field('Timeline start (s)','position',c.position,0,1e12,.01)+field('Clip duration (s)','duration',lengthOf(c),1/sequenceRate(),1e12,.01)+'</div>';
 if(a && a.kind!=='image'){
   html+='<div class="inspector-field-pair">'+field('Source in (s)','start',c.start,0,36000,.01)+field('Source out (s)','end',c.end,.04,36000,.01)+'</div>';
   html+=range('Playback speed','speed',c.speed,.1,4,.01,false);
 }
 if(t.type==='video'&&kind!=='title'){
   html+='<div class="section-label" data-title="Transform">COMPOSITION</div>'+range('Scale','scale',c.scale,.1,3,.05,false);
   html+=field('Rotation (°)','rotation',c.rotation??0,-360,360,1);
   html+=field('Horizontal offset','x',c.x,-2,2,.01)+field('Vertical offset','y',c.y,-2,2,.01);
   html+=`<div class="property"><label for="clip-fit">Fit</label><select id="clip-fit" data-prop="fit"><option value="contain" ${c.fit==='contain'?'selected':''}>Fit entire frame</option><option value="cover" ${c.fit==='cover'?'selected':''}>Fill / crop</option></select></div>`;
   html+=range('Opacity','opacity',c.opacity,0,1,.01)+effectControls(c);
 }
 if(kind==='title'&&!c.textLayout){
   html+='<div class="section-label">TYPOGRAPHY</div>'+range('Text size','fontScale',c.fontScale,.01,.15,.005,false)+`<div class="property"><label for="clip-color">Color</label><select id="clip-color" data-prop="color">${[...new Set([...textColors,c.color])].map(x=>`<option ${x===c.color?'selected':''} value="${esc(x)}">${esc(x)}</option>`).join('')}</select></div>`;
   html+='<div class="property"><label for="clip-titleFont">Font</label><select id="clip-titleFont" data-prop="titleFont">'+
     Object.entries(textFonts).map(([id,name])=>'<option value="'+id+'" '+((c.titleFont||'segoe')===id?'selected':'')+'>'+name+'</option>').join('')+
     '</select></div><div class="property"><label for="clip-titleAlign">Placement</label><select id="clip-titleAlign" data-prop="titleAlign"><option value="center">Center</option><option value="lower" '+(c.titleAlign==='lower'?'selected':'')+'>Lower</option></select></div>';
 }
 if(kind==='title'&&!caption){
   html+='<div class="section-label" data-title="Transform">COMPOSITION</div>';
   html+=range('Opacity','opacity',c.opacity,0,1,.01)+field('Horizontal offset','x',c.x,-2,2,.01)+field('Vertical offset','y',c.y,-2,2,.01);
   if(state.output.color)html+=range('Scale','scale',c.scale,.1,3,.05,false)+field('Rotation (degrees)','rotation',c.rotation??0,-360,360,1)+effectControls(c);
 }
 if(t.type==='video'&&['video','image'].includes(kind)){
   const managed=!!state.output.color||managedGradeActive(c);
   const gradeState=managed
     ? managedGradeReason({clip:c,asset:a}) || (managedGradeActive(c) ? 'Managed color grade active.' : 'Managed color grade inactive.')
     : gradeIsActive(gradeValues(c)) ? 'Creative grade applied.' : 'Neutral creative grade.';
   html+='<div class="section-label">COLOR GRADE</div><button class="button secondary" id="gradeOpen">Color grade…</button>'+
     `<p class="grade-note">${esc(gradeState)}</p>`+inputColorControls(c,a);
 }
 if((a?.hasAudio||kind==='audio'))html+='<div class="section-label">AUDIO MIX</div>'+range('Source volume','volume',c.volume,0,3,.05)+(!c.audioDetached?mixerControls(c,t):'');
 if(a?.kind==='video'&&a.hasAudio){
   const audioFormat=[a.audioSampleRate?Number(a.audioSampleRate)/1000+' kHz':'',a.audioChannelLayout||''].filter(Boolean).join(' · ');
   html+='<p class="dialog-note">'+(kind==='audio'?'Camera audio track':c.audioDetached?'Camera audio on a separate track':'Embedded camera audio')+
     (audioFormat?' · '+esc(audioFormat):'')+'</p>';
   if(kind==='video'&&!c.audioDetached&&!c.linkId)html+='<button type="button" id="separateCameraAudio" class="button secondary">Separate and link camera audio</button>';
   if(c.linkId&&(kind==='audio'||c.audioDetached))html+='<button type="button" id="unlinkCameraAudio" class="button secondary">Unlink camera audio</button>';
 }
 if(!caption&&(a || kind==='title')){
   html+='<div class="section-label">ANIMATION</div>'+animationControls(c);
   context.animation=JSON.stringify([animationProperty,c.keys?.[animationProperty]||[],c.start,c.end,c.speed,c.position]);
 }
 if(kind==='video')html+='<div class="property-actions"><button id="motionOpen" class="button secondary">Track / stabilize</button></div>';
 if(!caption)html+='<div class="section-label">TRANSITIONS</div>'+field('Fade in (s)','fadeIn',c.fadeIn,0,30,.05)+field('Fade out (s)','fadeOut',c.fadeOut,0,30,.05);
 if(t.type==='video'&&kind!=='title')html+='<div class="property"><label for="clip-wipe">Entrance wipe</label><select id="clip-wipe" data-prop="wipe">'+['none','right','left','down','up'].map(v=>'<option value="'+v+'" '+(v===(c.wipe||'none')?'selected':'')+'>'+v[0].toUpperCase()+v.slice(1)+'</option>').join('')+'</select></div>'+field('Wipe duration (s)','wipeDuration',c.wipeDuration??.5,.001,30,.05);
 html+='<div class="section-label">CLIP ACTIONS</div>';
 if(a?.kind==='video')html+='<div class="property-actions"><button id="makeProxyBtn" class="button secondary">Create 720p proxy</button></div><p class="dialog-note">Proxy playback uses a local copy. Export uses the original media.</p>';
 html+='<div class="property-actions"><button id="rippleDeleteBtn" class="button secondary">Ripple delete</button><button id="deleteClipInspector" class="button secondary">'+svg('trash')+' Remove clip</button><button id="duplicateClipInspector" class="button secondary">'+svg('copy')+' Duplicate</button></div>';
 }}
 groupInspector(html,context,bindInspector,refresh,viewRecorded);
}
function bindInspector(){
 bindTextEditForm();
 if($('expandNested'))$('expandNested').onclick=()=>commitEdit('expand');
 $('selectionCommands')?.addEventListener('click',commandDialog);
 bindInputColor();
 $('storageUsage')?.addEventListener('click',openProjectStorage);
 if($('gradeOpen'))$('gradeOpen').onclick=gradeDialog;
 $('inspectorContent').querySelectorAll('[data-proj]').forEach(el=>el.onchange=async()=>{
  try{
   if(el.dataset.proj==='fps'){
    const fps=rateChoice(el.value);
    const tracks=reframeCaptionTracks(state.tracks,rateValue(fps));
    const output={...state.output,fps};
    if(hasModernText(tracks))await checkTextLayout(tracks,output);
    snapshot();Object.assign(state,{tracks,output});
   }else{snapshot();state.name=el.value||'Untitled';}
   redraw();save();
  }catch(error){toast(error.message,true);if(el.isConnected)el.value=String(state.output.fps);}
 });
 if($('sequenceAspect')){
  $('sequenceAspect').onchange=event=>{
   const dimensions=sequenceDimensions.find(row=>row[0]===event.target.value);
   $('sequenceCustom').hidden=!!dimensions;
   if(dimensions)applySequenceDimensions(dimensions[2],dimensions[3]);
  };
  $('applySequenceSize').onclick=()=>applySequenceDimensions($('sequenceWidth').valueAsNumber,$('sequenceHeight').valueAsNumber);
 }
 $('inspectorContent').querySelectorAll('[data-prop]').forEach(el=>{
  let editing=false;
  el.onblur=()=>{editing=false;};
  el.oninput=()=>{
  const cur=sel();if(!cur || cur.track.locked || cur.clip.locked)return;const c=cur.clip,k=el.dataset.prop;
  if(c.linkId && ['position','duration','start','end','speed'].includes(k)){toast('Use timeline handles to trim the linked pair, or unlink for independent timing',true);renderInspector(true);return;}
  const v=el.type==='checkbox'?el.checked:el.type==='number'||el.type==='range'?el.valueAsNumber:el.value;
  if(Number.isNaN(v))return;
  const next={};
  if(k==='duration')next.end=c.start+atFrame(Math.max(1,frameIndex(clamp(v,0,1e12))))*(c.speed||1);
  else if(k==='position')next.position=frameTime(Math.max(0,v));
  else if(k==='end')next.end=Math.max(c.start+c.speed/sequenceRate(),v);
  else if(k==='start')next.start=Math.min(v,c.end-c.speed/sequenceRate());
  else next[k]=v;
  const asset=assetById(c.assetId);
  if(asset&&asset.kind!=='image')
    next.end=Math.min(next.end??c.end,asset.duration);
  if(Object.keys(next).every(key=>next[key]===c[key]))return;
  if(!editing){snapshot();editing=true;}
  Object.assign(c,next);
  if(el.type==='range'){const out=el.parentElement.querySelector('output');if(out)out.textContent=['opacity','volume'].includes(k)?Math.round(v*100)+'%':round(v);}
  if(c.textLayout)invalidateRendered();
  renderTimeline();syncPreview(true);save();
  };
 });
 $('rippleDeleteBtn')?.addEventListener('click',rippleDelete);
 $('separateCameraAudio')?.addEventListener('click',()=>commitEdit('extractAudio',{},[sel().clip.id]));
 $('unlinkCameraAudio')?.addEventListener('click',()=>commitEdit('unlink',{},[sel().clip.id]));
 bindMasteringControls();
 bindAnimation();
 $('motionOpen')?.addEventListener('click',openMotion);
 $('deleteClipInspector')?.addEventListener('click',removeSelected);$('duplicateClipInspector')?.addEventListener('click',duplicateSelected);
 $('makeProxyBtn')?.addEventListener('click',async()=>{const c=sel()?.clip;if(!c)return;try{await request('proxy','POST',{assetId:c.assetId});toast('Building a local 720p proxy. Editing continues.');}catch(e){toast(e.message,true);}});
}
function select(id){multiple.clear();selectedId=id;document.querySelectorAll('[data-clip]').forEach(el=>el.classList.toggle('selected',el.dataset.clip===id));renderInspector();}
function tickStep(){const n=duration();if(n<25)return 2;if(n<60)return 5;if(n<180)return 10;if(n<600)return 30;return 60;}
function defaultTrackColor(type){return type==='audio'?'#858585':'#a2a2a2';}
function trackToggle(track,key,label,icon){
 return `<button class="track-action ${track[key]?'on':''}" type="button" data-track-action="${key}" data-track="${track.id}"
  aria-pressed="${!!track[key]}" aria-label="${label}: ${esc(track.name)}" title="${label}">${svg(icon)}</button>`;
}
function trackHeader(track){
 const settings=track.role==='captions'?'Caption lane style':'Track settings';
 return `<div class="track-head">
  <div class="track-color" aria-hidden="true" style="background:${esc(track.color||defaultTrackColor(track.type))}"></div>
  <div class="track-info">
   <div class="track-name" role="button" tabindex="0" aria-label="Rename track: ${esc(track.name)}" title="${esc(track.name)} · Double-click to rename">${esc(track.name)}</div>
   <div class="track-actions">
    ${track.role==='captions'?'':trackToggle(track,'muted','Mute track','volume')}
    ${track.type==='video'?trackToggle(track,'hidden','Hide video','eye'):''}
    ${trackToggle(track,'locked','Lock track','lock')}
    <button class="track-action" type="button" data-track-settings="${track.id}" aria-label="${settings}: ${esc(track.name)}" title="${settings}">${svg('settings')}</button>
   </div>
  </div>
 </div>`;
}
async function renameTrack(track,trigger){
 if(!track)return;
 const project=state;
 const name=await askEditor({title:'Rename track',action:'Rename',field:{label:'Track name',value:track.name,maxLength:90},restore:trigger});
 if(!name||name===track.name||state!==project||trackById(track.id)!==track)return;
 snapshot();track.name=name;redraw();save();
 $('timelineContent').querySelector(`[data-track-row="${track.id}"] .track-name`)?.focus({preventScroll:true});
}
function renderTimeline(scrollOnly=false){if(!scrollOnly)rebuildIndex();const total=Math.max(24,duration()+6,timelineMarkerEnd()+6);const canvas=Math.max(1500,Math.ceil(total*zoom)+100);const step=tickStep();
 const viewport=$('timelineScroller');
 const viewStart=Math.max(0,(viewport.scrollLeft-600)/zoom),viewEnd=(viewport.scrollLeft+viewport.clientWidth+600)/zoom;
 viewport.dataset.first=viewStart;viewport.dataset.last=viewEnd;
 let html=`<div class="ruler-row"><div class="ruler-left">Time · ${rateLabel(state.output.fps)} fps</div><div class="ruler-lane" data-ruler style="width:${canvas}px;min-width:${canvas}px">`;
 for(let i=Math.floor(viewStart/step)*step;i<=Math.min(total,viewEnd);i+=step){html+=`<div class="ruler-tick" style="left:${i*zoom}px">${format(i).slice(3)}</div>`;}
 html+='</div></div>';
 for(const t of state.tracks){
 const rowClass=['track-row',t.type==='audio'?'audio-row':'',t.role==='captions'?'caption-row':'',t.muted?'is-muted':'',t.hidden?'is-hidden':'',t.locked?'is-locked':''].filter(Boolean).join(' ');
 html+=`<div class="${rowClass}" style="height:${t.height??defaultTrackHeight}px" data-track-row="${t.id}">${trackHeader(t)}<div class="track-lane" data-lane="${t.id}" style="width:${canvas}px;min-width:${canvas}px">`;
 for(const c of clipsIn(t,viewStart,viewEnd)){const a=assetById(c.assetId);const w=Math.max(5,lengthOf(c)*zoom);const left=Math.max(0,c.position*zoom);
 const wave=a?.hasAudio && t.type==='audio';
 const fraction=wave?(c.end-c.start)/Math.max(a.duration,.00001):1;
 const waveStyle=wave?'background-image:'+waveformImage(a.id,a.cacheId||a.id)+';background-size:'+100/fraction+'% 100%;background-position:'+100*c.start/Math.max(.00001,a.duration-(c.end-c.start))+'% center':'';
 const clipClass=['track-clip',t.type==='audio'?'audio-clip':'',t.role==='captions'?'caption-clip':c.kind==='title'?'title-clip':'',
  a?.missing?'clip-missing':'',c.locked?'clip-locked':'',chosenClip(c.id)?'selected':''].filter(Boolean).join(' ');
 const clipName=c.kind==='title'?c.text||'Title':a?.name||c.name||'Clip';
 const clipState=[a?.missing?'Offline':'',c.locked||t.locked?'Locked':''].filter(Boolean);
 const clipPrefix=clipState.length?clipState.join(' · ')+' · ':c.kind==='title'?t.role==='captions'?'CC · ':'T · ':t.type==='audio'?'♫ ':'';
 const clipTitle=[clipName,format(c.position)+' → '+format(endOf(c)),...clipState].join(' · ');
 html+=`<div class="${clipClass}" data-clip="${c.id}" data-parent="${t.id}" title="${esc(clipTitle)}" style="left:${left}px;width:${w}px"><div class="clip-bg" ${wave?`data-wave-id="${esc(a.id)}" data-wave-version="${esc(a.cacheId||a.id)}" style="${esc(waveStyle)}"`:a&&a.kind!=='audio'?`style="background-image:url('${esc(thumbnailUrl(a))}')"`:''}></div><div class="trim-handle trim-left" data-handle="left"></div><div class="clip-content"><strong>${esc(clipPrefix+clipName)}</strong><small>${w>88?format(lengthOf(c)).slice(3):''}</small></div><div class="trim-handle trim-right" data-handle="right"></div></div>`;
 }
 for(const c of clipsIn(t,viewStart,viewEnd))html+=boundaryBadge(t,c);
 html+='</div></div>';
 }
 html+='<div class="playhead" id="timelinePlayhead"></div><div id="timelineSnapGuide" class="snap-guide" hidden></div>';
 const scroller=$('timelineScroller');const sx=scroller.scrollLeft,sy=scroller.scrollTop;
 $('timelineContent').style.setProperty('--timeline-tick',step*zoom+'px');
 $('timelineContent').innerHTML=html;
 scroller.scrollLeft=sx;scroller.scrollTop=sy;
 $('timelineContent').querySelector('[data-ruler]').append(timelineRulerMarkers(viewStart,viewEnd));
 positionPlayhead();
 $('timelineContent').querySelectorAll('.track-name').forEach(el=>{
  const rename=()=>void renameTrack(trackById(el.closest('[data-track-row]').dataset.trackRow),el);
  el.ondblclick=rename;
  el.onkeydown=event=>{
   if(event.key!=='Enter'&&event.key!==' ')return;
   event.preventDefault();
   if(!event.repeat)rename();
  };
 });
 $('timelineContent').querySelectorAll('[data-track-settings]').forEach(b=>b.onclick=()=>{
  const track=trackById(b.dataset.trackSettings);
  if(track.role==='captions')openCaptionStyle();else trackSettings(track);
 });
 $('timelineContent').querySelectorAll('[data-track-action]').forEach(button=>button.onclick=event=>{
  event.stopPropagation();
  const {track,trackAction}=button.dataset,t=trackById(track);
  snapshot();t[trackAction]=!t[trackAction];redraw();save();
  $('timelineContent').querySelector(`[data-track="${track}"][data-track-action="${trackAction}"]`)?.focus({preventScroll:true});
 });
 bindBoundaryMarkers();$('timelineContent').querySelectorAll('[data-clip]').forEach(el=>el.onpointerdown=startClipGesture);
 $('timelineContent').querySelectorAll('[data-ruler]').forEach(el=>el.onpointerdown=startRulerGesture);
 $('timelineContent').querySelectorAll('[data-lane]').forEach(el=>{
  el.ondragover=e=>{
   if(e.dataTransfer.types.includes(boundaryDrag)){e.preventDefault();el.classList.add('drop-ready');e.dataTransfer.dropEffect='copy';return;}
   if(libraryDragAsset&&e.dataTransfer.types.includes(libraryDragType)){
    e.preventDefault();e.dataTransfer.dropEffect=previewLibraryDrop(e,el)?'copy':'none';
   }
  };
  el.ondragleave=e=>{if(!el.contains(e.relatedTarget)){el.classList.remove('drop-ready');clearLibraryDropFeedback();}};
  el.ondrop=e=>{
   el.classList.remove('drop-ready');if(dropBoundary(e,el))return;
   const id=e.dataTransfer.getData(libraryDragType);
   if(!id||id!==libraryDragAsset)return;
   e.preventDefault();e.stopPropagation();clearLibraryDrag();
   const track=trackById(el.dataset.lane),at=libraryDropFrame(e,el);
   if(placeAsset(assetById(id),track,autoAppendMedia?'place':'insert',at,null,{follow:true}))
    $('timelineScroller').focus({preventScroll:true});
  };
  el.ondblclick=e=>{if(e.target.closest('[data-clip]'))return;seek((e.clientX-el.getBoundingClientRect().left)/zoom);};
 });
}
function libraryDropFrame(event,lane){
 const time=clamp((event.clientX-lane.getBoundingClientRect().left)/zoom,0,1e12);
 return frameIndex(snapTo(time,null,{bypass:event.shiftKey}));
}
function clearLibraryDropFeedback(){
 for(const lane of libraryDropNodes){lane.classList.remove('drop-ready','drop-invalid');lane.querySelector('.library-drop-preview')?.remove();}
 libraryDropNodes=[];
}
function clearLibraryDrag(){
 clearLibraryDropFeedback();
 libraryDragAsset=null;libraryDropPreview=null;
}
function previewLibraryDrop(event,lane){
 const at=libraryDropFrame(event,lane),trackId=lane.dataset.lane,command=autoAppendMedia?'place':'insert';
 const key=[trackId,at,command,modified,libraryDragAsset,zoom].join('/');
 if(libraryDropPreview?.key!==key){
  try{
   const asset=assetById(libraryDragAsset);
   const args=placementArgs(asset,trackById(trackId),at);
   const change=editTimeline(state.tracks,state.assets,sequenceRate(),[],command,args,uid);
   masteringEditGuard(change.tracks,state.output,state.assets);
   const ranges=new Map([[trackId,[{start:atFrame(at),end:atFrame(at+frameIndex(lengthOf(args.clip))),fresh:true}]]]);
   for(const [id,affected] of change.changed||[]){
    const previous=new Map(trackById(id).clips.map(c=>[c.id,c.position]));
    const moved=change.tracks.find(t=>t.id===id).clips.filter(c=>affected.has(c.id)&&c.id!==args.clip.id&&c.position!==previous.get(c.id));
    if(!ranges.has(id))ranges.set(id,[]);
    ranges.get(id).push(...moved.map(c=>({start:atFrame(frameIndex(c.position)),end:atFrame(frameIndex(endOf(c)))})));
   }
   libraryDropPreview={key,ranges};
  }catch(error){libraryDropPreview={key,error:error.message};}
 }
 const {ranges,error}=libraryDropPreview;
 if(libraryDropPreview.painted===lane&&libraryDropNodes.length)return !error;
 clearLibraryDropFeedback();
 libraryDropPreview.painted=lane;
 for(const [id,spans] of ranges||[[trackId,[]]]){
  const target=id===trackId?lane:document.querySelector('[data-lane="'+id+'"]');
  if(!target)continue;
  const overlay=document.createElement('div');
  overlay.className='library-drop-preview';overlay.setAttribute('aria-hidden','true');
  for(const span of spans){
   const ghost=document.createElement('span');
   ghost.className=span.fresh?'drop-media-range':'drop-shift-range';
   ghost.style.left=span.start*zoom+'px';ghost.style.width=Math.max(2,(span.end-span.start)*zoom)+'px';
   overlay.append(ghost);
  }
  if(target===lane){
   const marker=document.createElement('span');
   marker.className='drop-insertion-line';marker.style.left=atFrame(at)*zoom+'px';
   const label=document.createElement('span');
   label.textContent=error||((autoAppendMedia?'Place ':'Insert ')+timecode(atFrame(at)));
   marker.append(label);overlay.append(marker);
   target.classList.add(error?'drop-invalid':'drop-ready');
  }
  libraryDropNodes.push(target);
  target.append(overlay);
 }
 return !error;
}
function positionPlayhead(){
 const p=$('timelinePlayhead'),frame=frameIndex(playhead),rate=sequenceRate();
 if(p&&isPlaying&&nativeSelected()&&p._paintFrame===frame&&p._paintRate===rate&&p._paintZoom===zoom)return;
 if(p){p._paintFrame=frame;p._paintRate=rate;p._paintZoom=zoom;if(p.style.left!=='151px')p.style.left='151px';p.style.transform='translateX('+(playhead*zoom)+'px)';}
 const head=$('playheadTime'),total=$('totalTime'),value=timecode(playhead),end=timecode(duration());
 if(head.textContent!==value)head.textContent=value;if(total.textContent!==end)total.textContent=end;
}
function seek(t,{scrubbing=false,marker=false}={}){
 if(renderedEnabled()&&renderedSound)pauseRendered();
 playhead=marker?t:clamp(frameTime(t),0,Math.max(0,duration()));
 if(isPlaying){playAt=playhead;playStart=transportNow();}
 positionPlayhead();syncPreview(true,scrubbing);
 if(!scrubbing)recoveryCheckpoint(false);
}
function snapTo(value,ignore=null,{bypass=false,guide=false,skipPlayhead=false}={}){
 value=Math.max(0,value);
 let nearest=0;
 let distance=Math.abs(value);
 const candidate=time=>{
  const delta=Math.abs(time-value);
  if(delta<=distance){nearest=time;distance=delta;}
 };
 const grid=$('snapGrid').value;
 if(snap && !bypass){
  if(!skipPlayhead)candidate(playhead);
  for(const track of state.tracks)for(const clip of track.clips){
   if(clip.id===ignore)continue;
   candidate(clip.position);candidate(endOf(clip));
  }
  if(grid!=='edges')candidate(atFrame(gridFrame(value,grid,sequenceRate())));
 }
 const snapped=snap && !bypass && distance<=Math.max(.08,9/zoom);
 const result=frameTime(snapped?nearest:value);
 if(guide)showSnapGuide(snapped?result:null);
 return result;
}
function showSnapGuide(time){
 const guide=$('timelineSnapGuide'),ruler=document.querySelector('.ruler-left');
 if(!guide)return;
 guide.hidden=time===null;
 if(time!==null)guide.style.left=((ruler?.offsetWidth||151)+time*zoom)+'px';
}
function startRulerGesture(event){
 if(event.button!==0)return;
 let queued=event,raf=null,moved=false;
 const targetAt=ev=>{
  const ruler=document.querySelector('[data-ruler]');
  if(!ruler)return playhead;
  return clamp(snapTo((ev.clientX-ruler.getBoundingClientRect().left)/zoom,null,
                  {bypass:ev.shiftKey,guide:true,skipPlayhead:true}),0,duration());
 };
 const update=()=>{
  raf=null;
  const target=targetAt(queued);
  if(frameIndex(target)===frameIndex(playhead))return;
  moved=true;seek(target,{scrubbing:true});
 };
 const move=ev=>{
  if(ev.pointerId!==event.pointerId)return;
  queued=ev;if(raf===null)raf=requestAnimationFrame(update);
 };
 const finish=ev=>{
  if(!['blur','keydown'].includes(ev.type)&&ev.pointerId!==event.pointerId)return;
  clipGesture=null;
  if(raf!==null)cancelAnimationFrame(raf);
  window.removeEventListener('pointermove',move);
  window.removeEventListener('pointerup',finish);
  window.removeEventListener('pointercancel',finish);
  window.removeEventListener('blur',finish);
  const target=ev.type==='pointerup'?targetAt(ev):playhead;
  showSnapGuide(null);
  if(frameIndex(target)!==frameIndex(playhead)||(moved&&nativeSelected()))seek(target);
  else if(moved)recoveryCheckpoint(false);
 };
 clipGesture=finish;
 update();
 window.addEventListener('pointermove',move);
 window.addEventListener('pointerup',finish);
 window.addEventListener('pointercancel',finish);
 window.addEventListener('blur',finish);
}
function startClipGesture(e){if(e.button!==0)return;const el=e.currentTarget,cid=el.dataset.clip,t=trackById(el.dataset.parent),c=t.clips.find(c=>c.id===cid);if(!c)return;
 e.stopPropagation();
 if(t.locked||c.locked){select(cid);return;}
 if(e.ctrlKey||e.metaKey){
   const set=new Set(editingIds());
   if(set.has(cid))set.delete(cid);else set.add(cid);
   multiple=set;selectedId=set.has(cid)?cid:(set.values().next().value||null);renderTimeline();renderInspector();return;
 }
 if(!chosenClip(cid))multiple.clear();
 selectedId=cid;document.querySelectorAll('.track-clip').forEach(node=>node.classList.toggle('selected',chosenClip(node.dataset.clip)));renderInspector();const handle=e.target.closest('[data-handle]');const mode=handle?.dataset.handle||'move';let startX=e.clientX,baseline=structuredClone(c),newTrack=null,moved=false;el.setPointerCapture(e.pointerId);let hover=null;
 const label=el.querySelector('.clip-content small');
 const asset=assetById(c.assetId);
 const anchor=mode==='right'?endOf(baseline):baseline.position;
 const point=(ev,guide)=>snapTo(anchor+(ev.clientX-startX)/zoom,c.id,{bypass:ev.shiftKey,guide});
 const move=ev=>{const target=point(ev,true);if(Math.abs(ev.clientX-startX)>2)moved=true;
   if(mode==='move'){
    el.style.left=(target*zoom)+'px';
    label.textContent=timecode(target)+' → '+timecode(target+lengthOf(baseline));
    const lane=document.elementFromPoint(ev.clientX,ev.clientY)?.closest('[data-lane]');
    if(hover&&hover!==lane)hover.classList.remove('drop-ready');
    if(lane&&lane.dataset.lane!==t.id){let dest=trackById(lane.dataset.lane),a=assetById(c.assetId);
      if(dest&&!dest.locked&&acceptsCaptionClip(dest,c)&&((c.kind==='title'||c.kind==='sequence')?dest.type==='video':canPlace(a,dest))){lane.classList.add('drop-ready');hover=lane;newTrack=dest;}else newTrack=null;
    }else{newTrack=null;hover=null;}
   }else{
    const from=mode==='left'?target:baseline.position;
    const to=mode==='right'?target:endOf(baseline);
    const length=to-from;
    const out=baseline.start+length*(baseline.speed||1);
    const inPoint=baseline.start+(target-baseline.position)*(baseline.speed||1);
    const timed=asset && asset.kind!=='image';
    if(length<1/sequenceRate()-.000001 || (timed && (mode==='left'?inPoint<-.000001:out>asset.duration+.000001))){
     label.textContent='Source or frame limit';
     return;
    }
    el.style.left=(from*zoom)+'px';
    el.style.width=Math.max(4,length*zoom)+'px';
    label.textContent=timecode(from)+' → '+timecode(to)+' · '+timecode(length);
   }
 };
 const up=ev=>{clipGesture=null;if(el.hasPointerCapture(e.pointerId))el.releasePointerCapture(e.pointerId);el.removeEventListener('pointermove',move);el.removeEventListener('pointerup',up);el.removeEventListener('pointercancel',up);el.removeEventListener('lostpointercapture',up);if(hover)hover.classList.remove('drop-ready');showSnapGuide(null);if(!moved||ev.type!=='pointerup'){renderTimeline(true);return;}
  const target=point(ev,false);
  const targetLane=document.elementFromPoint(ev.clientX,ev.clientY)?.closest('[data-lane]');
  if(mode==='move'&&targetLane&&!acceptsCaptionClip(trackById(targetLane.dataset.lane),c)){
   toast('Keep captions on the caption lane and other clips on regular tracks.',true);
   renderTimeline(true);
   return;
  }
  if(mode!=='move' || !newTrack || newTrack.id===t.id){
    const frames=frameIndex(target)-frameIndex(anchor);
    if(frames)commitEdit(mode==='move'?'move':mode==='left'?'trimLeft':'trimRight',{frames});
    else renderTimeline(true);
    return;
  }
  if(c.linkId||editingIds().length>1){toast('Move linked or multiple clips within their tracks, or unlink before changing tracks',true);redraw();return;}
  const next=structuredClone(baseline);
  if(masteringRecipe(newTrack,'normalization')&&masteringRecipe(next,'normalization')){
    toast('Bypass normalization on the clip or destination track before moving it there.',true);redraw();return;
  }
  next.position=target;
  if(next.position<0)next.position=0;
  if(JSON.stringify(next)!==JSON.stringify(baseline)||newTrack){snapshot();Object.assign(c,next);if(newTrack&&newTrack.id!==t.id){const a=assetById(c.assetId);t.clips.splice(t.clips.indexOf(c),1);c.kind=['title','sequence'].includes(c.kind)?c.kind:newTrack.type==='audio'?'audio':a.kind;newTrack.clips.push(c);}
   redraw();save();toast(`${mode==='move'?'Moved':'Trimmed'} clip to ${format(c.position)}`);
  }else renderTimeline();
 };
 clipGesture=up;
 el.addEventListener('pointermove',move);el.addEventListener('pointerup',up);el.addEventListener('pointercancel',up);el.addEventListener('lostpointercapture',up);
}
function splitSelected(){return commitEdit('split',{at:frameIndex(playhead)});}
function removeSelected(){return commitEdit('delete');}
function rippleDelete(){
 const hit=sel();if(!hit||hit.track.locked||hit.clip.locked)return;
 const {clip,track}=hit,tail=endOf(clip),shift=lengthOf(clip);
 if(track.role==='captions'){
  if(commitEdit('rippleDelete'))seek(Math.min(playhead,duration()));
  return;
 }
 if(clip.linkId||editingIds().length>1||track.clips.some(c=>c.position>=tail&&c.linkId))return toast('Ripple delete requires independent clips on this track',true);
 if(track.clips.some(c=>c!==clip && c.position>=tail && c.locked))return toast('Unlock downstream clips before a ripple delete',true);
 snapshot();track.clips=track.clips.filter(c=>c!==clip);
 for(const c of track.clips)if(c.position>=tail)c.position=frameTime(c.position-shift);
 selectedId=null;seek(Math.min(playhead,duration()));redraw();save();
}
function duplicateSelected(){return commitEdit('duplicate');}
function addTrack(type){
 snapshot();
 const existing=state.tracks.filter(t=>t.type===type).length+1;
 const video=type==='video';
 const track={id:uid(),name:`${video?'V':'A'}${existing} · ${video?'Overlay':'Audio'}`,type,
  muted:false,hidden:false,locked:false,volume:1,height:defaultTrackHeight,clips:[]};
 if(video)state.tracks.splice(state.tracks[0]?.role==='captions'?1:0,0,track);
 else state.tracks.push(track);
 redraw();save();
}
const gradeFilters={neutral:'',warm:'sepia(.17) saturate(1.12)',cool:'hue-rotate(6deg) saturate(.95)',vivid:'contrast(1.12) saturate(1.25)',cinematic:'contrast(1.13) saturate(.8)',mono:'grayscale(1)'};
function textMonitorNeedsHdrChoice(){
 const mode=$('playbackEngine').value;
 return !managedGradeMonitor&&accurateTextMonitor&&(hdrMonitorSource||state.output.color?.output==='hdr10')&&
   (mode==='interactive'||mode==='rendered'&&automaticComposited);
}
function managedMonitorRefusal(){
 if(!managedGradeMonitor)return '';
 if(!state.output.color)return `The managed grade requires a managed monitor. ${managedGradeSetup}`;
 if(nativeSelected())return 'Native GPU preview cannot show the managed grade. Select Composited for an SDR tone-mapped monitor, or view a paused Reference frame.';
 return '';
}
let managedMonitorBlocked=false;
function getActiveClips(){const vis=[];for(const t of [...programTracks].reverse())if(t.type==='video'&&!t.hidden&&(t.role!=='captions'||captionBurnIn()))for(const c of clipsIn(t,playhead,playhead))vis.push({c,t});return vis;}
function makePlayer(c,t,z){const a=assetById(c.assetId);if(!a)return null;const wrap=document.createElement('div');wrap.className='preview-layer';wrap.dataset.previewId=c.id;wrap.style.zIndex=z;
 if(c.kind==='title')return null;
 const prepared=waitingPlayers.get(c.id);waitingPlayers.delete(c.id);
 const media=a.kind==='image'?document.createElement('img'):(prepared?.media||sourceVideo(c));
 if(a.kind==='image')media.src='/media/'+a.id;if(media.tagName==='VIDEO'){media.preload='metadata';media.playsInline=true;media.autoplay=false;media.muted=false;media.disablePictureInPicture=true;}media.style.objectFit=c.fit==='cover'?'cover':'contain';wrap.appendChild(media);$('previewLayers').appendChild(wrap);return {media,wrap,clipId:c.id,aId:a.id};}
function syncPreview(force=false,scrubbing=false){if(!state)return;
 if(force)gradeDialogContextChanged();
 const empty=!state.tracks.some(t=>t.clips.length);
 if($('emptyPreview').hidden===empty)$('emptyPreview').hidden=!empty;
 if(empty||!duration()){
   if(renderedCurrent||renderedNext||renderedLoading||renderedPrefetch||pausedDemand)invalidateRendered();
   if(nativeState.prepared||nativeState.busy)void nativeStop();
   releaseInteractivePlayers();
   $('previewLayers').hidden=true;$('programResolution').hidden=true;
   if(empty)setProgramStatus('empty');
   else setProgramStatus('unsupported','No playable clips. Show a timeline track to preview it.');
   if(force)referenceChanged();
   return;
 }
 const refusal=managedMonitorRefusal();
 if(refusal){
   if(!managedMonitorBlocked){
     stopPlayback();invalidateRendered();
     if(nativeState.prepared||nativeState.busy)void nativeStop();
   }
   managedMonitorBlocked=true;
   releaseInteractivePlayers();
   $('previewLayers').hidden=true;$('programResolution').hidden=true;
   setProgramStatus('unsupported',refusal);
   if(force)referenceChanged();
   return;
 }
 managedMonitorBlocked=false;
 if(managedGradeMonitor&&$('playbackEngine').value==='interactive')chooseAutomaticComposited();
 if(textMonitorNeedsHdrChoice()){
   if(renderedEnabled()){
     $('playbackEngine').value='interactive';
     invalidateRendered();
   }
   $('previewLayers').hidden=true;
   $('programResolution').hidden=true;
   stopPlayback();
   releaseInteractivePlayers();
   setProgramStatus('unsupported','Titles and captions need Composited preview. Select it for a tone-mapped SDR monitor.');
   return;
 }
 if($('playbackEngine').value==='interactive'&&accurateTextMonitor){
   chooseAutomaticComposited();
   stopPlayback();
 }
 if($('playbackEngine').value==='interactive'&&masteredMonitor){
   if(masteredHdrSource){
     stopPlayback();
     releaseInteractivePlayers();
     $('previewLayers').hidden=true;$('programResolution').hidden=true;
     setProgramStatus('unsupported','Mastered audio with HDR footage: select Native GPU or choose Composited for an SDR monitor.');
     return;
   }
   stopPlayback();chooseAutomaticComposited();
 }
 if((transitionsOnTimeline()||state.output.color)&&$('playbackEngine').value==='interactive')chooseAutomaticComposited();
 $('programResolution').hidden=!(renderedEnabled()||nativeSelected());
 if(nativeSelected()||renderedEnabled())releaseInteractivePlayers();
 if(nativePreview(force,scrubbing)||renderedPreview(force,scrubbing))return;
 $('previewLayers').hidden=false;setProgramStatus('interactive');
 if(force)referenceChanged();
 const active=getActiveClips();
 const activeIds=new Set(active.map(x=>x.c.id));
 for(const [id,p] of activePlayers)if(!activeIds.has(id)||p.type!=='video'){
  recycleVideo(p);p.wrap?.remove();activePlayers.delete(id);
 }
 let z=1;
 for(const {c,t} of active){
  let player=activePlayers.get(c.id);if(!player){
   if(c.kind==='title'){const wrap=document.createElement('div');wrap.className='preview-title';wrap.dataset.previewId=c.id;$('previewLayers').appendChild(wrap);player={wrap,media:null,type:'video'};}
   else player={...makePlayer(c,t,z),type:'video'};
   activePlayers.set(c.id,player);
  }
  player.wrap.style.zIndex=z++;const elapsed=Math.max(0,playhead-c.position),left=Math.max(0,endOf(c)-playhead);const fi=c.fadeIn?Math.min(1,elapsed/c.fadeIn):1,fo=c.fadeOut?Math.min(1,left/c.fadeOut):1;player.wrap.style.opacity=clamp(animated(c,'opacity')*Math.min(fi,fo),0,1);
  if(c.kind==='title'){
   player.wrap.style.transform='translate('+animated(c,'x')*100+'%,'+animated(c,'y')*100+'%)';player.wrap.textContent=c.text||'';player.wrap.style.fontSize=(Math.max(8,Math.round($('previewStage').clientWidth*c.fontScale)))+'px';
   player.wrap.style.fontFamily=({segoe:'Segoe UI',arial:'Arial',georgia:'Georgia'})[c.titleFont||'segoe'];player.wrap.style.color=c.color;player.wrap.style.alignItems=c.titleAlign==='lower'?'flex-end':'center';
   continue;
  }
  const m=player.media;if(!m)continue;
  liveEffects(player,c);
  if(m.tagName==='VIDEO'){
    const sourceTime=c.start+(playhead-c.position)*c.speed;
    syncMediaTime(m,sourceTime,c.speed,force);
    mixSource(m,c,c.audioDetached||!audible(t)?0:t.volume*animated(c,'volume')*Math.min(fi,fo));
    if(isPlaying && m.paused)m.play().catch(()=>{});
    else if(!isPlaying&&!m.paused)m.pause();
  }
 }
 syncAudio(force);warmPlayers();
}
const audioPlayers=new Map();
function syncAudio(force=false){const active=[];
 for(const t of programTracks)if(t.type==='audio'&&audible(t))for(const c of clipsIn(t,playhead,playhead))active.push({t,c});
 const keys=new Set(active.map(x=>x.c.id));for(const [id,p] of audioPlayers)if(!keys.has(id)){p.pause();releaseStrip(p);p.remove();audioPlayers.delete(id);}
 for(const {t,c} of active){if(!c.assetId)continue;let m=audioPlayers.get(c.id);if(!m){m=document.createElement('audio');m.src=audioUrl(c.assetId);m.preload='metadata';document.body.appendChild(m);audioPlayers.set(c.id,m);}
  let target=c.start+(playhead-c.position)*c.speed;syncMediaTime(m,target,c.speed,force);
  const elapsed=playhead-c.position,remaining=endOf(c)-playhead;const ai=c.fadeIn?Math.min(1,elapsed/c.fadeIn):1,ao=c.fadeOut?Math.min(1,remaining/c.fadeOut):1;
  mixSource(m,c,t.volume*animated(c,'volume')*Math.min(ai,ao));
  if(isPlaying&&m.paused)m.play().catch(()=>{});else if(!isPlaying&&!m.paused)m.pause();
 }
}
let pendingPlayback=null,playbackFrame=null;
function stopPlayback({previewFailure=false}={}){
 pendingPlayback=null;
 cancelNativePlay();
 const wasPlaying=isPlaying;
 isPlaying=false;
 if(playbackFrame!==null)cancelAnimationFrame(playbackFrame);
 playbackFrame=null;
 nativePause();const resumePosition=pauseRendered(wasPlaying?playhead:null);
 if(renderedEnabled()&&(renderedLoading||renderedPrefetch)){
   renderedRequest++;renderedLoading=false;
   cancelRenderedOperation(renderedForeground);cancelRenderedOperation(renderedPrefetch);
   renderedForeground=renderedPrefetch=null;
 }
 if(resumePosition!=null){playhead=resumePosition;positionPlayhead();}
 recoveryCheckpoint(false);updateMeter.peak=0;updateMeter.lastPaint=undefined;$('masterMeter').value=-60;referenceChanged();showPlaybackAction(false);
 if(!previewFailure&&renderedEnabled()&&duration()&&!managedMonitorRefusal()&&!textMonitorNeedsHdrChoice()&&
    programmeFrame(playhead)<frameIndex(duration())&&!programmeContains(renderedCurrent,playhead))demandPausedPicture(programmeFrame(playhead));
 for(const p of activePlayers.values())p.media?.pause?.();for(const p of audioPlayers.values())p.pause();
}
async function playPause(){
 if(isPlaying||pendingPlayback||nativeState.pendingPlay){stopPlayback();return;}
 if(managedMonitorRefusal()||textMonitorNeedsHdrChoice())return syncPreview(true);
 if(nativeSelected())return nativePlayPause();
 if(duration()<=0)return toast('Add footage first',true);
 const intent={project:state,engine:$('playbackEngine').value};pendingPlayback=intent;
 showPlaybackAction(true);
 try{
  try{await initializeMixer();transportClock=mixer.state==='running'?mixer:null;}catch{transportClock=null;}
  if(pendingPlayback!==intent||state!==intent.project||$('playbackEngine').value!==intent.engine)return;
  if(playbackAtEnd()||!renderedEnabled()&&playhead>=duration()-.001)playhead=0;
  isPlaying=true;playAt=playhead;playStart=transportNow();syncPreview(true);schedulePlaybackFrame();
 }finally{
  if(pendingPlayback===intent){pendingPlayback=null;if(!isPlaying)showPlaybackAction(false);}
 }
}
function schedulePlaybackFrame(){
 if(isPlaying&&playbackFrame===null)playbackFrame=requestAnimationFrame(animate);
}
function playbackAtEnd(){
 return renderedEnabled()?programmeFrame(playhead)>=frameIndex(duration()):playhead>=duration();
}
function animate(){playbackFrame=null;if(!isPlaying)return;updateMeter();playhead=nativeSelected()?nativeClock():renderedEnabled()?renderedClock():playAt+(transportNow()-playStart)/1000;
 if(nativeSelected()&&playhead>=nativeDuration()){
  const trace=nativeState.completionTrace;
  if(trace?.generation===nativeState.generation)trace.gui_endpoint_ms=performance.now();
  playhead=nativeDuration();positionPlayhead();stopPlayback();
  if(trace?.generation===nativeState.generation)trace.gui_stopped_ms=performance.now();
  return;
 }
 if(!nativeSelected()&&playbackAtEnd()){
  stopPlayback();
  if(renderedEnabled()){
   playhead=programmeDuration();positionPlayhead();syncPreview(true);recoveryCheckpoint(false);
  }else seek(duration());
  return;
 }
 positionPlayhead();syncPreview(false);followTimelinePlayhead();schedulePlaybackFrame();
}

function followTimelinePlayhead(){
 const mode=$('timelineFollow').value;
 if(mode==='off'||performance.now()<timelineScrollManualUntil)return;
 const scroller=$('timelineScroller');
 const width=scroller.clientWidth, header=151;
 const local=header+playhead*zoom-scroller.scrollLeft;
 const anchor=mode==='center'?(width+header)/2:header+30;
 if(mode==='center'||local>width-45||local<header){
  scroller.scrollLeft=Math.max(0,header+playhead*zoom-anchor);
 }
}

function changeTimelineZoom(value,anchor=null){
 const next=clamp(value,14,190);
 if(next===zoom)return;
 const viewport=$('timelineScroller');
 const header=document.querySelector('.ruler-left')?.offsetWidth||151;
 const local=header+playhead*zoom-viewport.scrollLeft;
 const visible=local>=header&&local<=viewport.clientWidth;
 const x=anchor??(visible?local:(header+viewport.clientWidth)/2);
 const scroll=zoomScrollOffset(x,zoom,next,viewport.scrollLeft,header);
 zoom=next;
 $('timelineZoom').value=zoom;
 $('zoomLabel').textContent=zoom+' px/s';
 renderTimeline(true);
 viewport.scrollLeft=scroll;
 timelineScrollManualUntil=performance.now()+4000;
}
function redraw(){if(!state)return;rebuildIndex();paintMasteringAdmission();$('projectTitle').textContent=state.name;$('renderRes').textContent=`${state.output.width} × ${state.output.height} · ${rateLabel(state.output.fps)} fps`;$('exportEstimate').textContent=`${state.output.width===3840?'4K UHD':state.output.width+'p'} · ${rateLabel(state.output.fps)} fps · H.264`;
 document.querySelector('.export-feature strong').textContent=state.name;sizeMonitor();renderAssets();renderTimeline(true);renderInspector();
 const tracks=state.tracks.length,clips=state.tracks.reduce((n,t)=>n+t.clips.length,0);
 $('exportBtn').classList.toggle('primary',clips>0);
 $('exportBtn').classList.toggle('secondary',!clips);
 $('timelineStatus').textContent=`${tracks} ${tracks===1?'track':'tracks'} · ${clips} ${clips===1?'clip':'clips'}`;
 renderTimelineMarkerDialog();syncPreview(true);
}
function importLinked(){void selectMediaForIngest('files',paths=>
 runMediaTask(()=>request('media/start','POST',{paths,mode:'linked',autoProxy:useProxies})));}
function transferUI(name,detail,progress){$('transferOverlay').hidden=false;$('transferTitle').textContent=name;$('transferDetail').textContent=detail;$('transferBar').style.width=progress+'%';}
async function importDropped(files,trackId=null,pos=null){const supported=[...files];if(!supported.length)return toast('No supported video, image, or audio files found',true);
 if(mediaTaskPending||transferId)return toast('A media import is already running',true);
 transferStop=false;let imported=0,total= supported.reduce((s,f)=>s+f.size,0),done=0;
 await flushSave();
 try{
  for(let i=0;i<supported.length;i++){
   const file=supported[i];const res=await request('upload/start','POST',{name:file.name,size:file.size});transferId=res.id;let offset=res.offset||0;const chunk=Math.min(8*1024*1024,res.chunkBytes);
   while(offset<file.size){if(transferStop)throw new Error('Import cancelled');
    const end=Math.min(file.size,offset+chunk);transferUI(`Importing ${i+1} / ${supported.length}`,file.name,(done+offset)/total*100);
    const part=file.slice(offset,end);let response;
    for(let attempt=0;attempt<3;attempt++){
     try{const r=await fetch(`/api/upload/chunk?id=${res.id}&offset=${offset}`,{method:'PUT',body:part});response=await r.json();if(!r.ok)throw new Error(response.error||`Transfer HTTP ${r.status}`);break;}
     catch(e){if(attempt===2)throw e;await new Promise(r=>setTimeout(r,(attempt+1)*750));let status=await request('upload/status?id='+res.id);if(status.offset===end){response={offset:end};break;} if(status.offset!==offset)throw new Error('Transfer offset changed unexpectedly');}
    }
    offset=response.offset;$('transferBar').style.width=(((done+offset)/total)*100).toFixed(1)+'%';$('transferStats').textContent=`${fileSize(done+offset)} / ${fileSize(total)}`;
   }
   if(transferStop)throw new Error('Import cancelled');
   transferFinishing=true;
   const created=await request('upload/finish','POST',{id:res.id});
   transferFinishing=false;transferId=null;done+=file.size;imported++;
   if(!state.assets.some(a=>a.id===created.asset.id))state.assets.push(created.asset);
   if(transferStop)throw new Error('Import cancelled');
   const track=trackById(trackId);if(track&&canPlace(created.asset,track)){addAsset(created.asset,track,pos??0);}else if(trackId&&track){toast('Imported; drag asset to a compatible track',true);}
   else addAsset(created.asset);
   await flushSave();
  }
  toast(`Imported ${imported} file(s) locally. Large clips are supported.`);setTimeout(renderAssets,1300);
 }catch(e){if(transferId)await request('upload/cancel','POST',{id:transferId}).catch(()=>{});toast('Import stopped: '+e.message,true);}finally{transferId=null;transferFinishing=false;$('transferOverlay').hidden=true;redraw();void refreshLibraryEvidence();}
}
function openModal(id){
 const modal=$(id);
 if(activeOverlay?.modal===modal)return;
 if(activeOverlay)closeModal(activeOverlay.modal.id);
 const restore=document.activeElement;
 const background=[...document.body.children].filter(element=>
  element!==modal&&!element.inert&&!element.matches('script, svg, #toast'));
 for(const element of background)element.inert=true;
 activeOverlay={modal,restore,background};
 modal.hidden=false;
 modal.querySelector('[data-close]')?.focus({preventScroll:true});
}
function closeModal(id){
 if(activeOverlay?.modal.id!==id)return;
 const {modal,restore,background}=activeOverlay;
 modal.hidden=true;
 activeOverlay=null;
 for(const element of background)element.inert=false;
 if(restore?.isConnected)restore.focus({preventScroll:true});
}
function handleModalKey(event,modal){
 if(event.key==='Escape'){
  event.preventDefault();
  closeModal(modal.id);
  return;
 }
 if(event.key!=='Tab')return;
 const items=[...modal.querySelectorAll('button, input, select, textarea, a[href], summary, [tabindex]')]
  .filter(node=>node.tabIndex>=0&&!node.matches(':disabled')&&node.getClientRects().length);
 const first=items[0],last=items.at(-1),current=document.activeElement;
 if(!items.includes(current)||current===(event.shiftKey?first:last)){
  event.preventDefault();
  (event.shiftKey?last:first)?.focus();
 }
}
function setupLibraryResize(){
 const grip=$('libraryResize'),panel=$('mediaLibrary'),workspace=panel.parentElement;
 const limits=()=>{
  // Mirror the grid limits so assistive technology can announce the live range.
  const width=document.documentElement.clientWidth;
  if(width<=780)return [105,Math.max(105,width*.25)];
  if(width<=850)return [135,Math.max(135,Math.min(220,width*.31))];
  return [135,Math.max(135,Math.min(540,width*.81-308,width-536))];
 };
 const status=()=>{
  const [min,max]=limits();
  grip.setAttribute('aria-valuemin',String(min));
  grip.setAttribute('aria-valuemax',String(Math.floor(max)));
  grip.setAttribute('aria-valuenow',String(Math.min(Math.floor(max),panel.offsetWidth)));
 };
 const resize=value=>{
  const [min,max]=limits();
  workspace.style.setProperty('--library-width',Math.round(clamp(value,min,max))+'px');
  status();
 };
 grip.onkeydown=e=>{
  const edge={Home:limits()[0],End:limits()[1]}[e.key];
  const delta={ArrowLeft:-1,ArrowRight:1}[e.key];
  if(edge===undefined&&!delta)return;
  e.preventDefault();
  resize(edge??(panel.offsetWidth+delta*(e.shiftKey?40:10)));
 };
 grip.onpointerdown=e=>{
  if(e.button!==0)return;
  e.preventDefault();grip.focus();grip.setPointerCapture(e.pointerId);
  const width=panel.offsetWidth,start=e.clientX;
  grip.onpointermove=move=>resize(width+move.clientX-start);
  const finish=event=>{
   grip.onpointermove=null;
   grip.onpointerup=grip.onpointercancel=grip.onlostpointercapture=null;
   clipGesture=null;
   if(event.type!=='pointerup'&&event.type!=='lostpointercapture')resize(width);
   if(grip.hasPointerCapture(e.pointerId))grip.releasePointerCapture(e.pointerId);
  };
  clipGesture=grip.onpointerup=grip.onpointercancel=grip.onlostpointercapture=finish;
 };
 new ResizeObserver(status).observe(workspace);
}
function setAutoAppend(enabled){
 autoAppendMedia=enabled;
 const button=$('autoAppendMedia');
 button.setAttribute('aria-pressed',String(enabled));
 button.classList.toggle('active',enabled);
 button.querySelector('[aria-hidden]').textContent=enabled?'Append':'Insert';
 button.setAttribute('aria-label','Append media at end of track');
 button.title=enabled?'Add and double-click append. Drag to place freely.':'Add and double-click insert at the playhead. Drag to ripple insert.';
}
function saveEditorPreference(changes){
 editorPreferenceWrite=editorPreferenceWrite.then(()=>request('editor-preferences','POST',changes))
  .catch(error=>toast('Could not save editor preference: '+error.message,true));
}
async function browseExport(){
 const result=await request('export/browse','POST',{path:$('exportPath').value});
 if(result.cancelled)return false;
 $('exportPath').value=result.path;
 return true;
}
async function startExport(){
 const gradeRefusal=managedGradeDeliveryReason();
 if(gradeRefusal)return toast(gradeRefusal,true);
 const button=$('startRender'),project=state,overlay=activeOverlay;
 button.disabled=true;
 let started=false, restoreFocus=false;
 try{
  const delivery=$('exportWorkflow').value;
  const preserving=delivery==='hdr10plus-copy';
  const checkpoint=delivery==='hdr10plus-master'&&$('checkpointExport').checked;
  let frameRange;
  if(checkpoint&&$('checkpointRange').checked){
   const first=$('checkpointFirst').valueAsNumber,last=$('checkpointLast').valueAsNumber;
   if(!Number.isSafeInteger(first)||!Number.isSafeInteger(last+1)||first<0||last<first)
    throw Error('Enter whole first and last picture numbers in timeline order, starting at zero.');
   frameRange=[first,last+1];
  }
  if(!frameRange&&hasMastering()){
   if(modified>persisted)await flushSave();
   if(state.masteringAdmission)throw responseError(state.masteringAdmission);
  }
  const nativeProject=!$('nativeProjectExport').hidden&&$('useNativeProjectExport').checked;
  const firstExport=nativeProject&&$('nativeProjectPolicy').value==='first';
  const mixedFirstExport=nativeProject&&$('nativeProjectPolicy').value==='mixed-first';
  const mixedExport=nativeProject&&$('nativeProjectPolicy').value==='mixed';
  const needsComparison=nativeProject&&!firstExport&&!mixedFirstExport;
  const comparisonMaster=needsComparison?$('comparisonMaster').value:'';
  if(needsComparison&&!comparisonMaster)throw Error('Choose a verified comparison master for GPU rendering');
  const fixed=['samsung-hdr10plus','youtube-hdr'].includes(delivery);
  verifyCapturePrivacyControls();
  let renderSettings;
  if(!preserving){
  const custom=$('exportResolution').value==='custom';
  const w=fixed?3840:Number(custom?$('outputWidth').value:$('exportResolution').value);
  const h=fixed?2160:custom?Number($('outputHeight').value):w*9/16;
  const bitrate=fixed?0:$('outputBitrate').valueAsNumber;
  if(![w,h].every(v=>Number.isInteger(v)&&v>=16&&v<=16384&&v%2===0))throw Error('Choose even dimensions between 16 and 16384 pixels');
  if(!Number.isFinite(bitrate)||bitrate<0||bitrate>2000)throw Error('Invalid output bitrate');
   const color=await validatedColorFromControls();
   renderSettings={width:w,height:h,fps:fixed?60:rateChoice($('exportFps').value),crf:Number($('exportCrf').value),
                   preset:$('exportPreset').value,encoder:color?.output==='hdr10'?'libx265':$('encoderChoice').value,bitrate,color};
  }
  if(!$('exportPath').value.trim() && !await browseExport())return;
  const enteredPath=$('exportPath').value;
  const destination=await request('export/destination','POST',{path:enteredPath});
  if(state!==project)return;
  if(destination.exists){
   if((overlay&&activeOverlay!==overlay)||$('exportPath').value!==enteredPath)return;
   restoreFocus=true;
   const approved=await askEditor({title:'Replace existing export?',message:destination.path,action:'Replace MP4',danger:true});
   if(!approved||state!==project||$('exportPath').value!==enteredPath)return;
  }
  $('exportPath').value=destination.path;
  if(renderSettings && delivery==='render'){
   const tracks=reframeCaptionTracks(state.tracks,rateValue(renderSettings.fps));
   const output={...state.output,...renderSettings};
   if(hasModernText(tracks))await checkTextLayout(tracks,output);
   snapshot();Object.assign(state,{tracks,output});redraw();save();
  }
  await flushSave();
  const res=await request('export','POST',{path:destination.path,overwrite:destination.exists,delivery,
                                         ...(checkpoint?{checkpointExport:true,frameRange,
                                             checkpointX265Pool:Number($('checkpointPool').value),
                                             checkpointRasterOverlap:!$('checkpointRasterOverlapRow').hidden&&$('checkpointRasterOverlap').checked}:{}),
                                         ...(firstExport?{experimentalFirstExport:true}:needsComparison?{comparisonMaster}:{}),
                                         ...(mixedFirstExport?{experimentalMixedFirstExport:true}:{}),
                                         ...(mixedExport?{experimentalMixedExport:true}:{}),
                                         ...(delivery!=='render'&&!preserving?{settings:renderSettings}:{})});
  if(res.cancelled)return;
  started=true;
  $('renderProgress').hidden=false;$('openExportFolder').hidden=true;$('resumeRender').hidden=true;
  $('cancelRender').hidden=false;beginJobPoll('export');
  if(restoreFocus&&overlay===activeOverlay)$('cancelRender').focus({preventScroll:true});
 }catch(e){
  if(e.code==='mastering_admission')paintMasteringAdmission(e.message);
  toast('Export: '+e.message,true);
 }
 finally{
  if(!started){
   button.disabled=false;
   if(restoreFocus&&overlay===activeOverlay)button.focus({preventScroll:true});
  }
 }
}
async function resumeCheckpointExport(){
 const button=$('resumeRender'),project=state,overlay=activeOverlay;
 const {destination:resumePath,jobId}=button.dataset;
 button.disabled=true;
 let restoreFocus=false;
 try{
  const destination=await request('export/destination','POST',{path:resumePath});
  if(state!==project||jobId!==button.dataset.jobId)return;
  if(destination.exists){
   if(overlay&&activeOverlay!==overlay)return;
   restoreFocus=true;
   const approved=await askEditor({title:'Replace existing export when resumed?',message:destination.path,action:'Replace MP4 and resume',danger:true});
   if(!approved||state!==project||jobId!==button.dataset.jobId)return;
  }
  await request('export/resume','POST',{jobId,overwrite:destination.exists});
  $('startRender').disabled=true;
  $('cancelRender').hidden=false;
  button.hidden=true;
  beginJobPoll('export');
 }catch(error){toast('Resume export: '+error.message,true);}
 finally{
  button.disabled=false;
  if(restoreFocus&&overlay===activeOverlay)(button.hidden?$('cancelRender'):button).focus({preventScroll:true});
 }
}
function paintExportJob(j){
  $('renderProgress').hidden=false;
  $('renderMessage').textContent=j.message;$('renderPercent').textContent=j.percent+'%';$('renderBar').style.width=j.percent+'%';$('renderResult').textContent=j.error||j.path||'';
  const details=[];
  if(j.segment && j.stage!=='final-mux')details.push('Segment '+j.segment+' / '+j.segments);
  if(j.encoder)details.push(j.encoder);
  if(j.frames!=null)details.push(j.frames.toLocaleString()+' video frames');
  if(j.encodedSeconds!=null)details.push(j.encodedSeconds.toFixed(2)+'s encoded');
  if(j.fps)details.push(j.fps.toFixed(1)+' processing fps');
  if(j.elapsedSeconds!=null)details.push(j.elapsedSeconds.toFixed(1)+'s elapsed');
  if(j.status==='rendering' && j.activityAge!=null)details.push(
   j.activityAge>=15?'No FFmpeg progress reported for '+Math.floor(j.activityAge)+'s':'Last progress '+j.activityAge.toFixed(1)+'s ago');
  if(j.fallback)details.push(j.fallback);
  if(j.deliveredBackend==='reference' && j.gpuAdmissionReason)details.push(j.gpuAdmissionReason);
  if(j.status==='rendering'&&j.rasterOverlapStatus&&['checkpoint-encode','checkpoint-verify','checkpoint-repair'].includes(j.stage)){
   details.push(j.rasterOverlapStatus);
  }
  if(j.status==='done'&&j.reusedCheckpoints!=null){
   details.push(j.reusedCheckpoints+' reused checkpoints',j.repairedCheckpoints+' repaired checkpoints');
   if(j.rasterOverlapCheckpoints!=null){
    details.push('Raster overlap · '+j.rasterOverlapCheckpoints+' parallel / '+j.rasterOverlapSequentialCheckpoints+' sequential');
   }
  }
  const audioMeasurement=masteringExportMeasurement(j);
  if(audioMeasurement)details.push(audioMeasurement);
  $('renderDetails').textContent=details.join(' · ');
  const resume=$('resumeRender');
  resume.hidden=!(j.resumable&&j.jobId&&['interrupted','cancelled','error'].includes(j.status));
  if(!resume.hidden){resume.dataset.jobId=j.jobId;resume.dataset.destination=j.resumeDestination;}
  $('openExportFolder').hidden=j.status!=='done' || !document.documentElement.classList.contains('native-ready');
}
function beginJobPoll(which,onDone){clearInterval(renderPoll);renderPoll=setInterval(async()=>{try{const d=await request('jobs');const j=d[which];if(which==='export')paintExportJob(j);
 else $('diskHint').textContent=j.message;
 if(['done','error','cancelled','interrupted'].includes(j.status)){clearInterval(renderPoll);renderPoll=null;$('startRender').disabled=false;$('cancelRender').hidden=true;if(which==='export'&&j.status==='done')toast('Export saved: '+j.path);if(j.status==='error')toast(j.error||'Render failed',true);onDone?.(j);}
 }catch(e){clearInterval(renderPoll);renderPoll=null;toast(e.message,true);}},900);}
function proposalText(){let t=$('proposalJson').value.trim();if(t.startsWith('```'))t=t.replace(/^```(?:json)?\s*/,'').replace(/\s*```$/,'');return JSON.parse(t);}
async function makeReviewPack(){try{await flushSave();$('reviewStatus').textContent='Rendering program frames locally…';const r=await request('review','POST',$('reviewCurrentFrame').checked?{frames:[Math.min(frameIndex(playhead),Math.max(0,frameIndex(duration())-1))]}:{});$('reviewPackLink').href=r.url;$('reviewPackLink').hidden=false;$('reviewStatus').textContent=`Review ZIP ready: ${r.frames} frames, ${fileSize(r.bytes)}. No full-size footage included.`;}catch(e){$('reviewStatus').textContent=e.message;}}
async function makeReviewVideo(){try{await flushSave();$('reviewVideoLink').hidden=true;$('reviewStatus').textContent='Rendering a compressed 720p review MP4…';const r=await request('review/video','POST',{});beginJobPoll('export',status=>{if(status.status==='done'){$('reviewVideoLink').href=r.url;$('reviewVideoLink').hidden=false;$('reviewStatus').textContent='Review ready — attach this MP4 here in ChatGPT.';}else $('reviewStatus').textContent=status.error||status.message;});}catch(e){$('reviewStatus').textContent=e.message;}}
async function analyzeAi(){const b=$('analyzeBtn');b.disabled=true;$('aiResults').textContent='Sending up to 8 sampled JPEG frames and project manifest to OpenAI API. Original video files stay local.';try{await flushSave();let r=await request('ai/analyze','POST',{apiKey:$('apiKey').value,goal:$('aiGoal').value});$('proposalJson').value=JSON.stringify(r,null,2);proposalToken=null;$('applyAiBtn').disabled=true;$('aiResults').textContent=`${r.summary||''}\n\n${(r.suggestions||[]).map(x=>'• '+x).join('\n')}\n\n${r.shotsSent} frames sent. Review changes before applying.`;}catch(e){$('aiResults').textContent='AI error: '+e.message;}finally{b.disabled=false;}}
async function previewAi(){try{await flushSave();const p=proposalText();const r=await request('ai/preview','POST',{proposal:p});proposalToken=r.approvalToken;proposalSnapshot=$('proposalJson').value;$('applyAiBtn').disabled=!r.count;$('aiResults').textContent=`${r.summary||'AI edit plan'}\n\n${r.changes.map(c=>'• '+c).join('\n')||'Advice only — no automatic edits.'}\n\nReview the track and clip changes above before approving.`;}catch(e){$('aiResults').textContent=e.message;}}
async function applyAi(){
 if(aiWritePending)return;
 const project=state,token=proposalToken,text=proposalSnapshot;
 const current=()=>state===project&&token===proposalToken&&text===$('proposalJson').value;
 if(!token||!current())return toast('Preview the exact proposal first',true);
 aiWritePending=true;
 try{
  const approved=await askEditor({title:'Apply previewed edits?',message:'The approved edits will update your timeline.',action:'Apply edits'});
  if(!approved||!current())return;
  await flushSave();
  if(!current())return;
  const r=await request('ai/apply','POST',{proposal:proposalText(),approvalToken:token});
  if(state!==project)return;
  snapshot();state=r.state;selectedId=null;proposalToken=null;$('applyAiBtn').disabled=true;redraw();
  $('aiResults').textContent='Applied '+r.changes.length+' edits. Use Undo Last AI Apply to revert.';
 }catch(error){$('aiResults').textContent=error.message;}
 finally{aiWritePending=false;}
}
async function undoAi(){
 if(aiWritePending)return;
 const project=state;
 aiWritePending=true;
 try{
  if(!await askEditor({title:'Undo last AI changes?',action:'Undo AI edits'})||state!==project)return;
  const r=await request('ai/undo','POST',{});
  if(state!==project)return;
  invalidateRendered();redoStack.push(editHistoryEntry());undoStack.pop();state=r.state;selectedId=null;redraw();
  $('aiResults').textContent='AI edits undone. Redo restores the approved edits.';
 }catch(error){$('aiResults').textContent=error.message;}
 finally{aiWritePending=false;}
}
function setup(){
 setupRenderedPreview();setupReference();$('editCommands').onclick=commandDialog;
 $('motionPresetsBtn').onclick=motionPresetDialog;setupBoundaryControl();
 let pendingScroll=false;
 $('timelineScroller').onscroll=()=>{
   if(pendingScroll||!state)return;pendingScroll=true;
   requestAnimationFrame(()=>{pendingScroll=false;const v=$('timelineScroller'),left=v.scrollLeft/zoom,right=(v.scrollLeft+v.clientWidth)/zoom;
     if((left>0&&left<Number(v.dataset.first)+100/zoom)||right>Number(v.dataset.last)-100/zoom)renderTimeline(true);
   });
 };
 $('linkBtn').onclick=importLinked;$('firstImport').onclick=importLinked;$('fileInput').onchange=e=>{if(e.target.files.length)void importDropped(e.target.files);e.target.value='';};
 setupMediaLibrary();
 const view=$('libraryView'),assetList=$('assetList');
 view.onchange=()=>{saveEditorPreference({libraryView:view.value});renderAssets();};
 assetList.onclick=e=>{
  if(e.target.closest('#clearLibraryFilters')){
   clearLibraryFilters({focus:true});
   return;
  }
  const card=e.target.closest('[data-asset]');
  if(!card)return;
  const asset=assetById(card.dataset.asset);
  if(e.target.closest('[data-source]'))sourceMonitor(asset);
  if(e.target.closest('[data-add]'))addLibraryAsset(asset);
  if(e.target.closest('[data-select]'))selectLibraryAsset(asset.id,e.ctrlKey||e.metaKey);
 };
 assetList.ondblclick=e=>{
  const card=e.target.closest('[data-asset]');
  if(card?.draggable&&e.target.closest('[data-select]'))addLibraryAsset(assetById(card.dataset.asset));
 };
 assetList.onkeydown=e=>{
  const button=e.target.closest('[data-select]');
  if(!button)return;
  if((e.ctrlKey||e.metaKey)&&(e.code==='Space'||e.key==='Enter')){
   e.preventDefault();
   if(!e.repeat)selectLibraryAsset(button.closest('[data-asset]').dataset.asset,true);
  }else if(['ArrowDown','ArrowUp','ArrowLeft','ArrowRight','Home','End'].includes(e.key)){
   const choices=[...assetList.querySelectorAll('[data-select]')];
   const columns=getComputedStyle(assetList).gridTemplateColumns.split(' ').filter(size=>parseFloat(size)>0).length||1;
   const delta={ArrowDown:columns,ArrowUp:-columns,ArrowLeft:-1,ArrowRight:1}[e.key];
   const index=e.key==='Home'?0:e.key==='End'?choices.length-1:clamp(choices.indexOf(button)+delta,0,choices.length-1);
   e.preventDefault();choices[index]?.focus();
  }
 };
 assetList.ondragstart=e=>{
  const card=e.target.closest('[data-asset]');
  if(!card?.draggable||e.target.closest('.asset-actions'))return;
  clearLibraryDrag();
  libraryDragAsset=card.dataset.asset;
  e.dataTransfer.setData(libraryDragType,libraryDragAsset);e.dataTransfer.effectAllowed='copy';
 };
 window.addEventListener('dragend',clearLibraryDrag);
 $('mediaLibrary').addEventListener('pointerdown',e=>{
  if(!e.target.closest('button,input,select,label,a'))$('mediaLibrary').focus({preventScroll:true});
 });
 setupLibraryResize();
 $('showRemovedMedia').onchange=()=>{
  librarySelection.clear();renderAssets();
  if($('libraryArchive').hidden)$('linkBtn').focus();
 };
 $('libraryRemove').onclick=changeLibrarySelection;
 $('performanceBtn').onclick=()=>{stopPlayback();openModal('performanceModal');};$('performanceRun').onclick=performanceTest;$('performanceApply').onclick=applyPerformancePreview;
 $('aiBtn').onclick=()=>{
  const review=$('reviewVideoBtn');
  review.disabled=managedGradeMonitor;
  $('managedReviewNote').hidden=!managedGradeMonitor;
  if(managedGradeMonitor)$('reviewVideoLink').hidden=true;
  openModal('aiModal');
 };$('exportBtn').onclick=openExport;$('helpBtn').onclick=()=>openModal('helpModal');
 document.querySelectorAll('[data-close]').forEach(b=>b.onclick=()=>closeModal(b.dataset.close));
 document.querySelectorAll('.modal-overlay').forEach(modal=>{
  const heading=modal.querySelector('h2');
  if(heading&&!heading.id)heading.id=modal.id+'Title';
  modal.setAttribute('role','dialog');
  modal.setAttribute('aria-modal','true');
  if(heading)modal.setAttribute('aria-labelledby',heading.id);
  modal.onclick=event=>{if(event.target===modal)closeModal(modal.id);};
 });
 $('playBtn').onclick=playPause;$('stepBack').onclick=()=>seek(playhead-1/sequenceRate());$('stepForward').onclick=()=>seek(playhead+1/sequenceRate());$('jumpStart').onclick=()=>seek(0);
 $('undoBtn').onclick=()=>restoreHistory(undoStack,redoStack);$('redoBtn').onclick=()=>restoreHistory(redoStack,undoStack);
 $('splitBtn').onclick=splitSelected;$('duplicateBtn').onclick=duplicateSelected;$('deleteBtn').onclick=removeSelected;
 $('snapBtn').onclick=()=>{snap=!snap;$('snapBtn').classList.toggle('active',snap);$('snapBtn').setAttribute('aria-pressed',String(snap));};
 $('autoAppendMedia').onclick=()=>{
  setAutoAppend(!autoAppendMedia);
  saveEditorPreference({autoAppendMedia});
 };
 $('timelineFollow').onchange=()=>{timelineScrollManualUntil=0;if(isPlaying)followTimelinePlayhead();};
 $('addVideoTrack').onclick=()=>addTrack('video');$('addAudioTrack').onclick=()=>addTrack('audio');$('addTitle').onclick=()=>void addTitle();
 $('timelineZoom').oninput=e=>changeTimelineZoom(Number(e.target.value));
 $('zoomOut').onclick=()=>{$('timelineZoom').value=Math.max(14,zoom-15);$('timelineZoom').oninput({target:$('timelineZoom')});};
 $('zoomIn').onclick=()=>{$('timelineZoom').value=Math.min(190,zoom+15);$('timelineZoom').oninput({target:$('timelineZoom')});};
 const timelineViewport=$('timelineScroller');
 timelineViewport.addEventListener('wheel',event=>{
  timelineScrollManualUntil=performance.now()+4000;
  if(!event.ctrlKey)return;
  event.preventDefault();
  if(event.deltaY)changeTimelineZoom(zoom+(event.deltaY<0?12:-12),
                                     Math.max(151,event.clientX-timelineViewport.getBoundingClientRect().left));
 },{passive:false});
 timelineViewport.addEventListener('pointerdown',e=>{
  timelineScrollManualUntil=performance.now()+4000;
  if(!e.target.closest('button,select,input,a'))timelineViewport.focus({preventScroll:true});
 },true);
 document.querySelectorAll('[data-tab]').forEach(b=>b.onclick=()=>{insTab=b.dataset.tab;syncInspectorTabs();renderInspector();});
 $('startRender').onclick=()=>void startExport();$('cancelRender').onclick=()=>void request('job/cancel','POST',{job:'export'});
 $('browseExport').onclick=()=>void browseExport().catch(e=>toast(e.message,true));
 $('openExportFolder').onclick=()=>void request('export/open-folder','POST',{}).catch(e=>toast(e.message,true));
 $('reviewPackBtn').onclick=()=>void makeReviewPack();$('reviewVideoBtn').onclick=()=>void makeReviewVideo();$('openChat').onclick=()=>window.open('https://chatgpt.com/','_blank','noopener');
 $('analyzeBtn').onclick=()=>void analyzeAi();$('previewAiBtn').onclick=()=>void previewAi();$('applyAiBtn').onclick=()=>void applyAi();$('undoAiBtn').onclick=()=>void undoAi();
 $('proposalJson').oninput=()=>{proposalToken=null;$('applyAiBtn').disabled=true;};$('transferCancel').onclick=()=>{transferStop=true;if(transferFinishing)void request('job/cancel','POST',{job:'media'}).catch(error=>toast(error.message,true));toast('Cancel requested');};
 document.addEventListener('keydown',e=>{
  if(e.defaultPrevented||e.isComposing||e.keyCode===229||document.querySelector('dialog[open], [data-editor-popover]:not([hidden]), [popover]:popover-open'))return;
  if(activeOverlay){handleModalKey(e,activeOverlay.modal);return;}
  if(!$('transferOverlay').hidden||!$('dropOverlay').hidden)return;
  if(clipGesture||libraryDragAsset){
   if(e.key==='Escape'){e.preventDefault();clipGesture?.(e);clearLibraryDrag();}
   return;
  }
  if(state)handleEditorShortcut(e);
 });
 // Browser Files never expose original filesystem paths; chunked local streaming
 // is essential for 4.5+ GB drag-and-drop without whole-file buffering.
 let dragCount=0;
 window.addEventListener('dragenter',e=>{if(e.dataTransfer?.types.includes('Files')){e.preventDefault();dragCount++;$('dropOverlay').hidden=false;}});
 window.addEventListener('dragover',e=>{if(e.dataTransfer?.types.includes('Files')){e.preventDefault();e.dataTransfer.dropEffect='copy';}});
 window.addEventListener('dragleave',e=>{if(e.dataTransfer?.types.includes('Files')){dragCount=Math.max(0,dragCount-1);if(!dragCount)$('dropOverlay').hidden=true;}});
 window.addEventListener('drop',e=>{if(e.dataTransfer?.types.includes('Files')){e.preventDefault();e.stopPropagation();dragCount=0;$('dropOverlay').hidden=true;const lane=e.target.closest('[data-lane]');let id=lane?.dataset?.lane,p=lane?clamp((e.clientX-lane.getBoundingClientRect().left)/zoom,0,1e12):null;if(!state?.desktop)void importDropped(e.dataTransfer.files,id,p);}});
}
(async()=>{setup();try{
 const [project,app,preferences]=await Promise.all([request('state'),request('app-info'),
  request('editor-preferences').catch(()=>({autoAppendMedia:true,libraryView:'grid'}))]);
 document.querySelectorAll('[data-app-version]').forEach(el=>{el.textContent=app.version;});
 setAutoAppend(preferences.autoAppendMedia);$('libraryView').value=preferences.libraryView;
 state=project;redraw();setupStudio();setupWorkspace(preferences.workspace,preferences.shortcuts);setupTimelineClipboard();await setupNative();await recoveryInitialize();void refreshLibraryEvidence();
}catch(e){toast('Editor failed to initialize: '+e.message,true);}})();
