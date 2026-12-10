/* Local camera capabilities, capture evidence and project media organization. */
const libraryModes = {
  hdr10plus:'HDR10+ detected', pq:'PQ', hlg:'HLG', 'log-tag':'Samsung Log tag',
  'samsung-log':'Samsung Log override', sdr:'SDR', unknown:'Unknown', conflicting:'Conflicting tags'
};
const libraryLabels = {
  search:'Search', kind:'Media type', camera:'Camera', lens:'Lens', codec:'Codec',
  resolution:'Resolution', rate:'Frame rate', orientation:'Orientation', mode:'HDR / Log',
  from:'Captured from', through:'Captured through'
};
const librarySortLabels = {
  import:'Import order', name:'Name', camera:'Camera', lens:'Lens', date:'Capture date',
  codec:'Codec', resolution:'Resolution', rate:'Frame rate', orientation:'Orientation', mode:'HDR / Log'
};
const libraryLexical = new Intl.Collator(undefined, {numeric:true, sensitivity:'base'});
const emptyMediaLibrary = {
  version:1, bins:[], membership:{}, smart:[], assignments:{},
  view:{collection:'all', filters:{}, sort:'import', descending:false}
};
let libraryProfiles = [], libraryEvidence = {}, libraryRecognitionGeneration = 0;
let mediaTaskId = null, mediaTaskPending = false, mediaPickerPending = false;
let metadataIds = [], metadataChoices = [];

function mediaLibraryState() {
  return state.output.mediaLibrary || emptyMediaLibrary;
}

function writeLibrary(edit, {history=false, picture=false}={}) {
  const updated=structuredClone(mediaLibraryState());
  edit(updated);
  if(JSON.stringify(updated)===JSON.stringify(mediaLibraryState()))return false;
  if(history)snapshot({libraryOnly:!picture});
  state.output.mediaLibrary=updated;
  renderAssets();
  save();
  return true;
}

function mediaOptions(control, options, value) {
  const key=JSON.stringify(options);
  if(control.dataset.options!==key){
    control.replaceChildren(...options.map(([id,text])=>new Option(text,id)));
    control.dataset.options=key;
  }
  if(value!==undefined)control.value=options.some(([id])=>id===value)?value:options[0]?.[0]||'';
}

function cameraName(profile) {
  return profile ? `${profile.manufacturer} ${profile.model}` : '';
}

function onlyEmbedded(asset, field) {
  const values=new Set((asset.captureMetadata?.tags?.[field]||[]).map(row=>row.value));
  return values.size===1?[...values][0]:'';
}

function mediaGeometry(asset) {
  let width=asset.width, height=asset.height;
  if(!width||!height)return {width:0,height:0, orientation:'unknown'};
  const aspect=String(asset.sampleAspectRatio||'').split(':').map(Number);
  if(aspect[0]>0 && aspect[1]>0)width*=aspect[0]/aspect[1];
  if(Math.abs(Math.round(asset.rotation||0))%180===90 || ['5','6','7','8'].includes(onlyEmbedded(asset,'orientation')))
    [width,height]=[height,width];
  return {width,height,orientation:width===height?'square':width>height?'landscape':'portrait'};
}

function captureIndex(asset) {
  const assignment=mediaLibraryState().assignments[asset.id];
  const detection=libraryEvidence[asset.id];
  const profile=assignment?.profile||detection?.profile;
  const camera=cameraName(profile)||[onlyEmbedded(asset,'make'),onlyEmbedded(asset,'model')].filter(Boolean).join(' ');
  const fps=asset.kind==='video'?(asset.captureMetadata?.video?.nominalRate||asset.nominalRate):'';
  const signs={smpte2084:'pq','arib-std-b67':'hlg',bt709:'sdr'};
  const mode=({pq2020:'pq','hlg-bt2100-1000-v1':'hlg','samsung-log-2025-v1':'samsung-log',
     rec709:'sdr',srgb:'sdr'})[assignment?.input?.profile] || detection?.signalMode ||
     (asset.colorMetadata?.dynamicHDR10PlusDetected?'hdr10plus':signs[asset.colorTransfer]||'unknown');
  const nominal=Number.isFinite(rateValue(fps))&&rateValue(fps)>0?fps:'';
  const date=onlyEmbedded(asset,'date').match(/^\d{4}[-:]\d{2}[-:]\d{2}/)?.[0].replaceAll(':','-')||'';
  return {name:asset.name,kind:asset.kind,camera,lens:profile?.lens?.name||onlyEmbedded(asset,'lens'),
          mode,codec:asset.codec==='unknown'?'':asset.codec||'',date,rate:nominal,
          resolution:asset.width&&asset.height?`${asset.width} × ${asset.height}`:'',
          orientation:mediaGeometry(asset).orientation, profileMode:profile?.mode?.name||onlyEmbedded(asset,'mode')};
}

function matchesMedia(row, filters) {
  for(const [key,value] of Object.entries(filters)){
    if(key==='search'){
      const haystack=Object.values(row).join(' ').toLocaleLowerCase();
      if(!value.toLocaleLowerCase().split(/\s+/).every(word=>haystack.includes(word)))return false;
    }else if(key==='from'||key==='through'){
      if(!row.date||(key==='from'?row.date<value:row.date>value))return false;
    }else if((row[key]||'unknown')!==value)return false;
  }
  return true;
}

function mediaAssetList(available, archived) {
  const {bins, smart, membership, view}=mediaLibraryState();
  const filters=view.filters;
  const collection=archived?'all':view.collection;
  const saved=smart.find(item=>item.id===collection);
  const rows=available.map((asset,index)=>({asset,index,values:captureIndex(asset)})).filter(({asset,values})=>{
    if(collection==='unfiled'&&membership[asset.id])return false;
    if(bins.some(bin=>bin.id===collection)&&membership[asset.id]!==collection)return false;
    return matchesMedia(values,filters)&&(!saved||matchesMedia(values,saved.filters));
  });
  if(view.sort==='import'){
    if(view.descending)rows.reverse();
  }else{
    const sortValue=({resolution:row=>row.values.resolution?row.asset.width*row.asset.height:null,
                      rate:row=>row.values.rate?rateValue(row.values.rate):null})[view.sort]||
        (row=>row.values[view.sort]||null);
    rows.sort((a,b)=>{
      const left=sortValue(a),right=sortValue(b);
      if(left==null||right==null)return left==null?(right==null?a.index-b.index:1):-1;
      const order=typeof left==='number'?left-right:libraryLexical.compare(left,right);
      return (view.descending?-order:order)||a.index-b.index;
    });
  }
  return rows.map(({asset})=>asset);
}

