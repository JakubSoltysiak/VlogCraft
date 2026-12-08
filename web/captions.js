/* Titles and independent captions use the sequence clock and the shared raster. */
'use strict';

const captionStyleDefaults={titleFont:'segoe',fontScale:.046,color:'white',titleAlign:'lower',captionBackground:true};
const textFonts={segoe:'Segoe UI',arial:'Arial',georgia:'Georgia'};
const textColors=['white','yellow','cyan','black','#f5ce8a','#a6ffdf'];
const textCharacterLimit=4096;
const captionLane=()=>state?.tracks.find(track=>track.role==='captions');
const captionBurnIn=()=>state.output.captionBurnIn!==false;
let subtitleFileBusy=false;

function textContentError(value,caption){
  if([...value].length>textCharacterLimit)return 'Limit text to '+textCharacterLimit.toLocaleString()+' characters.';
  if(/[\u0000-\u0008\u000B-\u001F\uD800-\uDFFF]/u.test(value))return 'Text contains an unsupported control character.';
  if(caption&&value.split('\n').some(line=>!line.trim()))return 'Each caption line needs text. Remove any blank lines.';
  return '';
}

function newTextClip(layout,first,last,text,style){
  return {
    id:uid(),kind:'title',assetId:null,textLayout:layout,text,position:atFrame(first),start:0,end:atFrame(last-first),
    speed:1,volume:0,opacity:1,scale:1,x:0,y:0,grade:'neutral',fit:'contain',fadeIn:0,fadeOut:0,locked:false,...style,
  };
}

function captionInsertion(cues){
  if(!cues.length)throw Error('The subtitle file contains no cues.');
  const tracks=structuredClone(state.tracks);
  let lane=tracks.find(track=>track.role==='captions');
  if(!lane){
    lane={id:uid(),type:'video',role:'captions',name:'Captions',color:'#ead48e',
      volume:1,muted:false,hidden:false,locked:false,captionStyle:{...captionStyleDefaults},clips:[]};
    tracks.unshift(lane);
  }
  requireTimelineUnlocked(lane);
  if(lane.clips.length+cues.length>captionLaneLimit)throw Error('The caption lane can hold up to 10,000 cues.');
  const style={...captionStyleDefaults,...lane.captionStyle};
  const created=cues.map(({first,last,text})=>{
    if(!Number.isSafeInteger(first)||!Number.isSafeInteger(last)||first<0||last<=first)
      throw Error('Each caption needs at least one sequence frame.');
    const error=textContentError(text,true);
    if(error)throw Error('Caption at frame '+first+'. '+error);
    return newTextClip('caption',first,last,text,style);
  });
  lane.clips.push(...created);
  requireCaptionLane(lane,sequenceRate());
  return {tracks,first:created[0]};
}

function visibleModernText(tracks,output){
  return tracks.some(track=>track.type==='video'&&!track.hidden&&
    (track.role!=='captions'||output.captionBurnIn!==false)&&
    track.clips.some(clip=>clip.textLayout==='title'||clip.textLayout==='caption'));
}

function hasModernText(tracks){
  return tracks.some(track=>track.clips.some(clip=>clip.textLayout||clip.kind==='sequence'&&hasModernText(clip.children)));
}

async function checkTextLayout(tracks,output){
  const project=state,revision=modified;
  await request('captions/check','POST',{tracks,output});
  if(state!==project||modified!==revision)throw Error('The project changed while checking the text. Try the edit again.');
}

function showTextEditError(form,error){
  if(form?.isConnected)form.querySelector('[data-text-error]').textContent=error.message;
  else toast(error.message,true);
}

function showTextClip(id,{focus=false}={}){
  select(id);
  document.dispatchEvent(new CustomEvent('vlogcraft:clip-inspector'));
  if(focus)$('graphicText')?.focus({preventScroll:true});
}

function commitTextTracks(tracks,{id,focus=false}={}){
  snapshot();
  state.tracks=tracks;
  if(id){multiple.clear();selectedId=id;}
  redraw();save();
  if(id)showTextClip(id,{focus});
}

function titleTrack(){return state?.tracks.find(track=>track.type==='video'&&track.role!=='captions'&&!track.locked);}
function titleTrackReason(){return titleTrack()?'':'Unlock a regular video track first.';}

