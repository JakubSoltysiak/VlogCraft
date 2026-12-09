/* Desktop commands and media job feedback. The server owns paths and cache state. */
let linking = false;
let readyProxies = new Set(),readyAudio=new Set();
let readyWaveforms = new Set();

function waveformImage(id,version) {
  return readyWaveforms.has(version) ? 'url("/wave/'+encodeURIComponent(id)+'?v='+encodeURIComponent(version)+'")' : 'none';
}

function updateReadyWaveforms(versions) {
  const next=new Set(versions);
  if(next.size===readyWaveforms.size && [...next].every(version=>readyWaveforms.has(version)))return;
  const previous=readyWaveforms;
  readyWaveforms=next;
  // Update only painted strips; keep pointer capture, focus and timeline nodes intact.
  for(const strip of $('timelineContent').querySelectorAll('[data-wave-version]')){
    const {waveId,waveVersion}=strip.dataset;
    if(next.has(waveVersion)!==previous.has(waveVersion))
      strip.style.backgroundImage=waveformImage(waveId,waveVersion);
  }
}

function audioUrl(id){return readyAudio.has(id)?'/audio/'+id+'?v='+(assetById(id)?.cacheId||id):seekUrl(id);}
let useProxies = localStorage.getItem('useProxies') !== 'false';

async function importNative(paths) {
  if (linking) return toast('An import is already running', true);
  linking = true;
  transferStop = false;
  let imported = 0;
  const errors = [];
  try {
    await flushSave();
    for (const path of paths) {
      if (transferStop) break;
      const name = path.split(/[\\/]/).pop();
      transferUI('Importing media…', name, 100 * imported / paths.length);
      $('transferStats').textContent = (imported + 1) + ' / ' + paths.length;
      const result = await request('import', 'POST', {paths:[path], autoProxy:useProxies});
      errors.push(...result.errors);
      for (const asset of result.assets) {
        if (!state.assets.some(a => a.id === asset.id)) state.assets.push(asset);
        if (!transferStop) addAsset(asset);
      }
      imported++;
    }
    await flushSave();
    toast(errors[0] || (transferStop ? 'Import stopped' : `Imported ${imported} linked ${imported===1?'file':'files'}`), !!errors.length);
  } catch (error) {
    toast(error.message, true);
  } finally {
    linking = false;
    $('transferOverlay').hidden = true;
    redraw();
    setTimeout(renderAssets, 900);
  }
}

function releaseInteractivePlayers(){
  if(!activePlayers.size&&!audioPlayers.size&&!waitingPlayers.size&&!videoPool.length)return;
  clearPlaybackCache();
  for (const player of activePlayers.values()) {
    releaseInteractiveMedia(player.media);
    player.wrap.remove();
  }
  for (const player of audioPlayers.values()) { releaseInteractiveMedia(player);player.remove(); }
  activePlayers.clear();
  audioPlayers.clear();
}

function refreshPlayers() {
  invalidateRendered();
  releaseInteractivePlayers();
  syncPreview(true);
}

async function watchMediaJobs() {
  try {
    const jobs = await request('jobs');
    const proxy = jobs.proxy;
    updateReadyWaveforms(jobs.readyWaveforms||[]);
    const audio=new Set(jobs.readyAudio||[]),audioChanged=[...audio].some(id=>!readyAudio.has(id));
    readyAudio=audio;
    if(audioChanged)for(const [id,media] of audioPlayers){const c=programTracks.flatMap(t=>t.clips).find(c=>c.id===id);
      if(c&&readyAudio.has(c.assetId)){media.src=audioUrl(c.assetId);syncPreview(true);}}
    if(jobs.motion.status==='rendering' && $('motionInfo'))$('motionInfo').textContent='Analyzing source frames · '+jobs.motion.percent+'%';
    const ready = new Set(jobs.readyProxies);
    const changed = [...ready].some(id => !readyProxies.has(id)) || ready.size !== readyProxies.size;
    readyProxies = ready;
    if (changed && useProxies) refreshPlayers();
    $('diskHint').textContent = proxy.status === 'rendering' ? 'Proxy ' + proxy.percent + '% · ' + proxy.queued + ' queued'
      : proxy.status === 'error' ? 'Proxy failed' : ready.size ? ready.size + (ready.size===1?' proxy':' proxies') : '';
    $('diskHint').title = proxy.error || proxy.message || '';
    $('stopProxy').hidden = proxy.status !== 'rendering';
  } catch (error) {
    $('diskHint').textContent = 'Job status unavailable';
  } finally {
    setTimeout(watchMediaJobs, 1500);
  }
}