function collectionLabel(id) {
  const {bins,smart}=mediaLibraryState();
  return [...bins,...smart].find(item=>item.id===id)?.name||
        (id==='unfiled'?'Unfiled':'All media');
}

function describeFilter(key, value) {
  const label=key==='mode'?libraryModes[value]||value:value;
  return `${libraryLabels[key]}: ${label}`;
}

function paintMediaLibrary(archived) {
  const {bins,smart,view}=mediaLibraryState();
  const options=[['all','All media'],['unfiled','Unfiled'],
    ...bins.map(bin=>[bin.id,bin.name]),...smart.map(item=>[item.id,item.name+' · Smart'])];
  mediaOptions($('mediaCollection'),options,archived?'all':view.collection);
  $('mediaCollection').disabled=archived;
  $('mediaOrganize').disabled=archived;
  if($('searchAssets').value!==String(view.filters.search||''))$('searchAssets').value=view.filters.search||'';
  $('assetFilter').value=view.filters.kind||'all';
  const saved=!archived&&smart.find(item=>item.id===view.collection);
  const active=Object.entries(view.filters).map(([key,value])=>describeFilter(key,value));
  if(saved)active.unshift(...Object.entries(saved.filters).map(([key,value])=>describeFilter(key,value)));
  if(view.sort!=='import'||view.descending)active.push(librarySortLabels[view.sort]+(view.descending?' ↓':' ↑'));
  $('mediaActiveFilters').hidden=!active.length;
  $('mediaFilterSummary').textContent=active.join(' · ');
}

function updateLibrarySelectionControls() {
  const ids=visibleSelectedMedia();
  $('mediaMetadata').disabled=!ids.length;
  $('mediaMetadata').textContent=ids.length>1?`Metadata (${ids.length})`:'Metadata';
}

function visibleSelectedMedia() {
  return [...$('assetList').querySelectorAll('[data-asset]')]
      .map(card=>card.dataset.asset).filter(id=>librarySelection.has(id));
}

function setLibraryMainFilter(name, value) {
  writeLibrary(library=>{
    if(value&&value!=='all')library.view.filters[name]=value;
    else delete library.view.filters[name];
  });
}

function clearLibraryFilters({focus=false}={}) {
  writeLibrary(library=>{library.view=structuredClone(emptyMediaLibrary.view);});
  if(focus)$('searchAssets').focus();
}

function advancedFilterFields(library) {
  const rows=state.assets.map(captureIndex);
  const choices=(key, fallback)=> {
    const values=[...new Set(rows.map(row=>row[key]||'unknown'))].sort(libraryLexical.compare);
    if(fallback&&!values.includes(fallback))values.push(fallback);
    return values.map(value=>[value,key==='mode'?libraryModes[value]||value:value==='unknown'?'Unknown':value]);
  };
  const filters=library.view.filters;
  const entries=['camera','lens','codec','resolution','rate','orientation','mode'];
  $('mediaAdvancedFields').innerHTML=entries.map(key=>
    `<label>${libraryLabels[key]}<select id="mediaFilter-${key}"></select></label>`
  ).join('')+`<label>Captured from<input type="date" id="mediaFilter-from"></label>
    <label>Captured through<input type="date" id="mediaFilter-through"></label>
    <label>Sort by<select id="mediaFilter-sort"></select></label>
    <label class="media-check"><input id="mediaFilter-descending" type="checkbox"> Descending</label>`;
  for(const key of entries)mediaOptions($('mediaFilter-'+key),[['','Any'],...choices(key,filters[key])],filters[key]||'');
  for(const key of ['from','through'])$('mediaFilter-'+key).value=filters[key]||'';
  mediaOptions($('mediaFilter-sort'),Object.entries(librarySortLabels),library.view.sort);
  $('mediaFilter-descending').checked=library.view.descending;
}

function draftMediaFilters() {
  const filters={};
  for(const [key,value] of Object.entries(mediaLibraryState().view.filters))
    if(key==='search'||key==='kind')filters[key]=value;
  for(const key of ['camera','lens','codec','resolution','rate','orientation','mode','from','through']){
    const value=$('mediaFilter-'+key).value;
    if(value)filters[key]=value;
  }
  if(filters.from&&filters.through&&filters.from>filters.through)throw Error('Choose a valid capture date range');
  return filters;
}

function paintCollectionActions() {
  const {bins,smart,view}=mediaLibraryState();
  const ids=visibleSelectedMedia();
  mediaOptions($('mediaMoveDestination'),[['','Unfiled'],...bins.map(bin=>[bin.id,bin.name])]);
  $('mediaMoveSelected').disabled=!ids.length;
  $('mediaMoveSelected').textContent=ids.length?`Move ${ids.length} selected`:'Move selected';
  $('mediaUpdateSmart').disabled=!smart.some(item=>item.id===view.collection);
  $('mediaDeleteCollection').disabled=['all','unfiled'].includes(view.collection);
}

function openMediaOrganize() {
  advancedFilterFields(mediaLibraryState());
  paintCollectionActions();
  $('mediaOrganizeStatus').textContent='';
  $('mediaCollectionName').value='';
  openModal('mediaOrganizeModal');
}

function collectionEdit(action) {
  const status=$('mediaOrganizeStatus');
  try{
    action(status);
    paintCollectionActions();
  }catch(error){status.textContent=error.message;}
}

function saveMediaCollection(smart) {
  collectionEdit(status=>{
    const name=$('mediaCollectionName').value.trim();
    if(!name)throw Error('Enter a collection name');
    const filters=smart?draftMediaFilters():null;
    writeLibrary(library=>{
      if([...library.bins,...library.smart].some(item=>item.name.toLocaleLowerCase()===name.toLocaleLowerCase()))
        throw Error('A collection already uses this name');
      const item={id:uid(),name};
      if(smart)library.smart.push({...item,filters});
      else library.bins.push(item);
      library.view.collection=item.id;
      library.view.filters={};
    },{history:true});
    $('mediaCollectionName').value='';
    advancedFilterFields(mediaLibraryState());
    status.textContent=`${name} created`;
  });
}

