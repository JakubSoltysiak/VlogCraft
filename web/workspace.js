/* Layout and command presentation. Editing, transport and export keep their own handlers. */
const inspectorViews = new Map();
const inspectorDrafts = new Map();
const inspectorDraftFields = '#sequenceAspect, #sequenceWidth, #sequenceHeight, #graphicEditForm :is(input, select, textarea), '+
  '#curveTime, #curveValue, #curveMode, #curveHandles';
let renderedInspector;
const workspaceNames = ['Edit', 'Color', 'Audio', 'Export'];
let workspacePreset = 'Edit';

function sequenceSummary() {
  const rows = [['Frame size', state.output.width+' × '+state.output.height],
    ['Frame rate', rateLabel(state.output.fps)+' fps'], ['Duration', timecode(duration())],
    ['Tracks', state.tracks.length], ['Media', state.assets.length-(state.output.removedMedia||[]).length]];
  return '<div class="inspector-identity"><h3>'+esc(state.name)+'</h3><p>Select a timeline clip to edit its properties.</p></div>'+
    '<dl class="sequence-summary">'+rows.map(([key,value])=>'<dt>'+key+'</dt><dd>'+esc(String(value))+'</dd>').join('')+'</dl>';
}

function inspectorFields(host){
  return Array.from(host.querySelectorAll(inspectorDraftFields),field=>[field.id||field.name,field]);
}

function inspectorFieldValue(field){
  return field.type==='checkbox'?field.checked:field.value;
}

function inspectorDisclosures(host){
  return Array.from(host.querySelectorAll('.inspector-group details'),detail=>[
    detail.id||detail.dataset.masterSection||detail.firstElementChild.textContent,detail
  ]);
}

function inspectorFocus(host){
  const active=document.activeElement;
  if(!host.contains(active))return null;
  const key=active.id||active.name;
  const section=active.matches('summary')?active.parentElement.dataset.section:null;
  if(!key&&!section)return null;
  return {key,section,start:active.selectionStart,end:active.selectionEnd,direction:active.selectionDirection};
}

function restoreInspectorFocus(host,focus){
  if(!focus)return;
  const target=focus.section?Array.from(host.querySelectorAll('.inspector-group'))
    .find(group=>group.dataset.section===focus.section)?.firstElementChild:
    Array.from(host.querySelectorAll('[id], #graphicEditForm [name]')).find(el=>(el.id||el.name)===focus.key);
  const enclosing=target?.matches('summary')?target.parentElement.parentElement:target;
  if(!target||enclosing?.closest('details:not([open]), [hidden], .inspector-closed')||target.disabled)return;
  target.focus({preventScroll:true});
  if(Number.isInteger(focus.start)&&target.selectionStart!==null)
    target.setSelectionRange(focus.start,focus.end,focus.direction);
}

function inspectorKeySelection(){
  const list=$('curveKeyList');
  return list?{index:list.value,at:playhead}:null;
}

// Selecting a different key changes the model-backed defaults without a remount.
function beginInspectorKeyDraft(){
  renderedInspector.keySelection=inspectorKeySelection();
  for(const [id,field] of inspectorFields($('inspectorContent'))){
    if(id.startsWith('curve'))renderedInspector.baseline.set(id,inspectorFieldValue(field));
  }
}

function rememberInspectorView(){
  if(!renderedInspector)return;
  const host=$('inspectorContent');
  const {name,context,baseline,groups}=renderedInspector;
  const previous=inspectorViews.get(name);
  const focus=inspectorFocus(host);
  inspectorViews.set(name,{key:context.key,scroll:host.scrollTop,focus:
    focus||(previous?.key===context.key?previous.focus:null),
    sections:new Map(groups.map(group=>[group.dataset.section,group.open])),
    disclosures:new Map(inspectorDisclosures(host).map(([key,detail])=>[key,detail.open]))});
  const fields=new Map();
  for(const [key,field] of inspectorFields(host)){
    const original=baseline.get(key),value=inspectorFieldValue(field);
    if(value!==original){
      const selection=Number.isInteger(field.selectionStart)?
        [field.selectionStart,field.selectionEnd,field.selectionDirection]:null;
      fields.set(key,{original,value,selection});
    }
  }
  inspectorDrafts.set(context.tab,{key:context.key,clip:context.clip,animation:context.animation,
    keySelection:renderedInspector.keySelection,fields});
}

