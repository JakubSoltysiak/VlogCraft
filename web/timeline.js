// Prefix maxima also find long clips which begin before the visible range.
let laneIndex=new Map();
let sequenceEnd=0,programTracks=[];

const sequenceDimensions = [
  ['1280x720','16:9 · 1280 × 720',1280,720],
  ['1920x1080','16:9 · 1920 × 1080',1920,1080],
  ['2560x1440','16:9 · 2560 × 1440',2560,1440],
  ['3840x2160','16:9 · 3840 × 2160',3840,2160],
  ['7680x4320','16:9 · 7680 × 4320',7680,4320],
  ['9:16','9:16 · 2160 × 3840',2160,3840],
  ['1:1','1:1 · 2160 × 2160',2160,2160],
  ['4:3','4:3 · 2880 × 2160',2880,2160],
  ['21:9','21:9 · 2520 × 1080',2520,1080],
];

function gridFrame(seconds,interval,fps){
  return interval==='frame'
    ? Math.round(seconds*fps)
    : Math.round(Math.round(seconds/Number(interval))*Number(interval)*fps);
}

function zoomScrollOffset(anchor,oldZoom,newZoom,scroll,trackHeader){
  return Math.max(0,((scroll+anchor-trackHeader)/oldZoom)*newZoom+trackHeader-anchor);
}

async function applySequenceDimensions(width,height){
  if(![width,height].every(n=>Number.isInteger(n)&&n>=16&&n<=16384&&n%2===0)){
    toast('Enter even dimensions between 16 and 16384 pixels.',true);
    return;
  }
  if(width===state.output.width && height===state.output.height)return;
  const output={...state.output,width,height};
  try{
    if(hasModernText(state.tracks))await checkTextLayout(state.tracks,output);
  }catch(error){toast(error.message,true);renderInspector();return;}
  stopPlayback();
  snapshot();
  state.output=output;
  redraw();
  save();
}