function profileKey(profile) {
  return profile?`${profile.id}@${profile.version}`:'';
}

function profileSelectorOptions(profiles) {
  return [...profiles].sort((a,b)=>Number(!!b.favorite)-Number(!!a.favorite)||
      libraryLexical.compare(cameraName(a),cameraName(b))).map(profile=>[
        profileKey(profile),`${profile.favorite?'★ ':''}${cameraName(profile)} · v${profile.version}`
      ]);
}

async function loadLibraryProfiles() {
  const {profiles}=await request('camera/profiles');
  libraryProfiles=profiles;
}

async function refreshLibraryEvidence() {
  const generation=++libraryRecognitionGeneration;
  const projectId=state.projectId;
  if(!state.assets.some(asset=>asset.captureMetadata))return;
  try{
    const response=await request('camera/recognition','POST',{});
    if(generation!==libraryRecognitionGeneration||state?.projectId!==projectId)return;
    libraryEvidence=response.assets;
    renderAssets();
    if(!$('mediaMetadataModal').hidden)paintMetadataReadout();
  }catch(error){if(generation===libraryRecognitionGeneration)toast(error.message,true);}
}

function profileFacts(profile, entries) {
  const rows=entries.map(item=>{
    const sources=item.sources.map(id=>profile.sources.find(source=>source.id===id)).filter(Boolean);
    const facts=Object.entries(item.facts).map(([field,value])=>`<dt>${esc(field)}</dt><dd>${esc(value)}</dd>`).join('');
    return `<details class="media-disclosure"><summary>${esc(item.name)}</summary>
      <dl class="media-facts">${facts||'<dt>Details</dt><dd>Unavailable</dd>'}</dl>
      <p class="dialog-note">${esc(sources.map(source=>source.title).join(' · ')||'No source supplied')}</p></details>`;
  }).join('');
  return rows||'<p class="dialog-note">Unavailable</p>';
}

function chosenLibraryProfile() {
  return libraryProfiles.find(profile=>profileKey(profile)===$('cameraProfileChoice').value);
}

function paintProfiles(preferred) {
  const query=$('cameraProfileSearch').value.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
  const choices=libraryProfiles.filter(profile=>{
    if($('cameraFavoritesOnly').checked&&!profile.favorite)return false;
    const text=[cameraName(profile),...profile.modelAliases,...profile.lenses.map(item=>item.name),
                ...profile.modes.map(item=>item.name)].join(' ').toLocaleLowerCase();
    return query.every(word=>text.includes(word));
  });
  mediaOptions($('cameraProfileChoice'),profileSelectorOptions(choices),
               preferred??$('cameraProfileChoice').value);
  const profile=chosenLibraryProfile();
  for(const id of ['cameraFavorite','cameraProfileExport','cameraEditProfile','cameraUseProfile'])$(id).disabled=!profile;
  $('cameraUseProfile').disabled=!profile||!visibleSelectedMedia().length;
  $('cameraEditProfile').disabled=!profile||profile.bundled;
  $('cameraFavorite').textContent=profile?.favorite?'Remove from favorites':'Add to favorites';
  $('cameraFavorite').setAttribute('aria-pressed',String(!!profile?.favorite));
  if(!profile){
    $('cameraProfileDetails').innerHTML='<p class="dialog-note">No matching profiles. Clear the search or favorites filter.</p>';
    return;
  }
  const sources=profile.sources.map(source=>`<li><strong>${esc(source.title)}</strong> · ${esc(source.revision)}<br>
      <span class="media-source-url">${esc(source.url)}</span></li>`).join('');
  $('cameraProfileDetails').innerHTML=`<section class="media-documentation"><h3>${esc(cameraName(profile))}</h3>
    <p class="dialog-note">${profile.bundled?'Manufacturer documented · bundled profile':'User-supplied · verify the cited material'} · Revision ${profile.version}</p>
    ${profile.notes?`<p>${esc(profile.notes)}</p>`:''}
    <h4>Cameras and lenses</h4>${profileFacts(profile,profile.lenses)}
    <h4>Recording modes</h4>${profileFacts(profile,profile.modes)}
    <h4>Other capabilities</h4>${profileFacts(profile,profile.capabilities)}
    <details class="media-disclosure"><summary>Sources and revisions</summary>
      ${sources?`<ul class="media-provenance">${sources}</ul>`:'<p class="dialog-note">No sources supplied.</p>'}
    </details></section>`;
}

async function openCameraProfiles() {
  $('cameraProfileStatus').textContent='Reading the local library…';
  $('cameraEditArea').hidden=true;
  openModal('cameraProfilesModal');
  try{
    await loadLibraryProfiles();
    if($('cameraProfilesModal').hidden)return;
    paintProfiles();
    $('cameraProfileStatus').textContent='';
  }catch(error){$('cameraProfileStatus').textContent=error.message;}
}

async function changeProfiles(action) {
  const status=$('cameraProfileStatus');
  try{
    const profile=await action();
    if(!profile)return;
    await loadLibraryProfiles();
    $('cameraFavoritesOnly').checked=false;
    $('cameraProfileSearch').value='';
    paintProfiles(profileKey(profile));
    status.textContent=`${cameraName(profile)} · revision ${profile.version} selected`;
    void refreshLibraryEvidence();
  }catch(error){status.textContent=error.message;}
}

function saveProfileDownload(profile) {
  const file=new Blob([JSON.stringify(profile,null,2)+'\n'],{type:'application/json'});
  const url=URL.createObjectURL(file);
  const link=document.createElement('a');
  link.href=url;
  link.download=`${profile.id}-v${profile.version}.vlogcraft-camera.json`;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}

function factList(rows) {
  return `<dl class="media-facts">${rows.map(([name,value])=>
    `<dt>${esc(name)}</dt><dd>${esc(value??'Unavailable')||'Unavailable'}</dd>`).join('')}</dl>`;
}