async function addTitle(preset='center'){
  try{
    const track=titleTrack();
    if(!track)throw Error(titleTrackReason());
    const first=frameIndex(playhead),last=first+frameIndex(4);
    const clip=newTextClip('title',first,last,preset==='lower'?'Lower third':'Title',{
      titleFont:'segoe',fontScale:preset==='lower'?.042:.055,color:'white',titleAlign:preset,
    });
    const tracks=state.tracks.map(item=>item===track?{...item,clips:[...item.clips,clip]}:item);
    await checkTextLayout(tracks,state.output);
    commitTextTracks(tracks,{id:clip.id,focus:true});
  }catch(error){toast(error.message,true);}
}

function addCaptionReason(){
  const lane=captionLane(),at=frameIndex(playhead);
  if(lane?.locked)return 'Unlock the caption lane first.';
  if(lane?.clips.some(clip=>{
    const [first,last]=captionFrameRange(clip,sequenceRate());
    return first<=at&&at<last;
  }))return 'Choose a free frame on the caption lane.';
  return '';
}

async function addCaption(){
  try{
    const reason=addCaptionReason();
    if(reason)throw Error(reason);
    const first=frameIndex(playhead),fps=sequenceRate(),clips=captionLane()?.clips||[];
    const next=clips.reduce((nearest,clip)=>{
      const [start]=captionFrameRange(clip,fps);
      return start>first?Math.min(nearest,start):nearest;
    },Infinity);
    const {tracks,first:created}=captionInsertion([{first,last:Math.min(first+frameIndex(2),next),text:'Caption'}]);
    await checkTextLayout(tracks,state.output);
    commitTextTracks(tracks,{id:created.id,focus:true});
  }catch(error){toast(error.message,true);}
}

function textStyleControls(style,{caption=false,disabled=false}={}){
  const options=(values,current)=>Object.entries(values)
    .map(([id,label])=>'<option value="'+esc(id)+'" '+(id===current?'selected':'')+'>'+esc(label)+'</option>').join('');
  const colors=Object.fromEntries(textColors.map(color=>[color,color]));
  if(style.color&&!Object.hasOwn(colors,style.color))colors[style.color]=style.color;
  return `<fieldset class="text-style-fields" aria-label="${caption?'Caption style':'Title style'}" ${disabled?'disabled':''}>
    <div class="prop-row"><div class="property"><label>Font<select name="titleFont">${options(textFonts,style.titleFont||'segoe')}</select></label></div>
    <div class="property"><label>Placement<select name="titleAlign">${options({center:'Center',lower:'Lower'},style.titleAlign||'center')}</select></label></div></div>
    <div class="prop-row"><div class="property"><label>Size (% of frame width)<input type="number" name="fontPercent" min="1" max="15" step="any" value="${Number(((style.fontScale||.055)*100).toFixed(4))}" required></label></div>
    <div class="property"><label>Color<select name="color">${options(colors,style.color||'white')}</select></label></div></div>
    ${caption?`<label class="caption-check"><input type="checkbox" name="captionBackground" ${style.captionBackground!==false?'checked':''}> Contrast background</label>`:''}
    </fieldset>`;
}

function formTextStyle(form,caption){
  const f=form.elements;
  return {titleFont:f.titleFont.value,fontScale:f.fontPercent.valueAsNumber/100,color:f.color.value,titleAlign:f.titleAlign.value,
    ...(caption?{captionBackground:f.captionBackground.checked}:{})};
}