function setupStudio() {
  $('previewSource').value = useProxies ? 'auto' : 'original';
  $('previewSource').onchange = e => {
    useProxies = e.target.value === 'auto';
    localStorage.setItem('useProxies', String(useProxies));
    refreshPlayers();
  };
  $('stopProxy').onclick = () => request('job/cancel','POST',{job:'proxy'}).catch(e => toast(e.message,true));
  if (state.desktop) {
    setupProjectSwitcher();
    $('linkBtn').onclick = $('firstImport').onclick = async () => {
      try { const result = await request('desktop','POST',{action:'media'}); if(result.paths.length) await importNative(result.paths); }
      catch(error) { toast(error.message,true); }
    };
    document.querySelector('.drop-card p').textContent = 'Studio links to the original files.';
  }
  $('assetList').addEventListener('click', async e => {
    const id = e.target.closest('[data-relink]')?.dataset.relink;
    if (!id) return;
    try {
      await flushSave();
      const result = await request('relink','POST',{assetId:id});
      if (result.cancelled) return;
      Object.assign(assetById(id),result.asset,{missing:false});
      refreshPlayers();
      redraw();
    } catch (error) { toast(error.message,true); }
  });
  if (state.recovered) toast('Recovered the previous saved revision. The primary project file was unreadable.',true);
  new ResizeObserver(sizeMonitor).observe(document.querySelector('.viewer-body'));
  watchMediaJobs();
}