function orderInspectorGroups(host,groups,sections){
  const priority=workspacePreset==='Audio'?['TRACK MASTERING','FINAL MIX']:
    workspacePreset==='Color'?['COLOR GRADE']:[];
  const ordered=[...priority.map(key=>groups.find(group=>group.dataset.section===key)).filter(Boolean),
    ...groups.filter(group=>!priority.includes(group.dataset.section))];
  let next=null;
  for(const group of ordered.slice().reverse()){
    const key=group.dataset.section;
    group.open=sections?.get(key)??(priority.includes(key)||
      ['PROJECT','SEQUENCE','DURATION','STORAGE','TIMING','COMPOSITION','TEXT','COLOR GRADE'].includes(key)||
      (workspacePreset==='Audio'&&key==='AUDIO MIX'));
    if(group.parentNode!==host||group.nextElementSibling!==next)host.insertBefore(group,next);
    next=group;
  }
}

function groupInspector(html,context,bind,refresh=false,viewRecorded=false){
  const host=$('inspectorContent');
  if(renderedInspector?.context.project!==context.project){
    renderedInspector=null;
    inspectorDrafts.clear();
    inspectorViews.clear();
  }
  const name=workspacePreset+'/'+context.tab;
  const liveFocus=inspectorFocus(host);
  const before=renderedInspector;
  const changingView=before?.name!==name;
  const cursorMoved=before?.keySelection && before.keySelection.at!==playhead;
  const sameMarkup=!refresh&&!cursorMoved&&before?.html===html&&Object.keys(context).every(key=>before.context[key]===context[key]);
  if(sameMarkup&&!changingView)return;
  if(!viewRecorded)rememberInspectorView();
  const clipDraft=inspectorDrafts.get('clip');
  if(clipDraft?.keySelection && (clipDraft.clip!==context.clip||clipDraft.key!==context.selection))
    inspectorDrafts.delete('clip');
  const saved=inspectorViews.get(name);
  if(sameMarkup){
    orderInspectorGroups(host,before.groups,saved?.sections);
    before.name=name;
  }else{
    mountInspector(host,html,context,bind,name,saved);
  }
  for(const [key,detail] of inspectorDisclosures(host)){
    const open=saved?.disclosures.get(key);
    if(open!==undefined&&open!==detail.open)detail.open=open;
  }
  // Preserve focus through an in-place refresh. Workspace commands keep keyboard
  // focus on their trigger, while a programmatic return can restore an editor field.
  if(liveFocus&&before?.context.key===context.key)restoreInspectorFocus(host,liveFocus);
  else if(changingView&&document.activeElement===document.body&&saved?.key===context.key)restoreInspectorFocus(host,saved.focus);
  host.scrollTop=saved?.key===context.key?saved.scroll:0;
}