function textEditForm(clip,track){
  const caption=track.role==='captions',modern=!!clip.textLayout,locked=track.locked||clip.locked;
  const [first,last]=captionFrameRange(clip,sequenceRate());
  const label=caption?'Caption':'Title';
  return `<section class="text-editor">
    ${caption?`<div class="caption-navigation">
      <button type="button" class="text-button" id="captionInspectorPrevious" aria-label="Previous caption" ${adjacentCaption(-1)?'':'disabled'}>‹ Previous</button>
      <button type="button" class="text-button" id="captionInspectorList">Caption list…</button>
      <button type="button" class="text-button" id="captionInspectorNext" aria-label="Next caption" ${adjacentCaption(1)?'':'disabled'}>Next ›</button>
    </div>`:''}
    <form id="graphicEditForm" data-graphic-id="${esc(clip.id)}">
      <div class="property"><label for="graphicText">${label} text</label><textarea id="graphicText" name="graphicText" rows="4" aria-describedby="graphicTextStatus" ${locked?'readonly':''}>${esc(clip.text||'')}</textarea></div>
      ${modern?`<div class="prop-row">
        <div class="property"><label for="graphicFirst">First frame</label><input id="graphicFirst" name="first" type="number" min="0" step="1" value="${first}" required ${locked?'readonly':''}></div>
        <div class="property"><label for="graphicLast">End frame (exclusive)</label><input id="graphicLast" name="last" type="number" min="1" step="1" value="${last}" required ${locked?'readonly':''}></div>
      </div>${textStyleControls(clip,{caption,disabled:locked})}`:''}
      <p id="graphicTextStatus" class="text-edit-error" data-text-error role="status">${locked?'Unlock this clip and track to edit.':''}</p>
      <button class="button secondary" type="submit" ${locked?'disabled':''}>Apply ${label.toLowerCase()} changes</button>
    </form>
  </section>`;
}

function bindTextEditForm(){
  $('captionInspectorPrevious')?.addEventListener('click',()=>navigateCaption(-1));
  $('captionInspectorNext')?.addEventListener('click',()=>navigateCaption(1));
  $('captionInspectorList')?.addEventListener('click',openCaptionList);
  const form=$('graphicEditForm');
  if(!form)return;
  form.elements.graphicText.value=sel().clip.text||'';
  // Enter in the text area only inserts a newline. Apply commits the complete form.
  form.onsubmit=async event=>{
    event.preventDefault();
    const button=form.querySelector('button[type="submit"]');
    if(button.disabled)return;
    const editing=sel();
    const {clip,track}=editing||{};
    if(!clip||clip.id!==form.dataset.graphicId||track.locked||clip.locked)return;
    const caption=track.role==='captions';
    const value=form.elements.graphicText.value;
    const error=textContentError(value,caption);
    if(error){showTextEditError(form,Error(error));return;}
    const next={...clip,text:value};
    if(clip.textLayout){
      const first=form.elements.first.valueAsNumber,last=form.elements.last.valueAsNumber;
      const duration=atFrame(last-first);
      if(!Number.isSafeInteger(first)||!Number.isSafeInteger(last)||first<0||atFrame(first)>1e12||last<=first||duration*clip.speed>100000){
        showTextEditError(form,Error('Choose whole sequence frames, with an end after the first frame and a duration of at most 100,000 seconds.'));
        return;
      }
      Object.assign(next,formTextStyle(form,caption));
      const [wasFirst,wasLast]=captionFrameRange(clip,sequenceRate());
      if(first!==wasFirst)next.position=atFrame(first);
      if(last-first!==wasLast-wasFirst)next.end=clip.start+duration*clip.speed;
    }
    if(Object.keys(next).every(key=>next[key]===clip[key]))return;
    const tracks=state.tracks.map(item=>item===track?{...item,clips:item.clips.map(c=>c===clip?next:c)}:item);
    const inputs=[...form.querySelectorAll('input,textarea,select,button')];
    const enabled=inputs.filter(input=>!input.disabled);
    for(const input of enabled)input.disabled=true;
    form.querySelector('[data-text-error]').textContent='';
    try{
      requireCaptionLane(tracks.find(item=>item.id===track.id),sequenceRate());
      if(clip.textLayout)await checkTextLayout(tracks,state.output);
      if(!form.isConnected)return;
      commitTextTracks(tracks,{id:clip.id});
    }catch(error){showTextEditError(form,error);}
    finally{for(const input of enabled)input.disabled=false;}
  };
}

function sortedCaptions(){
  return (captionLane()?.clips||[]).slice().sort((a,b)=>a.position-b.position);
}

function adjacentCaption(direction){
  const clips=sortedCaptions();
  const current=sel(),selected=current?.track.role==='captions'&&frameIndex(current.clip.position)===frameIndex(playhead);
  if(selected)return clips[clips.findIndex(clip=>clip.id===current.clip.id)+direction];
  const frame=frameIndex(playhead),fps=sequenceRate();
  if(direction>0)return clips.find(clip=>captionFrameRange(clip,fps)[0]>frame);
  return clips.findLast(clip=>captionFrameRange(clip,fps)[0]<frame);
}