function sizeMonitor(){
  if(!state)return;
  const body=document.querySelector('.viewer-body'), style=getComputedStyle(body);
  const width=body.clientWidth-parseFloat(style.paddingLeft)-parseFloat(style.paddingRight);
  const height=body.clientHeight-parseFloat(style.paddingTop)-parseFloat(style.paddingBottom);
  const ratio=state.output.width/state.output.height;
  const stage=$('previewStage');
  stage.style.width=Math.max(1,Math.min(width,height*ratio))+'px';
  stage.style.aspectRatio=String(ratio);
}
async function openExport(){
  openModal('exportModal');
  $('captionExportRow').hidden=!captionLane()?.clips.length;
  $('captionBurnIn').checked=captionBurnIn();
  $('captionBurnIn').onchange=event=>setCaptionBurnIn(event.target.checked);
  for(const [id,format] of [['exportCaptionSrt','srt'],['exportCaptionVtt','vtt']]){
    $(id).disabled=!state.desktop;
    $(id).onclick=()=>void exportCaptions(format);
  }
  $('exportWorkflow').value='render';
  $('nativeProjectExport').hidden=true;
  $('useNativeProjectExport').checked=false;
  $('checkpointExport').checked=false;
  $('checkpointPool').value='2';
  $('checkpointRasterOverlap').checked=false;
  $('checkpointExport').onchange=updateExportWorkflow;
  $('checkpointRange').checked=false;
  $('checkpointRange').onchange=updateExportWorkflow;
  $('checkpointFirst').value='0';
  $('checkpointLast').value='';
  $('resumeRender').hidden=true;
  $('resumeRender').onclick=resumeCheckpointExport;
  $('nativeProjectPolicy').value='master';
  $('nativeProjectPolicy').onchange=updateExportWorkflow;
  $('comparisonMaster').value='';
  $('exportWorkflow').dataset.nativeProjectAvailable='';
  $('useNativeProjectExport').onchange=updateExportWorkflow;
  $('browseComparisonMaster').onclick=async ()=>{
    try{
      const result=await request('export/comparison-master','POST',{});
      if(!result.cancelled)$('comparisonMaster').value=result.path;
    }catch(error){toast(error.message,true);}
  };
  delete $('exportWorkflow').dataset.previousColor;
  delete $('exportWorkflow').dataset.previousEncoder;
  initColorControls();
  $('exportWorkflow').onchange=updateExportWorkflow;
  updateExportWorkflow();
  const out=state.output;
  const preset=[1280,1920,2560,3840,7680].includes(out.width)&&out.height===out.width*9/16;
  $('exportResolution').value=preset?String(out.width):'custom';
  $('customDimensions').hidden=preset;
  $('exportResolution').onchange=e=>{$('customDimensions').hidden=e.target.value!=='custom';};
  $('outputWidth').value=out.width;$('outputHeight').value=out.height;
  $('exportFps').innerHTML=rateOptions(out.fps);
  const quality=$('exportCrf');
  const crf=out.crf??20;
  quality.querySelector('[data-project-value]')?.remove();
  if(!Array.from(quality.options).some(option=>Number(option.value)===crf)){
    const saved=new Option('Project quality · CRF '+crf,crf);
    saved.dataset.projectValue='true';
    quality.add(saved);
  }
  quality.value=crf;
  $('exportPreset').value=out.preset||'medium';
  $('outputBitrate').value=out.bitrate||0;
  $('exportEstimate').textContent=out.width+' × '+out.height+' · '+out.fps+' fps · '+duration().toFixed(2)+' seconds';
  const choice=$('encoderChoice');
  choice.onchange=updateEncoderControls;
  $('outputBitrate').oninput=updateEncoderControls;
  choice.disabled=true;choice.replaceChildren(new Option('Checking local encoders…',''));
  $('startRender').disabled=true;
  try{
    const [available,nativeProject,jobs]=await Promise.all([request('encoders'),request('export/native-project'),request('jobs')]);
    $('exportWorkflow').dataset.nativeProjectAvailable=nativeProject.available&&available.libx265?'yes':'';
    $('nativeProjectMixedNote').dataset.admission=nativeProject.available
      ? `Radeon 890M · UHD60 Slow CRF 20 · 60 Mb/s project setting. Up to ${nativeProject.mixedMaxFrames} pictures and ${nativeProject.mixedMaxSpans} render spans.` : '';
    choice.replaceChildren(...Object.entries(available).map(([id,label])=>new Option(label,id)));
    for(const option of $('exportWorkflow').options){
      if(['hdr10plus-master','samsung-hdr10plus','youtube-hdr'].includes(option.value)){
        const fixed=option.value!=='hdr10plus-master';
        option.disabled=!available.libx265||(hasMastering()&&fixed&&sequenceRate()!==60);
      }
      if(option.value==='hdr10plus-copy')option.disabled=hasMastering();
    }
    choice.value=available[out.encoder]?out.encoder:'libx264';
    if(!choice.value)choice.selectedIndex=0;
    if(state.output.color?.output==='hdr10')choice.value='libx265';
    const job=jobs.export,rendering=job.status==='rendering';
    $('startRender').disabled=!choice.value||rendering;
    $('cancelRender').hidden=!rendering;
    if(rendering){
      paintExportJob(job);
      if(renderPoll===null)beginJobPoll('export');
    }else if(job.status==='interrupted'||(job.resumable&&['cancelled','error'].includes(job.status)))paintExportJob(job);
  }catch(error){toast('Encoder check failed: '+error.message,true);}
  finally{updateExportWorkflow();}
}