function displayTags(asset, fields) {
  const names={
    make:'Manufacturer', model:'Model', lens:'Lens', mode:'Recording mode', date:'Capture / creation date',
    focalLength:'Focal length', aperture:'Aperture', exposure:'Exposure', iso:'ISO',
    location:'Location (private)', deviceId:'Device identifier (private)', lensId:'Lens identifier (private)',
    owner:'Owner / author (private)', software:'Firmware / software'
  };
  return factList(fields.map(key=>[names[key],asset.captureMetadata?.tags?.[key]
    ?.map(row=>`${row.value} [${row.origin}]`).join(' · ')]));
}

function currentMetadataAsset() {
  return assetById($('metadataAsset').value);
}

function paintMetadataReadout() {
  const asset=currentMetadataAsset();
  if(!asset)return;
  const capture=asset.captureMetadata||{}, video=capture.video||{}, audio=capture.audio||{}, color=asset.colorMetadata||{};
  const detected=libraryEvidence[asset.id];
  const assignment=mediaLibraryState().assignments[asset.id];
  const confidence={high:'High · embedded make and model', 'model-only':'Model matches · make unavailable',
    conflicting:'Conflicting embedded camera identifiers', ambiguous:'Multiple compatible camera profiles',
    unknown:'No compatible camera profile'};
  const cadence={ratesDiffer:'Nominal and average differ · VFR unconfirmed', variable:'Variable packet cadence detected',
    constant:'Uniform packet cadence throughout', sampleUniform:'Uniform in first 384 packets · remainder unchecked',
    unknown:'Unconfirmed · inspect the original to sample packet cadence'};
  const geometry=mediaGeometry(asset);
  const known=value=>value==='unknown'?null:value;
  const signalMode=detected?.signalMode||captureIndex(asset).mode;
  const sideData=color.sideData||[];
  const count=metadataIds.length;
  $('metadataReadout').innerHTML=`<section class="media-documentation">
    <h3>Camera recognition</h3>${factList([
      ['Detected camera',cameraName(detected?.profile)||null],['Confidence',confidence[detected?.status]||'Awaiting local evidence'],
      ['Possible matches',detected?.candidates?.join(' · ')],['Detected lens',detected?.profile?.lens?.name],
      ['Detected mode',detected?.profile?.mode?.name],['Embedded signal',libraryModes[signalMode]],
      ['Documented raster/rate matches',detected?.modeCandidates?.join(' · ')],
      ['Saved camera',assignment?.profile?`${cameraName(assignment.profile)} · v${assignment.profile.version}`:null],
      ['Saved lens',assignment?.profile?.lens?.name],['Saved recording mode',assignment?.profile?.mode?.name],
      ['Saved input default',assignment?.input?
           `${metadataInputLabel(assignment.input.profile)} · ${assignment.input.range} range · ${assignment.input.pixelAspect||'source'} aspect`:null],
    ])}${displayTags(asset,['make','model','lens','mode'])}
    ${signalMode==='conflicting'?'<p class="dialog-note">The embedded recording-mode and signal tags disagree. Confirm the capture settings before reinterpreting this asset.</p>':''}</section>
    <details class="media-disclosure" open><summary>Picture and sound</summary>${factList([
      ['Source storage',asset.missing?'Offline · relink to reconnect':asset.ingest==='copy'?'Studio copy':
                        asset.ingest==='phone-copy'?'Local phone copy':'Linked original'],
      ['Encoded resolution',asset.width&&asset.height?`${asset.width} × ${asset.height}`:null],
      ['Display orientation (derived)',known(geometry.orientation)],['Rotation / EXIF',
               [asset.rotation?asset.rotation+'°':'',onlyEmbedded(asset,'orientation')].filter(Boolean).join(' · ')],
      ['Sample aspect ratio',known(asset.sampleAspectRatio)],['Nominal frame rate',video.nominalRate||known(asset.nominalRate)],
      ['Average frame rate',video.averageRate||known(asset.averageRate)],
      ['Frame rate status',asset.kind==='video'?cadence[video.cadence||'unknown']:null],
      ['Video codec / profile',asset.kind==='audio'?null:[video.codec||known(asset.codec),video.profile||color.codecProfile].filter(Boolean).join(' · ')],
      ['Bit depth / chroma',asset.kind==='audio'?null:[video.depth||color.bitDepth,video.chroma||known(color.chroma),video.pixelFormat].filter(Boolean).join(' · ')],
      ['Primaries',known(asset.colorPrimaries)],['Transfer',known(asset.colorTransfer)],['Matrix',known(asset.colorSpace)],['Signal range',known(asset.colorRange)],
      ['HDR metadata coverage',color.coverage?.replaceAll('_',' ')],
      ['Audio codec / profile',[audio.codec,audio.profile].filter(Boolean).join(' · ')],
      ['Audio sample rate',audio.sampleRate||asset.audioSampleRate],['Audio channels',audio.channels||asset.audioChannels],
      ['Audio layout',audio.layout||asset.audioChannelLayout],
    ])}${sideData.length?`<details class="media-disclosure"><summary>HDR payload details</summary><pre>${esc(JSON.stringify(sideData,null,2))}</pre></details>`:''}
    </details>
    <details class="media-disclosure"><summary>Capture and identifying tags</summary>${displayTags(asset,
       ['date','focalLength','aperture','exposure','iso','location','deviceId','lensId','owner','software'])}</details>`;
  $('metadataRefresh').disabled=mediaTaskPending||metadataIds.every(id=>assetById(id)?.missing);
  $('metadataMatchSequence').disabled=asset.missing||asset.kind==='audio'||!asset.width||!asset.height;
  $('metadataUseDetected').disabled=count!==1||!detected?.profile;
}

const metadataColorChoices=[
  ['keep','Keep saved default'],['source','Use embedded source tags'],
  ['rec709','Rec.709'],['pq2020','Rec.2020 PQ'],['hlg-bt2100-1000-v1','HLG · 1000-nit reference'],
  ['samsung-log-2025-v1','Samsung Log · 2025 transform'],['srgb','Interpret stills as sRGB']
];

function metadataInputLabel(value) {
  return metadataColorChoices.find(([id])=>id===value)?.[1]||value;
}