function captionNavigationReason(direction){
  return adjacentCaption(direction)?'':direction>0?'No later caption.':'No earlier caption.';
}

function jumpToCaption(clip){
  stopPlayback();
  seek(clip.position);
  showTextClip(clip.id);
  const scroll=$('timelineScroller');
  if(clip.position*zoom<scroll.scrollLeft||clip.position*zoom>scroll.scrollLeft+scroll.clientWidth-180)
    scroll.scrollLeft=Math.max(0,clip.position*zoom-30);
  const cue=$('timelineContent').querySelector('[data-clip="'+CSS.escape(clip.id)+'"]');
  if(cue){
    const viewport=scroll.getBoundingClientRect(),box=cue.getBoundingClientRect();
    if(box.top<viewport.top||box.bottom>viewport.bottom)scroll.scrollTop+=box.top-viewport.top-34;
  }
}

function navigateCaption(direction){
  const clip=adjacentCaption(direction);
  if(!clip)return toast(captionNavigationReason(direction),true);
  jumpToCaption(clip);
}

function openCaptionList(){
  const dialog=document.createElement('dialog');
  dialog.className='motion-dialog caption-list-dialog';
  dialog.setAttribute('aria-labelledby','captionListHeading');
  dialog.setAttribute('aria-describedby','captionListInfo');
  dialog.innerHTML=`<h2 id="captionListHeading">Caption list</h2><p class="dialog-note" id="captionListInfo"></p>
    <ol class="caption-list"></ol><div class="property-actions caption-list-actions">
    <button class="button secondary" type="button" data-caption-style>Lane style…</button>
    <button class="button secondary" type="button" data-caption-import>Import subtitles…</button>
    <button class="button primary" type="button" data-close-list>Close</button></div>`;
  const cues=sortedCaptions();
  const selected=sel()?.clip.id;
  const info=dialog.querySelector('#captionListInfo');
  info.textContent=cues.length?cues.length+' '+(cues.length===1?'cue':'cues')+' · End times are exclusive.':
    'Add a caption at the playhead or import an SRT or WebVTT file.';
  const list=dialog.querySelector('.caption-list');
  const fragment=document.createDocumentFragment();
  for(const cue of cues){
    const li=document.createElement('li'),button=document.createElement('button');
    button.type='button';
    if(cue.id===selected)button.setAttribute('aria-current','true');
    const timing=document.createElement('span'),cueText=document.createElement('span');
    timing.className='caption-time';
    timing.textContent=timecode(cue.position)+' → '+timecode(endOf(cue));
    cueText.className='caption-list-text';cueText.textContent=cue.text;
    button.append(timing,cueText);li.append(button);fragment.append(li);
    button.onclick=()=>{dialog.close();jumpToCaption(cue);};
  }
  list.append(fragment);
  dialog.querySelector('[data-close-list]').onclick=()=>dialog.close();
  dialog.querySelector('[data-caption-style]').disabled=!!captionStyleReason();
  dialog.querySelector('[data-caption-import]').disabled=!state.desktop||!!subtitleFileReason();
  dialog.querySelector('[data-caption-style]').onclick=()=>{dialog.close();openCaptionStyle();};
  dialog.querySelector('[data-caption-import]').onclick=()=>{dialog.close();void importCaptions();};
  dialog.onclose=()=>dialog.remove();
  document.body.append(dialog);dialog.showModal();
  list.querySelector('[aria-current="true"]')?.focus();
}

function captionStyleReason(){
  return !captionLane()?'Add or import a caption first.':captionLane().locked?'Unlock the caption lane first.':'';
}

