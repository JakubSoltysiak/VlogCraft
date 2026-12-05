// One tick is 1/120000 second, an exact divisor of all supported frame periods.
const timelineMarkerTicksPerSecond=120000;
let activeTimelineMarkerId=null;

function validTimelineMarkerLabel(label){
 return typeof label==='string'&&!!label.trim()&&[...label].length<=90
  &&!/[\u0000-\u001F\u007F\uD800-\uDFFF]/u.test(label);
}
function validTimelineMarkerHistory(markers){
 if(!Array.isArray(markers))return [];
 const ids=new Set();
 return markers.filter(marker=>{
  if(!marker||typeof marker.id!=='string'||!/^[a-zA-Z0-9_-]{1,64}$/.test(marker.id)||ids.has(marker.id)
    ||!validTimelineMarkerLabel(marker.label)
    ||!Number.isSafeInteger(marker.positionTick)||marker.positionTick<0)return false;
  ids.add(marker.id);return true;
 });
}

function timelineMarkers(){return state?.markers??[];}
function orderedTimelineMarkers(){
 return [...timelineMarkers()].sort((a,b)=>a.positionTick-b.positionTick);
}
function timelineMarkerTime(marker){return marker.positionTick/timelineMarkerTicksPerSecond;}
function timelineMarkerEnd(){
 return timelineMarkers().reduce((end,marker)=>Math.max(end,marker.positionTick),0)/timelineMarkerTicksPerSecond;
}
function timelineMarkerFrameTick(frame){return frame*Math.round(timelineMarkerTicksPerSecond/sequenceRate());}
function playheadMarkerTick(){
 const marker=!isPlaying&&timelineMarkers().find(item=>timelineMarkerTime(item)===playhead);
 return marker?marker.positionTick:timelineMarkerFrameTick(frameIndex(playhead));
}

function commitTimelineMarkers(markers,selectedId){
 snapshot({markerOnly:true});
 state.markers=markers;
 activeTimelineMarkerId=selectedId;
 renderTimeline(true);
 renderTimelineMarkerDialog();
 save();
}

function addTimelineMarker(){
 if(!state)return false;
 const positionTick=playheadMarkerTick();
 if(!Number.isSafeInteger(positionTick)||positionTick<0){toast('The current frame is outside the marker time range.',true);return false;}
 const markers=timelineMarkers(),labels=new Set(markers.map(marker=>marker.label));
 let number=1;
 while(labels.has('Marker '+number))number++;
 const marker={id:uid(),label:'Marker '+number,positionTick};
 commitTimelineMarkers([...markers,marker],marker.id);
 toast('Added '+marker.label+' at '+timecode(timelineMarkerTime(marker)));
 return true;
}

function jumpToTimelineMarker(marker){
 activeTimelineMarkerId=marker.id;
 const time=timelineMarkerTime(marker);
 if(isPlaying&&time>=duration())stopPlayback();
 seek(time,{marker:true});
 const viewport=$('timelineScroller');
 const header=viewport.querySelector('.ruler-left')?.offsetWidth??151;
 const x=header+time*zoom-viewport.scrollLeft;
 if(x<header||x>viewport.clientWidth-16){
  viewport.scrollLeft=Math.max(0,time*zoom-(viewport.clientWidth-header)/2);
  timelineScrollManualUntil=performance.now()+4000;
 }
}

function navigateTimelineMarker(direction){
 if(!state)return false;
 const tick=playheadMarkerTick(),markers=orderedTimelineMarkers();
 const marker=direction<0
  ? markers.findLast(item=>item.positionTick<tick)
  : markers.find(item=>item.positionTick>tick);
 if(!marker){toast(markers.length?(direction<0?'No previous marker.':'No next marker.'):'No timeline markers yet.');return false;}
 jumpToTimelineMarker(marker);
 return true;
}
function previousTimelineMarker(){return navigateTimelineMarker(-1);}
function nextTimelineMarker(){return navigateTimelineMarker(1);}