function updateExportWorkflow(){
  const workflow=$('exportWorkflow'),mode=workflow.value;
  const preserving=mode==='hdr10plus-copy',samsung=mode==='samsung-hdr10plus',youtube=mode==='youtube-hdr';
  const master=mode==='hdr10plus-master'||samsung;
  const profile=samsung||youtube,managed=master||youtube;
  $('exportRenderSettings').hidden=preserving;
  $('exportCopyRequirements').hidden=!preserving;
  $('exportMasterRequirements').hidden=!master;
  const checkpoint=mode==='hdr10plus-master'&&$('checkpointExport').checked;
  $('checkpointExportRow').hidden=mode!=='hdr10plus-master';
  $('checkpointExportNote').hidden=!checkpoint;
  $('checkpointPoolRow').hidden=!checkpoint;
  $('checkpointRasterOverlapRow').hidden=!checkpoint||!workflow.dataset.nativeProjectAvailable;
  $('checkpointRangeOption').hidden=!checkpoint;
  $('checkpointRangeFields').hidden=!checkpoint||!$('checkpointRange').checked;
  const mastered=hasMastering();
  $('exportFps').disabled=mastered;
  $('masteredExportNote').hidden=!mastered;
  $('nativeProjectExport').hidden=mastered||mode!=='hdr10plus-master'||checkpoint||!workflow.dataset.nativeProjectAvailable;
  const native=$('useNativeProjectExport').checked;
  const first=$('nativeProjectPolicy').value==='first';
  const mixed=$('nativeProjectPolicy').value==='mixed';
  const mixedFirst=$('nativeProjectPolicy').value==='mixed-first';
  $('nativeProjectPolicyRow').hidden=!native;
  $('nativeProjectComparison').hidden=!native||first||mixedFirst;
  $('nativeProjectFirstNote').hidden=!native||!first;
  const mixedNote=$('nativeProjectMixedNote');
  mixedNote.hidden=!native||!(mixed||mixedFirst);
  mixedNote.textContent=[mixedNote.dataset.admission,mixedFirst
    ? 'Studio checks every decoded picture against the original Main10 raster and verifies HDR10+ and audio.'
    : 'Studio checks every decoded picture, HDR10+ payload and audio sample against the selected master.'].filter(Boolean).join(' ');
  $('exportProfileNote').hidden=!profile;
  $('exportProfileNote').textContent=samsung
    ? '3840 × 2160 at 60 fps · HEVC Main10 HDR10+ · CRF 17 · Samsung device playback is pending.'
    : youtube ? '3840 × 2160 at 60 fps · HEVC Main10 HDR10 · CRF 20 · AAC stereo. YouTube processes its own HDR versions.' : '';
  $('exportResolution').closest('label').hidden=profile;
  $('exportFps').closest('label').hidden=profile;
  $('customDimensions').hidden=profile||$('exportResolution').value!=='custom';
  $('applyColorSetup').hidden=managed;
  $('colorOutput').disabled=managed;
  $('encoderChoice').disabled=managed;
  if(managed){
    if(workflow.dataset.previousColor===undefined){
      workflow.dataset.previousColor=$('colorOutput').value;
      workflow.dataset.previousEncoder=$('encoderChoice').value;
    }
    $('colorOutput').value='hdr10';
  }else if(workflow.dataset.previousColor!==undefined){
    $('colorOutput').value=workflow.dataset.previousColor;
    if(workflow.dataset.previousEncoder)$('encoderChoice').value=workflow.dataset.previousEncoder;
    delete workflow.dataset.previousColor;
    delete workflow.dataset.previousEncoder;
  }
  $('colorOutput').onchange();
}

function managedGradeDeliveryReason(){
  if(!managedGradeMonitor)return '';
  if(!state.output.color || $('colorOutput').value==='legacy')return managedGradeSetup;
  switch($('exportWorkflow').value){
    case 'render':
      return $('colorOutput').value==='sdr' && $('encoderChoice').value && !['libx264','libx265'].includes($('encoderChoice').value)
        ? 'Select the H.264 or HEVC software encoder for managed SDR delivery with a managed grade.' : '';
    case 'hdr10plus-master':
      return $('checkpointExport').checked || (!$('nativeProjectExport').hidden && $('useNativeProjectExport').checked)
        ? 'Select ordinary Edited Master without checkpoints or experimental GPU rendering, or bypass the managed grade.' : '';
    default:
      return 'Select standard managed SDR, HDR10 or ordinary HDR10+ Edited Master, or bypass the managed grade.';
  }
}

