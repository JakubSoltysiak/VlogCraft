/* Clip metadata stays in this project window's editing session. */
let timelineClipboard=null;
let timelineClipboardEmpty='Copy or cut timeline clips first';

function invalidateTimelineClipboard(){
  if(!timelineClipboard)return;
  timelineClipboard=null;
  timelineClipboardEmpty='Clipboard cleared after switching projects. Copy or cut clips in this project.';
}

function captureClipboardSelection(ids,cut){
  return captureTimelineClips(state.tracks,state.assets,sequenceRate(),ids,{
    cut,removed:new Set(state.output.removedMedia),
  });
}

function timelinePasteArgs(trackId){
  if(!timelineClipboard)throw Error(timelineClipboardEmpty);
  const selectedTrack=sel()?.track;
  const first=timelineClipboard.items[0];
  const compatible=selectedTrack?.type===first.trackType&&acceptsCaptionClip(selectedTrack,first.clip);
  return {
    clipboard:timelineClipboard,
    trackId:trackId||(compatible?selectedTrack.id:undefined),
    at:frameIndex(playhead),
    ripple:!autoAppendMedia,
    removed:new Set(state.output.removedMedia),
  };
}

function clipboardReason(operation,{trackId}={}){
  if(!state)return 'Open a project first';
  try{
    if(operation==='paste'){
      const {clipboard,trackId:destination}=timelinePasteArgs(trackId);
      clipboardDestinations(state.tracks,clipboard,destination);
    }else captureClipboardSelection(editingIds(),operation==='cut');
    return '';
  }catch(error){return error.message;}
}

function captureOrCutTimelineClips(cut){
  try{
    const ids=editingIds();
    const payload=captureClipboardSelection(ids,cut);
    if(cut&&!commitEdit('delete',{},payload.items.map(({clip})=>clip.id)))return false;
    timelineClipboard=payload;
    const count=payload.items.length,linked=count-ids.length;
    const expanded=linked?` (including ${linked} linked ${linked===1?'clip':'clips'})`:'';
    toast(`${cut?'Cut':'Copied'} ${count} timeline ${count===1?'clip':'clips'}${expanded}.`);
    return true;
  }catch(error){toast(error.message,true);return false;}
}

function copyTimelineClips(){return captureOrCutTimelineClips(false);}
function cutTimelineClips(){return captureOrCutTimelineClips(true);}

function pasteTimelineClips({trackId}={}){
  try{
    const args=timelinePasteArgs(trackId);
    if(!commitEdit('paste',args,[]))return false;
    const count=args.clipboard.items.length;
    toast(`${args.ripple?'Inserted':'Pasted'} ${count} timeline ${count===1?'clip':'clips'} at the playhead.`);
    return true;
  }catch(error){toast(error.message,true);return false;}
}

function setupTimelineClipboard(){
  const viewport=$('timelineScroller');
  const menu=document.createElement('div');
  menu.id='timelineClipboardMenu';menu.hidden=true;menu.dataset.editorPopover='';
  menu.setAttribute('role','menu');menu.setAttribute('aria-label','Timeline clip commands');
  document.body.append(menu);

  function close(restore=true){
    if(menu.hidden)return;
    menu.hidden=true;
    if(restore)viewport.focus({preventScroll:true});
  }
  viewport.addEventListener('contextmenu',event=>{
    if(!state||event.target.closest('button,input,textarea,select,[contenteditable]'))return;
    const lane=event.target.closest('[data-lane]');
    if(!lane&&event.target!==viewport)return;
    event.preventDefault();
    const clipId=event.target.closest('[data-clip]')?.dataset.clip;
    if(clipId&&!chosenClip(clipId))select(clipId);
    const target={trackId:lane?.dataset.lane};
    const commands=[
      ['copy','Copy clips',copyTimelineClips],
      ['cut','Cut clips',cutTimelineClips],
      ['paste','Paste clips at playhead',()=>pasteTimelineClips(target)],
    ];
    menu.replaceChildren(...commands.map(([operation,label,run])=>{
      const button=document.createElement('button');
      button.type='button';button.textContent=label;button.tabIndex=-1;
      button.setAttribute('role','menuitem');button.setAttribute('aria-label',label);
      const reason=clipboardReason(operation,target);
      button.setAttribute('aria-disabled',String(!!reason));
      if(reason){
        const hint=document.createElement('small');hint.textContent=reason;button.append(hint);
        button.setAttribute('aria-description',reason);button.title=reason;
      }else{
        const binding=editorKeyBindings?.keys(operation+'Clips').join(' / ');
        if(binding){const hint=document.createElement('small');hint.textContent=binding;button.append(hint);}
      }
      button.onclick=()=>{if(!reason){close();run();}};
      return button;
    }));
    menu.hidden=false;
    const rect=viewport.getBoundingClientRect();
    const x=event.clientX||rect.left+6,y=event.clientY||rect.top+6;
    menu.style.maxHeight=Math.max(40,innerHeight-8)+'px';
    menu.style.left=Math.max(4,Math.min(x,innerWidth-menu.offsetWidth-4))+'px';
    menu.style.top=Math.max(4,Math.min(y,innerHeight-menu.offsetHeight-4))+'px';
    menu.firstElementChild.focus({preventScroll:true});
  });
  menu.onkeydown=event=>{
    if(event.key==='Escape'){event.preventDefault();event.stopPropagation();close();return;}
    if(event.key==='Tab'){close();return;}
    const items=[...menu.children],index=items.indexOf(event.target);
    const delta={ArrowDown:1,ArrowUp:-1}[event.key];
    if(delta||event.key==='Home'||event.key==='End'){
      event.preventDefault();
      items[delta?(index+delta+items.length)%items.length:event.key==='Home'?0:items.length-1].focus();
    }
  };
  document.addEventListener('pointerdown',event=>{if(!menu.contains(event.target))close(false);});
  document.addEventListener('focusin',event=>{if(!menu.contains(event.target))close(false);});
  window.addEventListener('resize',()=>close());
}