function activeMetadataProfile() {
  return metadataChoices.find(profile=>profileKey(profile)===$('metadataProfile').value);
}

function paintMetadataLensMode(lens='',mode='') {
  const profile=activeMetadataProfile();
  mediaOptions($('metadataLens'),[['','Unspecified'],...(profile?.lenses||[]).map(item=>[item.id,item.name])],lens);
  mediaOptions($('metadataMode'),[['','Unspecified'],...(profile?.modes||[]).map(item=>[item.id,item.name])],mode);
  $('metadataLens').disabled=!profile;
  $('metadataMode').disabled=!profile;
}

function paintMetadataInput() {
  const sameKind=new Set(metadataIds.map(id=>assetById(id)?.kind));
  const pictures=sameKind.size===1&&!sameKind.has('audio');
  const video=pictures&&sameKind.has('video');
  mediaOptions($('metadataInput'),metadataColorChoices.filter(([key])=>
    key==='keep'||pictures&&(key==='source'||(video?key!=='srgb':key==='srgb'))),'keep');
  $('metadataInput').disabled=!pictures;
  $('metadataRange').value='auto';
  $('metadataAspect').value='source';
  $('metadataExisting').checked=false;
  $('metadataExistingRow').hidden=!pictures;
  updateMetadataInput();
}

function updateMetadataInput() {
  const pictureType=assetById(metadataIds[0])?.kind;
  const input=$('metadataInput').value;
  $('metadataRange').disabled=input==='keep'||pictureType!=='video';
  $('metadataAspect').disabled=input==='keep'||pictureType!=='video';
  $('metadataExisting').disabled=input==='keep';
  $('metadataInterpretationNote').textContent=({keep:'Assign a camera, lens or mode independently of color. Mixed media supports batch camera assignments.',
    source:'Embedded color tags still require a valid transfer and range. Turn on managed color where needed to use an explicit override.',
    'samsung-log-2025-v1':'Use only for a confirmed Samsung Log recording. This is the 2025 technical input transform and requires managed color.',
    'hlg-bt2100-1000-v1':'The HLG reference assumes Rec.2020, a 1000-nit ideal-black display and system gamma 1.2. Requires managed color.',
    srgb:'This sRGB input override applies to still images in managed color.'})[input]||
    'Explicit technical input overrides require managed color. Confirm the source transfer and range.';
}

function chooseMetadataAssignment(asset, preferred=null) {
  const saved=mediaLibraryState().assignments[asset.id]?.profile;
  const candidates=libraryProfiles.slice();
  if(saved&&!candidates.some(p=>profileKey(p)===profileKey(saved))){
    candidates.push({...saved, lenses:saved.lens?[saved.lens]:[], modes:saved.mode?[saved.mode]:[]});
  }
  metadataChoices=candidates;
  mediaOptions($('metadataProfile'),[['keep','Keep saved assignment'],['none','Clear assignment'],
    ...profileSelectorOptions(candidates)],preferred?profileKey(preferred):'keep');
  paintMetadataLensMode(preferred?.lens?.id,preferred?.mode?.id);
}

async function openMediaMetadata(ids, preferred=null) {
  metadataIds=ids.filter(id=>assetById(id));
  if(!metadataIds.length)return;
  const first=assetById(metadataIds[0]);
  const status=$('metadataStatus');
  status.textContent=metadataIds.length>1?`Apply settings below to ${metadataIds.length} assets.`:'';
  mediaOptions($('metadataAsset'),metadataIds.map(id=>[id,assetById(id).name]),first.id);
  chooseMetadataAssignment(first,preferred);
  paintMetadataInput();
  paintMetadataReadout();
  openModal('mediaMetadataModal');
  try{
    await loadLibraryProfiles();
    if(!$('mediaMetadataModal').hidden&&$('metadataProfile').value==='keep'&&!preferred)
      chooseMetadataAssignment(currentMetadataAsset());
    void refreshLibraryEvidence();
  }catch(error){status.textContent=error.message;}
}

function mediaClips(tracks, run, ancestorLocked=false) {
  for(const track of tracks)for(const clip of track.clips){
    const locked=ancestorLocked||track.locked||clip.locked;
    run(clip,locked);
    if(clip.kind==='sequence')mediaClips(clip.children,run,locked);
  }
}

async function applyMetadata() {
  const status=$('metadataStatus'), id=$('metadataProfile').value;
  const selected=activeMetadataProfile();
  const project=state, ids=metadataIds.slice();
  const applyExisting=$('metadataExisting').checked;
  const color=$('metadataInput').value;
  $('metadataApply').disabled=true;
  try{
    let profile;
    if(id==='none')profile=null;
    else if(selected){
      const lens=$('metadataLens').value, mode=$('metadataMode').value;
      const saved=mediaLibraryState().assignments[ids[0]]?.profile;
      if(!libraryProfiles.some(p=>profileKey(p)===profileKey(selected))){
        if(ids.length!==1||!saved||lens!==(saved.lens?.id||'')||mode!==(saved.mode?.id||''))
          throw Error('This saved profile revision is unavailable. Choose a current revision for changes.');
        profile=saved;
      }else{
        const {assignment}=await request('camera/assignment','POST',{
          id:selected.id,version:selected.version,lens,mode
        });
        profile=assignment;
      }
    }
    if(state!==project||$('mediaMetadataModal').hidden)return;
    let input;
    if(color!=='keep'){
      const range=color==='srgb'?'full':$('metadataRange').value, pixelAspect=$('metadataAspect').value;
      input=color==='source'&&range==='auto'&&pixelAspect==='source'?null:{profile:color,range,pixelAspect};
    }
    const occurrences=[];
    if(applyExisting&&input!==undefined)mediaClips(state.tracks,(clip,locked)=>{
      if(!locked&&ids.includes(clip.assetId)&&['image','video'].includes(clip.kind)&&
          JSON.stringify(clip.inputColor||null)!==JSON.stringify(input))occurrences.push(clip);
    });
    const updated=structuredClone(mediaLibraryState());
    for(const aid of ids){
      const entry={...updated.assignments[aid]};
      if(profile)entry.profile=profile;
      if(profile===null)delete entry.profile;
      if(input)entry.input=input;
      if(input===null)delete entry.input;
      if(entry.profile||entry.input)updated.assignments[aid]=entry;
      else delete updated.assignments[aid];
    }
    if(JSON.stringify(updated)===JSON.stringify(mediaLibraryState())&&!occurrences.length){
      status.textContent='No changes to apply';
      return;
    }
    snapshot({libraryOnly:!occurrences.length});
    state.output.mediaLibrary=updated;
    for(const clip of occurrences){
      if(input)clip.inputColor={...input};
      else delete clip.inputColor;
    }
    if(occurrences.length)redraw();
    else renderAssets();
    save();
    chooseMetadataAssignment(currentMetadataAsset());
    paintMetadataInput();
    paintMetadataReadout();
    status.textContent=`Saved for ${ids.length} ${ids.length===1?'asset':'assets'}${occurrences.length?` and ${occurrences.length} timeline clips`:''}. Undo is available.`;
  }catch(error){status.textContent=error.message;}
  finally{$('metadataApply').disabled=false;}
}