function mountInspector(host,html,context,bind,name,saved){
  const template=document.createElement('template');
  template.innerHTML=html;
  const content=document.createDocumentFragment();
  const groups=[];
  let group;
  for(const node of [...template.content.childNodes]){
    if(node.classList?.contains('section-label')){
      const key=node.textContent.trim();
      group=document.createElement('details');
      group.className='inspector-group';
      group.dataset.section=key;
      const summary=document.createElement('summary');
      summary.textContent=node.dataset.title||key[0]+key.slice(1).toLowerCase();
      group.append(summary);
      groups.push(group);
    }else (group||content).append(node);
  }
  orderInspectorGroups(content,groups,saved?.sections);
  host.replaceChildren(content);
  bind();
  const baseline=new Map();
  const cached=inspectorDrafts.get(context.tab);
  const draft=cached?.key===context.key?cached:null;
  if(cached&&!draft)inspectorDrafts.delete(context.tab);
  const sameCurve=draft?.clip===context.clip&&draft?.animation===context.animation;
  const list=$('curveKeyList'),selection=draft?.keySelection;
  const samePosition=list&&sameCurve&&selection?.at===playhead;
  // A dropdown may explicitly select New key or an off-grid key even though
  // seeking to its position lands on a sequence frame.
  if(samePosition&&list.value!==selection.index){
    list.value=selection.index;
    const key=list.value===''?null:context.clip.keys[animationProperty][Number(list.value)];
    loadAnimationKeyFields(context.clip,key);
  }
  const sameKey=!list || (selection?.index===list.value && (list.value!==''||samePosition));
  for(const [key,field] of inspectorFields(host)){
    const original=inspectorFieldValue(field),entry=draft?.fields.get(key);
    baseline.set(key,original);
    if((!key.startsWith('curve')||(sameCurve&&sameKey))&&entry?.original===original&&!field.disabled&&!field.readOnly){
      if(field.type==='checkbox')field.checked=entry.value;
      else field.value=entry.value;
      if(entry.selection)field.setSelectionRange(...entry.selection);
    }
  }
  const aspect=$('sequenceAspect');
  if(aspect)$('sequenceCustom').hidden=aspect.value!=='custom';
  const curveMode=$('curveMode');
  if(curveMode){
    $('curveHandlesRow').hidden=curveMode.value!=='bezier';
    $('keySet').textContent=$('curveKeyList').value===''?'Add key':'Update key';
  }
  renderedInspector={name,context,html,baseline,groups,keySelection:inspectorKeySelection()};
}