function updateManagedGradeExportNote(){
  const note=$('managedGradeExportNote');
  note.hidden=!managedGradeMonitor;
  note.textContent=managedGradeDeliveryReason() || (managedGradeMonitor
    ? 'Managed grading supports software SDR, HDR10 and ordinary HDR10+ Edited Master. Checkpoints and experimental GPU rendering require bypassing the grade.' : '');
}

function openProjectStorage(){
  const dialog=document.createElement('dialog');
  dialog.className='motion-dialog';
  dialog.setAttribute('aria-labelledby','storageHeading');
  dialog.innerHTML='<h2 id="storageHeading">Project storage</h2><dl id="storageCategories"></dl>'+
    '<p id="storageStatus" class="dialog-note" role="status">Reading project storage…</p>'+
    '<div class="property-actions"><button type="button" id="clearRemovedThumbs" class="button secondary">Clear thumbnails of removed media</button>'+
    '<button type="button" id="clearAbandonedExports" class="button secondary">Clear abandoned export scratch</button>'+
    '<button type="button" id="closeStorage" class="button primary" autofocus>Close</button></div>';
  document.body.appendChild(dialog);
  const status=dialog.querySelector('#storageStatus');
  const usage=dialog.querySelector('dl');
  async function refresh(){
    try{
      const data=await request('storage');
      if(!dialog.open)return;
      usage.replaceChildren();
      for(const [label,bytes] of Object.entries(data.bytes)){
        const name=document.createElement('dt'),value=document.createElement('dd');
        name.textContent=label;
        value.textContent=fileSize(bytes);
        usage.append(name,value);
      }
      status.textContent='Original sources, backups and recovery data stay available.';
    }catch(error){status.textContent='Storage usage: '+error.message;}
  }
  $('clearRemovedThumbs').onclick=async()=>{
    if(!await askEditor({title:'Clear cached thumbnails?',message:'This clears thumbnails for removed library items.',action:'Clear thumbnails',danger:true})||!dialog.open)return;
    try{
      const result=await request('storage/clear-removed-thumbnails','POST',{confirmed:true});
      toast('Cleared '+result.count+' cached thumbnail(s)');
      await refresh();
    }catch(error){toast(error.message,true);}
  };
  $('clearAbandonedExports').onclick=async()=>{
    if(!await askEditor({title:'Clear abandoned export scratch?',message:'Clear the intermediate files of abandoned export jobs. Linked sources and active render jobs stay available.',action:'Clear export scratch',danger:true})||!dialog.open)return;
    try{
      const result=await request('storage/clear-export-scratch','POST',{confirmed:true});
      toast('Cleared '+result.count+' abandoned export job(s)');
      await refresh();
    }catch(error){toast(error.message,true);}
  };
  $('closeStorage').onclick=()=>dialog.close();
  dialog.onclose=()=>dialog.remove();
  dialog.showModal();
  void refresh();
}

function updateEncoderControls(){
  const hdr=$('colorOutput').value==='hdr10';
  const cpu=hdr || ['libx264','libx265','libsvtav1'].includes($('encoderChoice').value);
  $('cpuExportPreset').hidden=!cpu;
  const fixed=['samsung-hdr10plus','youtube-hdr'].includes($('exportWorkflow').value);
  $('outputBitrate').closest('label').hidden=hdr || fixed;
  $('cpuExportQuality').hidden=fixed || !cpu || (!hdr && $('outputBitrate').valueAsNumber>0);
  $('exportBitrateNote').hidden=fixed;
  $('exportBitrateNote').textContent=hdr
    ? 'HDR10 uses HEVC Main10 constant-quality encoding. CRF sets quality and the picture content determines file size.'
    : cpu ? 'Set 0 to use CRF quality mode. A nonzero value sets the target bitrate instead.'
          : 'Hardware encoding uses a target bitrate. Set 0 to use 35 Mb/s.';
  updateManagedGradeExportNote();
}