function openCaptionStyle(){
  const lane=captionLane();
  const reason=captionStyleReason();
  if(reason)return toast(reason,true);
  const dialog=document.createElement('dialog');
  dialog.className='motion-dialog';
  dialog.setAttribute('aria-labelledby','captionStyleHeading');
  dialog.setAttribute('aria-describedby','captionStyleNote');
  dialog.innerHTML=`<form><h2 id="captionStyleHeading">Caption lane style</h2>
    ${textStyleControls({...captionStyleDefaults,...lane.captionStyle},{caption:true})}
    <p id="captionStyleNote" class="dialog-note">Save these defaults for new cues or also update the existing cues on this lane.</p>
    <p id="graphicTextStatus" class="text-edit-error" data-text-error role="status"></p>
    <div class="property-actions"><button type="button" class="button secondary" data-cancel-style>Cancel</button>
    <button type="submit" class="button secondary" value="defaults">Save defaults</button>
    <button type="submit" class="button primary" value="all" ${lane.clips.length?'':'disabled'}>Apply to all cues</button></div></form>`;
  const form=dialog.querySelector('form');
  let checking=false;
  form.onsubmit=async event=>{
    event.preventDefault();
    if(checking)return;
    const current=captionLane();
    if(current!==lane||current.locked){
      showTextEditError(form,Error('The caption lane changed. Reopen its style settings.'));
      return;
    }
    const applyAll=event.submitter?.value==='all';
    if(applyAll&&lane.clips.some(clip=>clip.locked)){
      showTextEditError(form,Error('Unlock all caption cues before applying the style to the lane.'));
      return;
    }
    const style=formTextStyle(form,true);
    const next={...lane,captionStyle:style,clips:applyAll?lane.clips.map(clip=>({...clip,...style})):lane.clips};
    const tracks=state.tracks.map(track=>track===lane?next:track);
    checking=true;
    form.setAttribute('aria-busy','true');
    form.querySelector('[data-text-error]').textContent='';
    try{
      await checkTextLayout(tracks,state.output);
      if(!dialog.open)return;
      commitTextTracks(tracks);
      dialog.close();
    }catch(error){showTextEditError(form,error);}
    finally{checking=false;form.removeAttribute('aria-busy');}
  };
  dialog.querySelector('[data-cancel-style]').onclick=()=>dialog.close();
  dialog.onclose=()=>{
    dialog.remove();
    if(document.activeElement===document.body)
      document.querySelector(`[data-track-settings="${lane.id}"]`)?.focus({preventScroll:true});
  };
  document.body.append(dialog);dialog.showModal();
}

function subtitleFileReason(exporting=false){
  if(subtitleFileBusy)return 'A subtitle file dialog is already open.';
  if(!state.desktop)return 'Open the Windows desktop editor.';
  if(exporting)return captionLane()?.clips.length?'':'Add or import a caption first.';
  return captionLane()?.locked?'Unlock the caption lane first.':'';
}

async function importCaptions(){
  const reason=subtitleFileReason();
  if(reason)return toast(reason,true);
  subtitleFileBusy=true;
  const project=state,rate=project.output.fps;
  try{
    await flushSave();
    if(state!==project||state.output.fps!==rate)return;
    const response=await request('captions/import','POST',{});
    if(response.cancelled||state!==project)return;
    if(state.output.fps!==rate)throw Error('The sequence frame rate changed. Import the file again.');
    const {tracks,first}=captionInsertion(response.cues);
    await checkTextLayout(tracks,state.output);
    commitTextTracks(tracks);
    jumpToCaption(first);
    toast('Imported '+response.cues.length+' '+response.format.toUpperCase()+' '+(response.cues.length===1?'cue.':'cues.'));
  }catch(error){toast('Subtitle import. '+error.message,true);}
  finally{subtitleFileBusy=false;}
}

async function exportCaptions(format){
  const reason=subtitleFileReason(true);
  if(reason)return toast(reason,true);
  subtitleFileBusy=true;
  const project=state;
  try{
    await flushSave();
    if(state!==project)return;
    const result=await request('captions/export','POST',{format});
    if(!result.cancelled)toast(format==='vtt'?'WebVTT sidecar saved.':'SRT sidecar saved.');
  }catch(error){toast('Subtitle export. '+error.message,true);}
  finally{subtitleFileBusy=false;}
}

function setCaptionBurnIn(enabled){
  if(enabled===captionBurnIn())return;
  snapshot();
  state.output.captionBurnIn=enabled;
  redraw();save();
}

function reframeCaptionTracks(tracks,fps){
  return tracks.map(track=>{
    if(track.role!=='captions')return track;
    const remapped={...track,clips:track.clips.map(clip=>{
      const [first,last]=captionFrameRange(clip,fps);
      return {...clip,position:first/fps,end:(last-first)/fps};
    })};
    requireCaptionLane(remapped,fps);
    return remapped;
  });
}

if(typeof module!=='undefined')module.exports={textContentError,visibleModernText};