function setupWorkspace(saved, shortcutOverrides) {
  const prefs={preset:'Edit',media:true,inspector:true,...saved};
  if(!workspaceNames.includes(prefs.preset))prefs.preset='Edit';
  const persist=()=>saveEditorPreference({workspace:{...prefs}});
  const grid=document.querySelector('.workspace');
  const bar=$('menuBar');
  const popup=document.createElement('div');
  popup.id='commandMenu';popup.setAttribute('role','menu');popup.dataset.editorPopover='';popup.hidden=true;
  document.body.append(popup);
  const title=(tag,label)=>{const node=document.createElement(tag);node.textContent=label;return node;};
  const quick=(host,id,label)=>{
    const b=title('button',label);b.type='button';b.id=id;b.className='menu-trigger';host.append(b);return b;
  };
  const add=quick(document.querySelector('.timeline-track-tools'),'quickTrack','+ Track');
  const monitor=quick(document.querySelector('.monitor-controls'),'monitorSettings','');
  monitor.innerHTML=svg('settings')+'<span>Options</span>';
  monitor.querySelector('svg').setAttribute('aria-hidden','true');
  monitor.setAttribute('aria-label','Monitor options');
  monitor.title='Monitor options';
  const preset=$('workspacePreset');
  const workspaceButtons=[...document.querySelectorAll('[data-workspace-preset]')];
  const presetTools=document.createElement('div');presetTools.className='preset-tools';
  document.querySelector('.viewer-panel .panel-heading').after(presetTools);
  const scopeLabel=title('label','Scopes ');const scopeShortcut=document.createElement('select');
  scopeShortcut.setAttribute('aria-label','Color workspace scope');
  for(const o of $('scopeChoice').options)scopeShortcut.add(new Option(o.text,o.value));
  scopeShortcut.value=$('scopeChoice').value;
  scopeLabel.append(scopeShortcut);presetTools.append(scopeLabel);
  const gradeShortcut=quick(presetTools,'colorWorkspaceGrade','Color grade…');
  gradeShortcut.onclick=gradeDialog;
  scopeShortcut.onchange=()=>{$('scopeChoice').value=scopeShortcut.value;$('scopeChoice').dispatchEvent(new Event('change'));};
  $('scopeChoice').addEventListener('change',()=>scopeShortcut.value=$('scopeChoice').value);
  const delivery=quick(presetTools,'deliveryWorkspace','Delivery settings and job progress…');
  delivery.onclick=()=>$('exportBtn').click();
  const liveSelectors=new Set(['playbackEngine','previewSource','snapGrid','timelineFollow']);
  const clip=()=>sel(), ids=()=>editingIds();
  const asset=()=>previousArea==='library'&&librarySelection.size?
    (librarySelection.size===1?assetById([...librarySelection][0]):null):assetById(clip()?.clip.assetId);
  const needsClip=()=>ids().length?'':'Select a timeline clip';
  const editable=()=>needsClip()||(state.tracks.some(t=>t.clips.some(c=>ids().includes(c.id)&&(c.locked||t.locked)))?'Unlock selected clips and tracks':'');
  const desktop=()=>state.desktop?'':'Open the Windows desktop editor';
  const single=()=>ids().length===1?'':'Select one timeline clip';
  const sourceReason=()=>asset()&&!asset().missing?'':'Select one available source';
  let anchor=null,previousArea='timeline';
  document.addEventListener('focusin',e=>{const area=e.target.closest('[data-edit-area]');if(area)previousArea=area.dataset.editArea;});
  function applyLayout(){
    workspacePreset=prefs.preset;document.body.dataset.workspace=prefs.preset;preset.value=prefs.preset;
    for(const button of workspaceButtons){
      if(button.dataset.workspacePreset===prefs.preset)button.setAttribute('aria-current','true');
      else button.removeAttribute('aria-current');
    }
    grid.classList.toggle('media-closed',!prefs.media);grid.classList.toggle('inspector-closed',!prefs.inspector);
    grid.style.setProperty('--library-width',prefs.libraryWidth?prefs.libraryWidth+'px':'');
    grid.style.setProperty('--inspector-width',prefs.inspectorWidth?prefs.inspectorWidth+'px':'');
    $('timelinePane').style.setProperty('--timeline-height',prefs.timelineHeight?prefs.timelineHeight+'px':prefs.preset==='Audio'?'46vh':'var(--default-timeline-height)');
    // The viewer's ResizeObserver sizes the monitor once the new layout is in place.
    nativeState.geometryDirty=true;
  }
  const workspaceTabs=new Map([['Color','clip'],['Audio','project']]);
  function choose(name){
    rememberInspectorView();
    workspaceTabs.set(workspacePreset,insTab);
    Object.assign(prefs,{preset:name,media:name==='Edit',inspector:name!=='Export'});
    applyLayout();persist();
    if(name==='Export')$('exportBtn').click();
    else if(state){
      insTab=workspaceTabs.get(name)||'clip';
      syncInspectorTabs();
      renderInspector(false,true);
    }
  }
  preset.onchange=()=>choose(preset.value);
  for(const [index,button] of workspaceButtons.entries()){
    button.onclick=()=>choose(button.dataset.workspacePreset);
    button.onkeydown=e=>{
      const delta={ArrowLeft:-1,ArrowRight:1}[e.key];
      if(!delta&&!['Home','End'].includes(e.key))return;
      e.preventDefault();
      const last=workspaceButtons.length-1;
      const next=e.key==='Home'?0:e.key==='End'?last:(index+delta+workspaceButtons.length)%workspaceButtons.length;
      workspaceButtons[next].focus();
    };
  }
  function resetLayout(){
    delete prefs.libraryWidth;
    delete prefs.inspectorWidth;
    delete prefs.timelineHeight;
    choose('Edit');
  }
  function inspect(section){
    prefs.inspector=true;applyLayout();persist();
    document.querySelector('[data-tab="clip"]').click();
    const groups=[...document.querySelectorAll('.inspector-group')];
    const target=groups.find(n=>n.dataset.section===section.toUpperCase());
    if(section==='timing'&&sel()?.clip.textLayout){
      const field=$('graphicFirst');
      if(field){field.closest('.inspector-group').open=true;field.focus();}
    }
    else if(target){target.open=true;target.firstChild.focus();}
    else document.querySelector('[data-tab="clip"]').focus();
  }
  document.addEventListener('vlogcraft:clip-inspector',()=>{
    if(!prefs.inspector){prefs.inspector=true;applyLayout();persist();}
    if(insTab!=='clip')document.querySelector('[data-tab="clip"]').click();
  });
  const action=(key,label,run,why)=>({key,label,run,why});
  const click=(id,label,why)=>action(id,label,()=>$(id).click(),why);
  const native=(id,label,why)=>({id,key:id,label,run:()=>$(id).click(),why});
  const desk=(op,label)=>action('project-'+op,label,()=>document.querySelector('#projectSwitcher [data-command="'+op+'"]').click(),desktop);
  const choice=(id,label)=>({id,label,select:true});
  const show=(key,label)=>action('toggle-'+key,label,()=>{prefs[key]=!prefs[key];applyLayout();persist();});
  const placement=label=>action(label.startsWith('Overwrite')?'sourceOverwrite':'sourceInsert',label,()=>{sourceMonitor(asset());if($('sourcePlacement'))$('sourcePlacement').value=label.startsWith('Overwrite')?'overwrite':'insert';},sourceReason);
  const clearSelection=()=>{librarySelection.clear();syncLibrarySelection();select(null);};
  const monitorItems=[choice('playbackEngine','Playback engine'),native('referenceButton','Reference frame (original media)'),choice('previewSource','Preview media'),choice('scopeChoice','Paused scopes')];
  const tracks=[native('addVideoTrack','Add video track'),native('addAudioTrack','Add audio track'),native('addTitle','Insert title',titleTrackReason),
    action('addLowerThird','Insert lower third',()=>void addTitle('lower'),titleTrackReason),
    action('addCaption','Add caption at playhead',()=>void addCaption(),addCaptionReason)];
  const menus={
    File:[desk('new','New project…'),desk('open','Open project…'),action('save','Save project',()=>flushSave()),desk('save-as','Save as…'),
      click('projectMenu','Project switcher…',desktop),click('linkBtn','Import media…'),click('dropBtn','Import a copy…'),click('exportBtn','Export…')],
    Edit:[click('undoBtn','Undo',()=>undoStack.length?'':'No edits to undo'),click('redoBtn','Redo',()=>redoStack.length?'':'No edits to redo'),
      click('splitBtn','Split at playhead',editable),native('duplicateBtn','Duplicate clips',editable),
      action('copyClips','Copy clips',()=>copyTimelineClips(),()=>clipboardReason('copy')),
      action('cutClips','Cut clips',()=>cutTimelineClips(),()=>clipboardReason('cut')),
      action('pasteClips','Paste clips',()=>pasteTimelineClips(),()=>clipboardReason('paste')),
      action('deleteSelection','Delete selection',()=>previousArea==='library'?changeLibrarySelection():removeSelected(),()=>previousArea==='library'?($('libraryRemove').disabled||$('showRemovedMedia').checked?'Select available library items':''):editable()),
      action('rippleDelete','Ripple delete',rippleDelete,editable),placement('Insert from source…'),action('deselectAll','Deselect all',clearSelection),native('editCommands','Advanced timeline edits…',needsClip)],
    Timeline:[click('snapBtn','Toggle snapping'),choice('snapGrid','Snap interval'),click('autoAppendMedia','Toggle append / insert'),
      placement('Insert from source…'),placement('Overwrite from source…'),...tracks,choice('timelineFollow','Follow playhead'),
      click('playBtn','Play / pause'),click('jumpStart','Go to start'),click('stepBack','Previous frame'),click('stepForward','Next frame'),
      action('addMarker','Add timeline marker',()=>addTimelineMarker()),action('previousMarker','Previous marker',()=>previousTimelineMarker()),
      action('nextMarker','Next marker',()=>nextTimelineMarker()),action('markerList','Timeline markers…',()=>openTimelineMarkers()),
      action('captionList','Caption list…',openCaptionList),
      action('captionPrevious','Previous caption',()=>navigateCaption(-1),()=>captionNavigationReason(-1)),
      action('captionNext','Next caption',()=>navigateCaption(1),()=>captionNavigationReason(1)),
      action('captionLaneStyle','Caption lane style…',openCaptionStyle,captionStyleReason),
      action('captionImport','Import subtitles…',()=>void importCaptions(),()=>subtitleFileReason()),
      action('captionExportSrt','Export SRT sidecar…',()=>void exportCaptions('srt'),()=>subtitleFileReason(true)),
      action('captionExportVtt','Export WebVTT sidecar…',()=>void exportCaptions('vtt'),()=>subtitleFileReason(true))],
    Clip:[action('clipProperties','Clip properties',()=>inspect('timing'),single),action('sourceMonitor','Source monitor…',()=>sourceMonitor(asset()),sourceReason),
      action('clipTiming','Trim and source timing',()=>inspect('timing'),single),native('motionPresetsBtn','Motion presets…'),native('boundaryBtn','Transitions…'),
      action('clipTransform','Transform and effects',()=>inspect('composition'),()=>single()||(clip()?.track.type==='video'?'':'Select a picture clip')),
      action('clipGrade','Color grade…',gradeDialog,gradeOpenReason),
      action('clipCopyGrade','Copy color grade',copyColorGrade,()=>gradeClipboardReason('copy')),
      action('clipPasteGrade','Paste color grade',pasteColorGrade,()=>gradeClipboardReason('paste')),
      action('clipAudio','Audio adjustments',()=>inspect('audio mix'),()=>single()||(clip()?.clip.kind==='audio'||assetById(clip()?.clip.assetId)?.hasAudio?'':'Select a clip with audio'))],
    View:[...workspaceNames.map(name=>action('layout'+name,name+' workspace',()=>choose(name))),
      show('media','Toggle Media Library'),show('inspector','Toggle Inspector'),action('resetLayout','Reset workspace layout',resetLayout),...monitorItems,
      click('zoomIn','Zoom timeline in'),click('zoomOut','Zoom timeline out')],
    Tools:[native('aiBtn','AI Director…'),native('performanceBtn','Local performance diagnostics…'),action('storage','Project storage…',openProjectStorage)],
    Help:[native('helpBtn','Editing guide, shortcuts and about…'),action('configureKeys','Keyboard shortcuts…',()=>shortcuts.open()),
      action('maintenance','Updates and uninstall…',()=>openMaintenanceDialog())],
    Tracks:tracks,Monitor:monitorItems
  };
  const clearLibrary=action('clearLibrary','Clear Media Library selection',()=>{librarySelection.clear();syncLibrarySelection();});
  const removeLibrary=action('removeLibrary','Remove selected library items',changeLibrarySelection,
    ()=>$('showRemovedMedia').checked||$('libraryRemove').disabled?'Select available library items':'');
  const commands=new Map(Object.values(menus).flat().filter(item=>item.key).map(item=>[item.key,item]));
  commands.set(clearLibrary.key,clearLibrary);
  commands.set(removeLibrary.key,removeLibrary);
  const shortcuts=setupEditorShortcuts([...commands.values()],shortcutOverrides);
  // Keep the original element (including handlers and drag data) when relocating a control.
  const parking=document.createElement('div');parking.hidden=true;document.body.append(parking);
  for(const item of Object.values(menus).flat())if(item.id&&!liveSelectors.has(item.id))parking.append($(item.id));
  parking.append($('deleteBtn'));
  function close(restore=true){
    if(!anchor)return;
    const origin=anchor;
    for(const control of popup.querySelectorAll('[data-menu-original]'))parking.append(control);
    popup.hidden=true;popup.replaceChildren();origin.setAttribute('aria-expanded','false');anchor=null;
    if(restore)origin.focus();
  }
  function place(){
    if(!anchor)return;
    const r=anchor.getBoundingClientRect(),w=popup.offsetWidth;
    popup.style.left=Math.max(4,Math.min(innerWidth-w-4,r.left))+'px';
    const top=r.bottom+4,below=innerHeight-top,above=r.top-4;
    popup.style.maxHeight=Math.max(60,Math.max(below,above)-6)+'px';
    popup.style.top=(below>=popup.offsetHeight||below>=above?top:Math.max(4,r.top-popup.offsetHeight-4))+'px';
  }
  const focusableCommands=()=>[...popup.querySelectorAll('button:not([disabled]):not([hidden]),select:not([disabled]):not([hidden])')];
  function open(button,name,focusLast=false){
    if(anchor===button){close();return;}
    close(false);anchor=button;popup.hidden=false;popup.setAttribute('aria-label',name);
    button.setAttribute('aria-expanded','true');
    for(const entry of menus[name]){
      const original=entry.id&&$(entry.id);
      const mirror=original&&liveSelectors.has(entry.id);
      const node=mirror?original.cloneNode(true):original||title('button',entry.label);
      if(mirror){
        node.removeAttribute('id');node.value=original.value;
        node.onchange=()=>{original.value=node.value;original.dispatchEvent(new Event('change'));close();};
      }else if(original)node.dataset.menuOriginal='';
      if(entry.select){
        const label=title('label',entry.label);label.className='menu-option';label.append(node);popup.append(label);
      }else{
        node.textContent=entry.label;node.setAttribute('role','menuitem');node.tabIndex=-1;
        node.setAttribute('aria-label',entry.label);
        const reason=entry.why?.()||'';
        node.setAttribute('aria-disabled',String(!!reason));
        if(reason)node.setAttribute('aria-description',reason);else node.removeAttribute('aria-description');
        const keys=shortcuts.label(entry.key);
        node.title=reason||[entry.label,keys].filter(Boolean).join(' · ');
        if(keys){const hint=title('kbd',keys);hint.setAttribute('aria-hidden','true');node.append(hint);}
        if(reason){const hint=title('small',reason);node.append(hint);}
        if(!entry.id)node.onclick=entry.run;
        popup.append(node);
      }
    }
    place();
    const items=focusableCommands();
    items[focusLast?items.length-1:0]?.focus();
  }
  popup.addEventListener('click',e=>{
    const b=e.target.closest('button');if(!b)return;
    if(b.getAttribute('aria-disabled')==='true'){e.preventDefault();e.stopImmediatePropagation();return;}
    // Restore focus before invoking a command which may move it into a dialog.
    const origin=anchor;origin?.focus();
    queueMicrotask(()=>{if(anchor===origin)close(false);});
  },true);
  const main=[];
  function trigger(b,name){
    b.setAttribute('aria-haspopup','menu');b.setAttribute('aria-expanded','false');b.setAttribute('aria-controls','commandMenu');
    b.onclick=()=>open(b,name);
    b.onkeydown=e=>{
      if(e.key==='ArrowDown'||e.key==='ArrowUp'){
        e.preventDefault();
        if(anchor!==b)open(b,name,e.key==='ArrowUp');
        return;
      }
      if(!main.includes(b)||!['ArrowLeft','ArrowRight','Home','End'].includes(e.key))return;
      e.preventDefault();
      const next=e.key==='Home'?0:e.key==='End'?main.length-1:
        (main.indexOf(b)+(e.key==='ArrowLeft'?-1:1)+main.length)%main.length;
      main[next].focus();
    };
  }
  for(const name of ['File','Edit','Timeline','Clip','View','Tools','Help']){
    const b=quick(bar,'menu'+name,name);b.setAttribute('role','menuitem');
    b.tabIndex=main.length?-1:0;
    b.onfocus=()=>{for(const menu of main)menu.tabIndex=menu===b?0:-1;};
    main.push(b);trigger(b,name);
  }
  trigger(add,'Tracks');trigger(monitor,'Monitor');
  popup.addEventListener('change',e=>{if(e.target.matches('select'))close();});
  popup.onkeydown=e=>{
    if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();return;}
    if(e.key==='Tab'){close();return;}
    if(e.target.tagName==='SELECT')return;
    const items=focusableCommands();
    if(!items.length)return;
    if(['ArrowDown','ArrowUp','Home','End'].includes(e.key)){
      e.preventDefault();items[e.key==='Home'?0:e.key==='End'?items.length-1:(items.indexOf(e.target)+(e.key==='ArrowUp'?-1:1)+items.length)%items.length].focus();
    }else if(main.includes(anchor)&&['ArrowLeft','ArrowRight'].includes(e.key)){
      e.preventDefault();const next=main[(main.indexOf(anchor)+(e.key==='ArrowLeft'?-1:1)+main.length)%main.length];open(next,next.textContent);
    }
  };
  document.addEventListener('pointerdown',e=>{if(anchor&&!popup.contains(e.target)&&!e.target.closest('.menu-trigger'))close(false);});
  window.addEventListener('resize',place);
  function handle(grip,property,panel,vertical=false){
    const size=()=>vertical?panel.offsetHeight:panel.offsetWidth;
    const narrow=matchMedia('(max-width: 850px)');
    const min=()=>vertical?139:narrow.matches?143:160;
    const max=()=>Math.max(min(),vertical?innerHeight-260:Math.min(550,innerWidth*(narrow.matches ? .29 : .34)));
    const set=n=>{
      const value=Math.round(clamp(n,min(),max()));
      if(prefs[property]===value)return;
      prefs[property]=value;
      const target=vertical?panel:grid;
      target.style.setProperty(vertical?'--timeline-height':'--inspector-width',value+'px');
      nativeState.geometryDirty=true;
    };
    const status=()=>{
      const value=size(),minimum=min();
      if(value<minimum)return;
      for(const [name,next] of [['aria-valuenow',value],['aria-valuemin',minimum],['aria-valuemax',Math.floor(max())]]){
        if(grip.getAttribute(name)!==String(next))grip.setAttribute(name,next);
      }
    };
    new ResizeObserver(status).observe(panel);
    grip.onkeydown=e=>{
      const delta=vertical?{ArrowUp:10,ArrowDown:-10}:{ArrowLeft:10,ArrowRight:-10};
      if(!(e.key in delta)&&!['Home','End'].includes(e.key))return;
      e.preventDefault();set(e.key==='End'?max():e.key==='Home'?min():size()+delta[e.key]*(e.shiftKey?4:1));persist();
    };
    grip.onpointerdown=e=>{
      if(e.button!==0)return;
      e.preventDefault();grip.focus();grip.setPointerCapture(e.pointerId);
      const origin=vertical?e.clientY:e.clientX,initial=size();
      const previous=prefs[property];
      let pending=null,frame=null;
      grip.onpointermove=m=>{
        pending=initial+origin-(vertical?m.clientY:m.clientX);
        if(frame===null)frame=requestAnimationFrame(()=>{
          frame=null;set(pending);pending=null;
        });
      };
      const finish=event=>{
        grip.onpointermove=grip.onpointerup=grip.onpointercancel=grip.onlostpointercapture=null;
        if(frame!==null)cancelAnimationFrame(frame);
        if(event.type==='pointercancel'){
          if(prefs[property]!==previous){prefs[property]=previous;applyLayout();}
        }else{
          if(pending!==null)set(pending);
          persist();
        }
      };
      grip.onpointerup=grip.onpointercancel=grip.onlostpointercapture=finish;
    };
  }
  handle($('panelResize'),'timelineHeight',$('timelinePane'),true);
  handle($('inspectorResize'),'inspectorWidth',$('inspectorPane'));
  const library=$('libraryResize');
  const remember=()=>{prefs.libraryWidth=$('mediaLibrary').offsetWidth;persist();};
  library.addEventListener('pointerup',remember);
  library.addEventListener('keyup',e=>{if(['Home','End','ArrowLeft','ArrowRight'].includes(e.key))remember();});
  applyLayout();
  if(workspaceTabs.has(workspacePreset)){
    insTab=workspaceTabs.get(workspacePreset);
    syncInspectorTabs();
    renderInspector();
  }
}