let masteredMonitor=false,hdrMonitorSource=false,masteredHdrSource=false,accurateTextMonitor=false,managedGradeMonitor=false;
function rebuildIndex(){
  masteredMonitor=typeof hasMastering==='function'&&hasMastering();
  laneIndex=new Map();sequenceEnd=0;
  programTracks=playbackTracks(state.tracks);
  managedGradeMonitor=hasManagedGrade(state.tracks);
  accurateTextMonitor=visibleModernText(programTracks,state.output);
  const visible=new Set(programTracks.filter(t=>t.type==='video'&&!t.hidden).flatMap(t=>t.clips.map(c=>c.assetId)));
  hdrMonitorSource=state.assets.some(a=>visible.has(a.id)&&(a.hdr||['smpte2084','arib-std-b67'].includes(a.colorTransfer)));
  masteredHdrSource=masteredMonitor&&hdrMonitorSource;
  for(const track of new Set([...state.tracks,...programTracks])){
    const clips=track.clips.slice().sort((a,b)=>a.position-b.position);
    const ends=[];let max=0;
    for(const clip of clips){max=Math.max(max,endOf(clip));ends.push(max);}
    laneIndex.set(track,{clips,ends});
    if(!track.hidden)sequenceEnd=Math.max(sequenceEnd,max);
  }
}
function clipsIn(track,from,to){
  const index=laneIndex.get(track);
  if(!index)return [];
  let lo=0,hi=index.ends.length;
  while(lo<hi){const mid=Math.floor((lo+hi)/2);if(index.ends[mid]<=from)lo=mid+1;else hi=mid;}
  const visible=[];
  for(let i=lo;i<index.clips.length && index.clips[i].position<=to;i++){
    if(endOf(index.clips[i])>from)visible.push(index.clips[i]);
  }
  return visible;
}
function audible(t){
  return !t.muted && (!programTracks.some(track=>track.solo) || t.solo);
}
function trackSettings(t){
  const dialog=document.createElement('dialog');
  dialog.className='motion-dialog track-settings-dialog';
  dialog.setAttribute('aria-labelledby','trackSettingsHeading');
  dialog.innerHTML=`<form method="dialog">
    <h2 id="trackSettingsHeading">Track settings</h2>
    <div class="property"><label for="trackSettingsName">Name</label><input id="trackSettingsName" name="name" maxlength="90" required autofocus></div>
    <div class="prop-row">
      <div class="property"><label for="trackSettingsColor">Color</label><input id="trackSettingsColor" name="color" type="color"></div>
      <div class="property"><label for="trackSettingsHeight">Height (px)</label><input id="trackSettingsHeight" name="height" type="number" min="42" max="150" required></div>
    </div>
    <div class="property"><label for="trackSettingsGain">Track gain (0–3)</label><input id="trackSettingsGain" name="gain" type="number" min="0" max="3" step=".01" required></div>
    <div class="property"><label class="inline-check"><input name="solo" type="checkbox"> Solo audio</label></div>
    <div class="property"><label for="trackSettingsOrder">Track order</label><select id="trackSettingsOrder" name="order"></select></div>
    <div class="property-actions"><button class="button secondary track-mastering" type="button">Mastering…</button><button class="button secondary track-settings-cancel" type="button">Cancel</button><button class="button primary">Save</button></div>
  </form>`;
  document.body.appendChild(dialog);const form=dialog.querySelector('form'),f=form.elements;
  f.name.value=t.name;f.color.value=t.color||defaultTrackColor(t.type);f.height.value=t.height??defaultTrackHeight;
  f.gain.value=t.volume;f.solo.checked=!!t.solo;
  state.tracks.forEach((track,i)=>{if(t.type===track.type&&track.role!=='captions')f.order.add(new Option((i+1)+' · '+track.name,String(i),false,track===t));});
  form.querySelector('.track-settings-cancel').onclick=()=>dialog.close();
  form.querySelector('.track-mastering').onclick=()=>{dialog.close();openTrackMastering(t.id);};
  form.onsubmit=e=>{
    e.preventDefault();snapshot();const dest=Number(f.order.value);
    Object.assign(t,{name:f.name.value.trim()||t.name,color:f.color.value,height:f.height.valueAsNumber,volume:f.gain.valueAsNumber,solo:f.solo.checked});
    const old=state.tracks.indexOf(t);state.tracks.splice(old,1);state.tracks.splice(dest,0,t);
    redraw();save();dialog.close();
  };
  dialog.onclose=()=>dialog.remove();dialog.showModal();
}
function sourceMonitor(a) {
  if(a.missing)return toast('Relink the missing source first',true);
  const dlg=document.createElement('dialog');
  dlg.className='motion-dialog source-dialog';
  dlg.setAttribute('aria-labelledby','sourceMonitorHeading');
  dlg.setAttribute('aria-describedby','sourceMonitorName');
  const still=a.kind==='image';
  dlg.innerHTML=`<h2 id="sourceMonitorHeading">Source Monitor</h2>
    <p class="source-name" id="sourceMonitorName"></p>
    <div class="source-media"></div><div class="source-marks"></div>
    <p class="source-validation" role="status"></p>
    <div class="property-actions source-placement">
      <button class="button secondary close-source">Close</button>
      <select class="compact-select" aria-label="Placement" id="sourcePlacement"><option value="append">Append</option><option value="insert">Insert at playhead</option><option value="overwrite">Overwrite at playhead</option></select>
      <button class="button primary insert-source">Place clip</button>
    </div>`;
  document.body.appendChild(dlg);$('sourceMonitorName').textContent=a.name;
  const message=dlg.querySelector('.source-validation');
  const media=document.createElement(still?'img':a.kind==='audio'?'audio':'video');
  media.src=seekUrl(a.id);
  if(still)media.alt=a.name;
  else media.controls=true;
  dlg.querySelector('.source-media').appendChild(media);
  let marks={start:0,end:a.duration};
  if(!still){
    const host=dlg.querySelector('.source-marks');
    host.innerHTML=`<div class="prop-row">
      <div class="property"><label for="sourceIn">Source in (s)</label><input id="sourceIn" type="number" step="any" min="0"></div>
      <div class="property"><label for="sourceOut">Source out (s)</label><input id="sourceOut" type="number" step="any" min="0"></div>
    </div>
    <div class="property-actions"><button class="text-button" id="markIn">Mark in (I)</button><button class="text-button" id="markOut">Mark out (O)</button></div>`;
    $('sourceIn').value=0;$('sourceOut').value=a.duration;
    $('markIn').onclick=()=>{$('sourceIn').value=media.currentTime;};$('markOut').onclick=()=>{$('sourceOut').value=media.currentTime;};
    host.oninput=()=>{message.textContent='';};
    dlg.onkeydown=e=>{
      if(e.target.matches('input, select, textarea')||e.ctrlKey||e.altKey||e.metaKey)return;
      if(e.key.toLowerCase()==='i')$('markIn').click();
      if(e.key.toLowerCase()==='o')$('markOut').click();
    };
  }
  dlg.querySelector('.close-source').onclick=()=>dlg.close();dlg.onclose=()=>{media.pause?.();dlg.remove();};
  dlg.querySelector('.insert-source').onclick=()=>{
    message.textContent='';
    if(!still){
      marks={start:$('sourceIn').valueAsNumber,end:$('sourceOut').valueAsNumber};
      if(!Number.isFinite(marks.start)||!Number.isFinite(marks.end)||marks.start<0||marks.end>a.duration+.001||marks.end<=marks.start){
        message.textContent='Choose in and out points within the source.';
        return;
      }
    }
    const chosen=sel()?.track;
    const t=chosen&&canPlace(a,chosen)?chosen:defaultTrack(a.kind==='audio'?'audio':'video');
    if(!t||t.locked){
      message.textContent='Unlock a compatible destination track.';
      return;
    }
    if(placeAsset(a,t,$('sourcePlacement').value,frameIndex(playhead),still?null:marks))dlg.close();
  };
  if(a.kind==='video')preciseSource(dlg,a,media);
  dlg.showModal();
}