async function matchSequenceToAsset() {
  const asset=currentMetadataAsset(), project=state;
  if(!asset||asset.kind==='audio')return;
  const {width,height}=mediaGeometry(asset);
  const raster=[width,height].map(value=>2*Math.round(value/2));
  if(raster.some(value=>value<16||value>16384)){
    $('metadataStatus').textContent='The source dimensions are outside the supported sequence range.';
    return;
  }
  const ordered=[asset.nominalRate,asset.averageRate];
  const fps=hasMastering()?state.output.fps:ordered.map(rate=>sequenceRates.find(([value])=>
    String(value)===String(rate).replace(/\/1$/,'')
  )?.[0]).find(Boolean)||state.output.fps;
  const accepted=await askEditor({title:'Match sequence to this source?',
    message:`Apply ${raster[0]} × ${raster[1]} at ${rateLabel(fps)} fps to the sequence and standard export defaults.`,
    action:'Match sequence'});
  if(!accepted||state!==project)return;
  try{
    const output={...state.output,width:raster[0],height:raster[1],fps};
    const tracks=reframeCaptionTracks(state.tracks,rateValue(fps));
    if(hasModernText(tracks))await checkTextLayout(tracks,output);
    if(state!==project)return;
    snapshot();
    Object.assign(state,{output,tracks});
    redraw();
    save();
    $('metadataStatus').textContent='Sequence and standard export defaults updated.';
  }catch(error){$('metadataStatus').textContent=error.message;}
}

function applyAssetInputDefault(clip,asset) {
  if(!['video','image'].includes(clip.kind))return;
  const input=mediaLibraryState().assignments[asset.id]?.input;
  if(input)clip.inputColor=structuredClone(input);
}

function mediaPause(ms) {
  return new Promise(resolve=>setTimeout(resolve,ms));
}

function paintMediaTask(job) {
  $('mediaJob').hidden=job.status!=='rendering';
  const bytes=job.bytesTotal?` · ${fileSize(job.bytesDone)} / ${fileSize(job.bytesTotal)}`:'';
  const counts=job.total?` · ${job.done} / ${job.total}`:'';
  const progress=$('mediaJobProgress');
  progress.max=Math.max(1,job.total||1);
  if(job.total)progress.value=job.done+(job.stage==='copying original'&&job.bytesTotal?job.bytesDone/job.bytesTotal:0);
  else progress.removeAttribute('value');
  const text=[job.title,job.stage,job.current].filter(Boolean).join(' · ')+counts+bytes;
  $('mediaJobStatus').textContent=text;
  if(job.title==='Inspecting metadata'&&!$('mediaMetadataModal').hidden&&job.status==='rendering')
    $('metadataStatus').textContent=text;
}

async function runMediaTask(start, {append=false, inspect=false, relink=false, bin=null}={}) {
  if(mediaTaskPending)throw Error('A media job is already running');
  mediaTaskPending=true;
  const project=state;
  try{
    await flushSave();
    let job=await start();
    if(job.cancelled)return;
    mediaTaskId=job.id;
    $('mediaJobCancel').disabled=false;
    while(state===project&&job.status==='rendering'){
      paintMediaTask(job);
      await mediaPause(160);
      job=await request('media/status?id='+encodeURIComponent(mediaTaskId));
    }
    if(state!==project)return;
    const fresh=[];
    for(const asset of job.assets){
      const old=assetById(asset.id);
      if(old)Object.assign(old,asset,relink?{missing:false}:{});
      else {state.assets.push(asset);fresh.push(asset.id);}
      if(append&&job.status!=='cancelled')addAsset(asset);
    }
    if(bin&&fresh.length)writeLibrary(library=>{
      if(library.bins.some(item=>item.id===bin))for(const id of fresh)library.membership[id]=bin;
    });
    if(fresh.length||relink||inspect)void refreshLibraryEvidence();
    if(relink&&job.assets.length)refreshPlayers();
    renderAssets();
    const text=job.errors[0]||
      (job.status==='cancelled'?`Stopped · ${job.assets.length} completed`:
       `${inspect?'Inspected':relink?'Relinked':'Imported'} ${job.assets.length} ${job.assets.length===1?'asset':'assets'}`);
    if(inspect&&!$('mediaMetadataModal').hidden)$('metadataStatus').textContent=text;
    else toast(text,job.errors.length>0);
  }finally{
    mediaTaskId=null;
    mediaTaskPending=false;
    $('mediaJob').hidden=true;
    if(!$('mediaMetadataModal').hidden)paintMetadataReadout();
  }
}

async function cancelMediaTask() {
  if(!mediaTaskId)return;
  $('mediaJobCancel').disabled=true;
  try{await request('media/cancel','POST',{id:mediaTaskId});}
  catch(error){toast(error.message,true);}
}

async function readOriginalMetadata() {
  const ids=metadataIds.filter(id=>!assetById(id)?.missing);
  if(!ids.length)return;
  $('metadataRefresh').disabled=true;
  $('metadataCancel').hidden=false;
  try{
    await runMediaTask(()=>request('media/probe','POST',{assetIds:ids,checkCadence:true}),{inspect:true});
  }catch(error){$('metadataStatus').textContent=error.message;}
  finally{$('metadataCancel').hidden=true;}
}