function timelineRulerMarkers(viewStart,viewEnd){
 const result=document.createDocumentFragment(),groups=[];
 for(const marker of orderedTimelineMarkers()){
  const time=timelineMarkerTime(marker);
  if(time<viewStart||time>viewEnd)continue;
  const x=time*zoom,previous=groups.at(-1);
  if(previous&&x-previous.x<15)previous.items.push(marker);
  else groups.push({x,items:[marker]});
 }
 for(const {x,items} of groups){
  const marker=items[0],button=document.createElement('button');
  const title=items.length>1?`${items.length} nearby markers · Open timeline markers`
   :`${marker.label} · ${timecode(timelineMarkerTime(marker))}`;
  button.type='button';
  button.className='timeline-marker'+(items.length>1?' grouped':'');
  button.dataset.timelineMarker=marker.id;
  button.style.left=x+'px';
  button.title=title;button.setAttribute('aria-label',title);
  button.onpointerdown=event=>event.stopPropagation();
  button.onclick=()=>items.length===1?jumpToTimelineMarker(marker):openTimelineMarkers(marker.id);
  result.append(button);
 }
 return result;
}

function markerTickFromTimecode(value){
 const parts=/^(\d+):([0-5]\d):([0-5]\d):(\d{2,3})$/.exec(value.trim());
 if(!parts)return null;
 const [,hours,minutes,seconds,frames]=parts.map(Number),rate=Math.round(sequenceRate());
 const tick=timelineMarkerFrameTick(((hours*60+minutes)*60+seconds)*rate+frames);
 return frames<rate&&Number.isSafeInteger(tick)?tick:null;
}

function renderTimelineMarkerDialog(focusSelected=false){
 if(!$('timelineMarkersDialog')?.open)return;
 const markers=orderedTimelineMarkers(),list=$('timelineMarkerList');
 const selected=markers.find(marker=>marker.id===activeTimelineMarkerId)??markers[0];
 activeTimelineMarkerId=selected?.id??null;
 list.replaceChildren();
 let selectedButton;
 for(const marker of markers){
  const row=document.createElement('li'),button=document.createElement('button');
  const label=document.createElement('span'),position=document.createElement('span');
  position.className='timeline-marker-timecode';
  label.textContent=marker.label;position.textContent=timecode(timelineMarkerTime(marker));
  if(marker.positionTick%timelineMarkerFrameTick(1)!==0)
   position.title=`Nearest sequence frame to tick ${marker.positionTick} (1/120000 second per tick)`;
  button.type='button';button.append(label,position);
  button.setAttribute('aria-pressed',String(marker===selected));
  button.onclick=()=>{activeTimelineMarkerId=marker.id;renderTimelineMarkerDialog(true);};
  if(marker===selected)selectedButton=button;
  row.append(button);list.append(row);
 }
 $('timelineMarkersEmpty').hidden=!!selected;
 $('timelineMarkerForm').hidden=!selected;
 if(selected){
  $('timelineMarkerLabel').value=selected.label;
  $('timelineMarkerTimecode').value=timecode(timelineMarkerTime(selected));
  delete $('timelineMarkerTimecode').dataset.tick;
 }
 $('timelineMarkerMessage').textContent='';
 if(focusSelected)(selectedButton??$('closeTimelineMarkers')).focus();
}

function editTimelineMarker(event){
 event.preventDefault();
 const markers=timelineMarkers(),selected=markers.find(marker=>marker.id===activeTimelineMarkerId);
 if(!selected)return;
 const name=$('timelineMarkerLabel'),position=$('timelineMarkerTimecode'),message=$('timelineMarkerMessage');
 const label=name.value.trim();
 if(!validTimelineMarkerLabel(label)){
  message.textContent='Enter a marker label of 1 to 90 characters.';name.focus();return;
 }
 const parsed=markerTickFromTimecode(position.value);
 let positionTick=parsed;
 if(position.dataset.tick!==undefined)positionTick=Number(position.dataset.tick);
 else if(parsed===timelineMarkerFrameTick(frameIndex(timelineMarkerTime(selected))))positionTick=selected.positionTick;
 if(!Number.isSafeInteger(positionTick)||positionTick<0){
  message.textContent='Enter a timecode in hours, minutes, seconds, and frames for this sequence rate.';position.focus();return;
 }
 if(label!==selected.label||positionTick!==selected.positionTick)
  commitTimelineMarkers(markers.map(marker=>marker===selected?{...marker,label,positionTick}:marker),selected.id);
 message.textContent='Marker saved.';
}

