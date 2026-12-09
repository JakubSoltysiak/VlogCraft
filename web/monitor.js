function setProgramStatus(phase,text=''){
  const status=$('programPreviewStatus');
  if(status.dataset.state!==phase)status.dataset.state=phase;
  if(status.textContent!==text)status.textContent=text;
  if(status.hidden===!!text)status.hidden=!text;
}

let referenceTimer=null,referenceBusy=false,referenceDemand=null;
function releaseReference(){
  clearTimeout(referenceTimer);
  referenceDemand=null;
  const image=$('referenceImage');
  image.hidden=true;
  image.removeAttribute('src');
  $('referenceColorLabel').hidden=true;
  $('scopeCanvas').hidden=true;
}
function referenceChanged(){
  releaseReference();
  const showReference=$('referenceButton').classList.contains('active'),scope=$('scopeChoice').value;
  if((!showReference&&!scope)||isPlaying||!state||activeGradeDialog?.open||textMonitorNeedsHdrChoice()||
    (managedGradeMonitor&&!state.output.color))return;
  const frame=frameIndex(playhead);
  if(frame>=frameIndex(duration()))return;
  const demand={project:state,frame,showReference,scope,ready:false};
  referenceDemand=demand;
  referenceTimer=setTimeout(()=>{demand.ready=true;void renderReference();},90);
}

async function renderReference(){
  const demand=referenceDemand;
  if(referenceBusy||!demand?.ready)return;
  const {project,frame,showReference,scope}=demand;
  const ownsMonitor=()=>referenceDemand===demand&&state===project&&!isPlaying;
  referenceBusy=true;
  try{
    if(modified>persisted)await flushSave();
    if(!ownsMonitor())return;
    const result=await request('program/frame','POST',{frame});
    if(!ownsMonitor())return;
    const image=new Image();image.src=result.image;await image.decode();
    if(!ownsMonitor())return;
    if(showReference){
      $('referenceImage').src=image.src;$('referenceImage').hidden=false;
      $('referenceColorLabel').hidden=!state.output.color;
    }
    if(scope){
      const canvas=$('scopeCanvas'),choice=$('scopeChoice');
      canvas.setAttribute('aria-label',choice.selectedOptions[0].label+' for the paused program frame');
      canvas.hidden=false;drawScopes(image);
    }
  }catch(err){if(ownsMonitor())toast('Reference monitor: '+err.message,true);}
  finally{
    referenceBusy=false;
    if(referenceDemand===demand)referenceDemand=null;
    else void renderReference();
  }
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