function paintIngest() {
  const mode=$('mediaIngestMode').value;
  const linked=mode==='linked', phone=mode==='phone', dest=$('mediaIngestDestination').value;
  $('mediaIngestDestinationRow').hidden=linked;
  $('mediaChooseDestination').hidden=linked;
  $('mediaUseProjectFolder').hidden=linked;
  $('mediaOpenDestination').hidden=!phone;
  $('mediaOpenDestination').disabled=!dest;
  $('mediaIngestFiles').disabled=!linked&&!dest;
  $('mediaIngestFolder').disabled=!linked&&!dest;
  $('mediaIngestFiles').textContent=phone?'Choose copied files…':'Choose files…';
  $('mediaIngestFolder').textContent=phone?'Choose copied folder…':'Choose folder…';
  $('mediaPhoneGuide').hidden=!phone;
  $('mediaIngestNote').textContent=linked?'Studio references the selected paths. Use Relink on an offline asset when the source reconnects or moves.':
    phone?'A phone shown under This PC may use MTP. Choose a persistent local destination before importing.':
      'Copies are stored in the destination you choose. Studio leaves the source files in place.';
}

function openMediaIngest(mode='copy') {
  if(!state.desktop){
    $('fileInput').click();
    return;
  }
  $('mediaIngestMode').value=mode;
  $('mediaIngestStatus').textContent='';
  paintIngest();
  openModal('mediaIngestModal');
}

async function selectMediaForIngest(purpose, purposeAction, folder=null) {
  if(mediaPickerPending)return;
  mediaPickerPending=true;
  try{
    const {selection}=await request('media/pick','POST',{purpose,folder});
    if(selection&&(!Array.isArray(selection)||selection.length))await purposeAction(selection);
  }catch(error){
    if(!$('mediaIngestModal').hidden)$('mediaIngestStatus').textContent=error.message;
    else toast(error.message,true);
  }finally{mediaPickerPending=false;}
}

async function startSelectedIngest(purpose) {
  const mode=$('mediaIngestMode').value, destination=$('mediaIngestDestination').value;
  await selectMediaForIngest(purpose,async selection=>{
    const data={mode:mode==='phone'?'linked':mode,destination,autoProxy:useProxies};
    if(mode==='phone')data.phoneDestination=destination;
    if(purpose==='folder')data.folder=selection;
    else data.paths=selection;
    const library=mediaLibraryState();
    const bin=library.bins.find(item=>item.id===library.view.collection)?.id;
    closeModal('mediaIngestModal');
    await runMediaTask(()=>request('media/start','POST',data),{bin});
  },mode==='phone'?destination:null);
}

function usedCaptureAssets() {
  const ids=new Set();
  mediaClips(state.tracks,clip=>{if(clip.assetId)ids.add(clip.assetId);});
  return state.assets.filter(asset=>ids.has(asset.id));
}

function paintCapturePrivacy() {
  const chosen=$('capturePrivacy'), source=$('capturePrivacySource');
  const policy=chosen.value;
  const assetCount=usedCaptureAssets().length;
  const selected=assetById(source.value);
  const restricted=(!$('checkpointExportRow').hidden&&$('checkpointExport').checked)||
      (!$('nativeProjectExport').hidden&&$('useNativeProjectExport').checked);
  $('capturePrivacySourceRow').hidden=policy!=='copy';
  $('capturePrivacyPanel').querySelector('summary').textContent='Capture metadata privacy · '+({
    strip:'strip',retain:'retain sole source',copy:'copy selected source'
  })[policy];
  const limitation=restricted?'This delivery supports Strip only.':
    policy==='retain'&&assetCount!==1?'Retain requires exactly one source asset in this timeline.':
    policy==='copy'&&!selected?'Choose a source used in the timeline.':
    policy==='copy'&&!selected?.captureMetadata?'Open this asset in Metadata and read the original before exporting.':'';
  $('capturePrivacyNote').textContent=[limitation,policy==='strip'?
    'Studio strips capture tags from the MP4 container. Picture, timing and HDR signaling are preserved.':
    'MP4 copies recognized, unambiguous GPS and identifying tags. This can disclose location, camera identity and capture time. Scene pixels and audio can identify a location under every policy.'
  ].filter(Boolean).join(' ');
}

function initCapturePrivacy() {
  const value=state.output.capturePrivacy||{policy:'strip'};
  const sources=usedCaptureAssets().map(asset=>[asset.id,asset.name]);
  mediaOptions($('capturePrivacySource'),[['','Choose a timeline asset'],...sources],value.assetId||'');
  $('capturePrivacy').value=value.policy;
  paintCapturePrivacy();
}

function saveCapturePrivacy() {
  const policy=$('capturePrivacy').value;
  const assetId=$('capturePrivacySource').value;
  paintCapturePrivacy();
  if(policy==='copy'&&!assetId)return;
  const value=policy==='copy'?{policy,assetId}:{policy};
  if(JSON.stringify(state.output.capturePrivacy||{policy:'strip'})===JSON.stringify(value))return;
  state.output.capturePrivacy=value;
  save();
}

function verifyCapturePrivacyControls() {
  if($('capturePrivacy').value==='copy'&&!$('capturePrivacySource').value)
    throw Error('Choose a capture metadata source or select Strip capture tags.');
}