function openTimelineMarkers(preselect=null){
 if(!state)return false;
 let dialog=$('timelineMarkersDialog');
 if(!dialog){
  dialog=document.createElement('dialog');
  dialog.id='timelineMarkersDialog';dialog.className='dialog timeline-marker-dialog';
  dialog.setAttribute('aria-labelledby','timelineMarkersTitle');
  dialog.innerHTML=`
   <header class="dialog-top">
    <h2 id="timelineMarkersTitle">Timeline markers</h2>
    <button class="icon-btn modal-close" type="button" id="closeTimelineMarkers" aria-label="Close timeline markers">${svg('close')}</button>
   </header>
   <div class="dialog-body">
    <p id="timelineMarkersEmpty">No markers yet. Use Add timeline marker in the Timeline menu to mark the playhead.</p>
    <ul id="timelineMarkerList" aria-label="Project markers"></ul>
    <form id="timelineMarkerForm">
     <label for="timelineMarkerLabel">Label</label>
     <input id="timelineMarkerLabel" maxlength="180">
     <label for="timelineMarkerTimecode">Timecode</label>
     <div class="timeline-marker-time">
      <input id="timelineMarkerTimecode" placeholder="00:00:00:00" spellcheck="false">
      <button class="button secondary" type="button" id="timelineMarkerUsePlayhead">Use Playhead</button>
     </div>
     <div class="timeline-marker-actions">
      <button class="button primary" type="submit">Apply Changes</button>
      <button class="button secondary" type="button" id="jumpTimelineMarker">Jump to Marker</button>
      <button class="button secondary" type="button" id="removeTimelineMarker">Delete Marker</button>
     </div>
     <p id="timelineMarkerMessage" role="status"></p>
    </form>
   </div>`;
  document.body.append(dialog);
  dialog.onclose=()=>{if(document.activeElement===document.body)$('timelineScroller').focus({preventScroll:true});};
  $('closeTimelineMarkers').onclick=()=>dialog.close();
  $('timelineMarkerForm').onsubmit=editTimelineMarker;
  $('timelineMarkerTimecode').oninput=event=>{delete event.target.dataset.tick;};
  $('timelineMarkerUsePlayhead').onclick=()=>{
   const position=$('timelineMarkerTimecode'),tick=playheadMarkerTick();
   position.value=timecode(tick/timelineMarkerTicksPerSecond);position.dataset.tick=String(tick);
  };
  $('jumpTimelineMarker').onclick=()=>{
   const marker=timelineMarkers().find(item=>item.id===activeTimelineMarkerId);
   if(marker){dialog.close();jumpToTimelineMarker(marker);$('timelineScroller').focus({preventScroll:true});}
  };
  $('removeTimelineMarker').onclick=()=>{
   const markers=orderedTimelineMarkers(),index=markers.findIndex(marker=>marker.id===activeTimelineMarkerId);
   if(index<0)return;
   const [removed]=markers.splice(index,1);
   commitTimelineMarkers(markers,(markers[index]??markers.at(-1))?.id);
   ($('timelineMarkerList').querySelector('[aria-pressed=true]')??$('closeTimelineMarkers')).focus();
   toast('Deleted '+removed.label);
  };
 }
 if(preselect)activeTimelineMarkerId=preselect;
 if(!dialog.open)dialog.showModal();
 renderTimelineMarkerDialog(true);
 return true;
}
