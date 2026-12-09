function setProgramStatus(phase,text=''){
  const status=$('programPreviewStatus');
  if(status.dataset.state!==phase)status.dataset.state=phase;
  if(status.textContent!==text)status.textContent=text;
  if(status.hidden===!!text)status.hidden=!text;
}

let referenceRevision=0,referenceTimer=null,referenceBusy=false,referenceQueued=false;
function referenceChanged(){
  const rev=++referenceRevision;
  clearTimeout(referenceTimer);
  $('referenceImage').hidden=true;
  $('referenceColorLabel').hidden=true;
  const showReference=$('referenceButton').classList.contains('active'),scope=$('scopeChoice').value;
  $('scopeCanvas').hidden=true;
  if((!showReference&&!scope)||isPlaying||!state||activeGradeDialog?.open||textMonitorNeedsHdrChoice()||
    (managedGradeMonitor&&!state.output.color))return;
  const frame=frameIndex(playhead);
  if(frame>=frameIndex(duration()))return;
  referenceTimer=setTimeout(async()=>{
    if(referenceBusy){referenceQueued=true;return;}
    referenceBusy=true;
    try{
      if(modified>persisted)await flushSave();
      const result=await request('program/frame','POST',{frame});
      if(rev===referenceRevision){
        const image=new Image();image.src=result.image;await image.decode();
        if(rev!==referenceRevision)return;
        if(showReference){
          $('referenceImage').src=image.src;$('referenceImage').hidden=false;
          $('referenceColorLabel').hidden=!state.output.color;
        }
        if(scope){
          const canvas=$('scopeCanvas'),choice=$('scopeChoice');
          canvas.setAttribute('aria-label',choice.selectedOptions[0].label+' for the paused program frame');
          canvas.hidden=false;drawScopes(image);
        }
      }
    }catch(err){if(rev===referenceRevision)toast('Reference monitor: '+err.message,true);}
    finally{referenceBusy=false;if(referenceQueued){referenceQueued=false;referenceChanged();}}
  },90);
}
function setupReference(){
  $('scopeChoice').onchange=referenceChanged;
  const reference=$('referenceButton');
  reference.setAttribute('aria-pressed',String(reference.classList.contains('active')));
  reference.onclick=()=>{
    reference.setAttribute('aria-pressed',String(reference.classList.toggle('active')));
    referenceChanged();
  };
}