function setupMediaLibrary() {
  $('dropBtn').onclick=()=>openMediaIngest();
  $('mediaCollection').onchange=event=>{
    librarySelection.clear();
    writeLibrary(library=>{library.view.collection=event.target.value;});
  };
  $('searchAssets').oninput=event=>setLibraryMainFilter('search',event.target.value.slice(0,180));
  $('assetFilter').onchange=event=>setLibraryMainFilter('kind',event.target.value);
  $('mediaClearFilters').onclick=()=>clearLibraryFilters({focus:true});
  $('mediaOrganize').onclick=openMediaOrganize;
  $('mediaMetadata').onclick=()=>void openMediaMetadata(visibleSelectedMedia());
  $('mediaApplyAdvanced').onclick=()=>collectionEdit(status=>{
    const filters=draftMediaFilters();
    writeLibrary(library=>Object.assign(library.view,{
      filters,sort:$('mediaFilter-sort').value,descending:$('mediaFilter-descending').checked
    }));
    status.textContent='Filters and sort applied';
  });
  $('mediaResetAdvanced').onclick=()=>{
    clearLibraryFilters();
    advancedFilterFields(mediaLibraryState());
    paintCollectionActions();
    $('mediaOrganizeStatus').textContent='All filters cleared';
  };
  $('mediaNewBin').onclick=()=>saveMediaCollection(false);
  $('mediaNewSmart').onclick=()=>saveMediaCollection(true);
  $('mediaMoveSelected').onclick=()=>collectionEdit(status=>{
    const ids=visibleSelectedMedia(), bin=$('mediaMoveDestination').value;
    writeLibrary(library=>{
      for(const id of ids){
        if(bin)library.membership[id]=bin;
        else delete library.membership[id];
      }
    },{history:true});
    status.textContent=`Moved ${ids.length} selected ${ids.length===1?'asset':'assets'} to ${collectionLabel(bin||'unfiled')}`;
  });
  $('mediaUpdateSmart').onclick=()=>collectionEdit(status=>{
    const filters=draftMediaFilters();
    writeLibrary(library=>{
      const current=library.smart.find(item=>item.id===library.view.collection);
      if(!current)return;
      current.filters=filters;
      library.view.filters={};
    },{history:true});
    advancedFilterFields(mediaLibraryState());
    status.textContent='Smart collection updated';
  });
  $('mediaDeleteCollection').onclick=()=>collectionEdit(status=>{
    writeLibrary(library=>{
      const id=library.view.collection;
      library.bins=library.bins.filter(item=>item.id!==id);
      library.smart=library.smart.filter(item=>item.id!==id);
      library.membership=Object.fromEntries(Object.entries(library.membership).filter(([,bin])=>bin!==id));
      library.view.collection='all';
    },{history:true});
    status.textContent='Collection removed. Its assets remain in the library.';
  });
  $('cameraProfilesBtn').onclick=()=>void openCameraProfiles();
  for(const id of ['cameraProfileChoice','cameraFavoritesOnly'])$(id).onchange=()=>paintProfiles();
  $('cameraProfileSearch').oninput=()=>paintProfiles();
  $('cameraFavorite').onclick=async()=>{
    const profile=chosenLibraryProfile();
    if(!profile)return;
    try{
      await request('camera/favorite','POST',{id:profile.id,favorite:!profile.favorite});
      await loadLibraryProfiles();
      paintProfiles(profileKey(profile));
    }catch(error){$('cameraProfileStatus').textContent=error.message;}
  };
  $('cameraProfileExport').onclick=()=>void changeProfiles(async()=>{
    const profile=chosenLibraryProfile();
    if(!profile)return null;
    const response=await request('camera/export','POST',{id:profile.id,version:profile.version});
    if(response.cancelled)return null;
    if(response.profile)saveProfileDownload(response.profile);
    $('cameraProfileStatus').textContent='Profile exported as local JSON';
    return null;
  });
  $('cameraProfileImport').onclick=()=>$('cameraProfileFile').click();
  $('cameraProfileFile').onchange=event=>{
    const file=event.target.files[0];
    event.target.value='';
    if(!file)return;
    void changeProfiles(async()=>{
      if(file.size>192*1024)throw Error('This camera profile exceeds the local file size limit.');
      return (await request('camera/import','POST',{profile:JSON.parse(await file.text())})).profile;
    });
  };
  $('cameraCreateProfile').onclick=()=>void changeProfiles(async()=>(await request('camera/create','POST',{
      manufacturer:$('cameraNewMake').value,model:$('cameraNewModel').value
  })).profile);
  $('cameraEditProfile').onclick=()=>void changeProfiles(async()=>{
    const profile=chosenLibraryProfile();
    if(!profile)return null;
    const data=(await request('camera/read','POST',{id:profile.id,version:profile.version})).profile;
    data.version++;
    $('cameraEditJson').value=JSON.stringify(data,null,2);
    $('cameraEditArea').hidden=false;
    $('cameraEditJson').focus();
    return null;
  });
  $('cameraSaveProfile').onclick=()=>void changeProfiles(async()=>{
    const data=JSON.parse($('cameraEditJson').value);
    const {profile}=await request('camera/import','POST',{profile:data});
    $('cameraEditArea').hidden=true;
    return profile;
  });
  $('cameraUseProfile').onclick=()=>void openMediaMetadata(visibleSelectedMedia(),chosenLibraryProfile());
  $('metadataAsset').onchange=()=>paintMetadataReadout();
  $('metadataProfile').onchange=()=>paintMetadataLensMode();
  $('metadataInput').onchange=updateMetadataInput;
  $('metadataUseDetected').onclick=()=>{
    const asset=currentMetadataAsset();
    const found=libraryEvidence[asset?.id]?.profile;
    if(found)chooseMetadataAssignment(asset,found);
  };
  $('metadataRefresh').onclick=()=>void readOriginalMetadata();
  $('metadataCancel').onclick=()=>void cancelMediaTask();
  $('metadataMatchSequence').onclick=()=>void matchSequenceToAsset();
  $('metadataApply').onclick=()=>void applyMetadata();
  $('mediaJobCancel').onclick=()=>void cancelMediaTask();
  $('mediaIngestMode').onchange=paintIngest;
  $('mediaChooseDestination').onclick=()=>void selectMediaForIngest('destination',path=>{
    $('mediaIngestDestination').value=path;
    paintIngest();
  });
  $('mediaUseProjectFolder').onclick=async()=>{
    try{
      $('mediaIngestDestination').value=(await request('media/destination','POST',{})).path;
      paintIngest();
    }catch(error){$('mediaIngestStatus').textContent=error.message;}
  };
  $('mediaOpenDestination').onclick=()=>void request('media/open-folder','POST',{path:$('mediaIngestDestination').value})
    .catch(error=>{$('mediaIngestStatus').textContent=error.message;});
  $('mediaIngestFiles').onclick=()=>void startSelectedIngest('files');
  $('mediaIngestFolder').onclick=()=>void startSelectedIngest('folder');
  $('capturePrivacy').onchange=$('capturePrivacySource').onchange=saveCapturePrivacy;
}
