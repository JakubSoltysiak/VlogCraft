/* One desktop window owns one project and its running jobs. */
function setupProjectSwitcher() {
  const button = $('projectMenu');
  const panel = $('projectSwitcher');
  const list = $('recentProjectList');
  const search = $('projectSearch');
  let catalog = null, showAll = false, busy = false, restorePreview = false;
  const desktop = (action, extra={}) => request('desktop','POST',{action,...extra});

  function close(restore=true) {
    panel.hidden = true;
    button.setAttribute('aria-expanded','false');
    if(restore)button.focus();
  }
  function control(label, text, action, key) {
    const node = document.createElement('button');
    node.type = 'button';
    node.textContent = text;
    node.setAttribute('aria-label',label);
    node.title = label;
    node.dataset.command = action;
    if(key)node.dataset.id = key;
    return node;
  }
  function rows() {
    const term=search.value.trim().toLocaleLowerCase();
    const matches=catalog.entries.filter(e=>(e.name+' '+e.path).toLocaleLowerCase().includes(term));
    const ordered=[...matches.filter(e=>e.pinned),...matches.filter(e=>!e.pinned)];
    list.replaceChildren();
    for(const entry of (showAll||term?ordered:ordered.slice(0,5))) {
      const row=document.createElement('div');row.className='project-row';
      const open=control((entry.missing?'Locate ':'Open ')+entry.name,'',entry.missing?'locate':'recent',entry.id);
      open.className='project-location';
      const name=document.createElement('strong');name.textContent=entry.name;
      const path=document.createElement('small');path.textContent=entry.path;path.title=entry.path;
      open.append(name,path);
      if(entry.missing){const flag=document.createElement('span');flag.textContent='Missing · Locate…';flag.className='missing-project';open.append(flag);}
      const pin=control((entry.pinned?'Unpin ':'Pin ')+entry.name,entry.pinned?'Unpin':'Pin',entry.pinned?'unpin':'pin',entry.id);
      const remove=control('Remove '+entry.name+' from recent projects','','remove',entry.id);
      remove.innerHTML=svg('close');
      row.append(open,pin,remove);
      list.append(row);
    }
    if(!list.children.length){const label=document.createElement('p');label.textContent=term?'No matching projects':'No recent projects';list.append(label);}
    $('showAllProjects').textContent=showAll?'Show fewer projects':'Show all projects…';
    $('clearProjects').disabled=!catalog.entries.length;
    search.hidden=!showAll && catalog.entries.length<6 && !term;
  }
  function display(data) {
    catalog=data;
    $('currentProjectName').textContent=data.current.name;
    $('currentProjectPath').textContent=data.current.path;
    button.textContent=data.current.name+' ▾';button.title=data.current.path;
    button.setAttribute('aria-label','Project switcher, current project: '+data.current.name);
    rows();
  }
  async function open() {
    if(busy)return;
    if(!panel.hidden){close();return;}
    try {
      display(await desktop('projects'));showAll=false;search.value='';rows();
      panel.hidden=false;button.setAttribute('aria-expanded','true');
      panel.querySelector('button').focus();
    } catch(error){toast(error.message,true);}
  }
  async function decision() {
    const dialog=$('switchUnsaved');
    dialog.returnValue='cancel';dialog.showModal();
    return new Promise(resolve=>dialog.addEventListener('close',()=>resolve(dialog.returnValue),{once:true}));
  }
  function resumePreview(){
    if(!restorePreview)return;
    restorePreview=false;
    syncPreview(true);
  }
  async function switchTo(operation,id) {
    if(busy)return;
    busy=true;close(false);clearTimeout(saveTimer);saveTimer=null;
    let opened=false;
    try{
      // A save which was already sent remains acknowledged before a decision.
      await saveInFlight.catch(()=>{});
      const prepared=await desktop('prepare-project',{operation,id});
      if(!prepared.ticket)return;
      let choice='saved';
      if(modified>persisted){
        choice=await decision();
        if(choice==='cancel')return;
        if(choice==='save')await flushSave();
      }
      const result=await desktop('open-prepared',{ticket:prepared.ticket});
      opened=!!result.opened;
      if(opened){
        if(isPlaying||pendingPlayback||nativeState.pendingPlay)stopPlayback();
        const preparing=renderedLoading||renderedPrefetch;
        const nativeOwned=nativeState.prepared||nativeState.busy;
        if(preparing)invalidateRendered();
        if(nativeOwned)void nativeStop();
        if(preparing||nativeOwned)setProgramStatus('paused','Preview paused');
        releaseReference();
        restorePreview=true;
        invalidateTimelineClipboard();invalidateGradeSession();
      }
      if(opened && choice==='discard'){
        const published=await request('state');
        state=published;undoStack=acknowledgedUndo.slice();redoStack=acknowledgedRedo.slice();
        selectedId=null;multiple.clear();rebuildIndex();playhead=Math.min(playhead,duration());
        redraw();recoveryCheckpoint(true);await flushSave();
      }
    }catch(error){toast(error.message,true);}
    finally{
      busy=false;
      if(modified>persisted&&!saveTimer)saveTimer=setTimeout(()=>void flushSave(),600);
      if(!opened)button.focus();
      else if(document.hasFocus())resumePreview();
    }
  }
  button.hidden=false;button.textContent=state.name+' ▾';
  button.onclick=open;
  button.onkeydown=e=>{if(e.key==='ArrowDown'){e.preventDefault();if(panel.hidden)void open();}};
  search.oninput=rows;
  panel.onclick=async e=>{
    const target=e.target.closest('button[data-command]');if(!target)return;
    const {command,id}=target.dataset;
    if(command==='all'){showAll=!showAll;rows();if(showAll)search.focus();return;}
    if(['new','open','save-as','recent','locate'].includes(command)){await switchTo(command,id);return;}
    if(command==='clear'&&!await askEditor({title:'Clear recent projects?',message:'This clears the recent list and its pins. Your project files stay on disk.',action:'Clear list',danger:true,restore:target}))return;
    try{display(await desktop(command,{id}));(Array.from(list.querySelectorAll('button')).find(b=>b.dataset.id===id)||$('showAllProjects')).focus();}
    catch(error){toast(error.message,true);}
  };
  panel.onkeydown=e=>{
    if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();return;}
    if(!['ArrowDown','ArrowUp','Home','End'].includes(e.key)||(e.target===search&&['Home','End'].includes(e.key)))return;
    const items=Array.from(panel.querySelectorAll('button:not(:disabled),input')).filter(n=>!n.hidden);
    const index=items.indexOf(document.activeElement);
    const next=e.key==='Home'?0:e.key==='End'?items.length-1:(index+(e.key==='ArrowUp'?-1:1)+items.length)%items.length;
    e.preventDefault();items[next]?.focus();
  };
  document.addEventListener('pointerdown',e=>{if(!activeDecision&&!panel.hidden&&!panel.contains(e.target)&&!button.contains(e.target))close(false);});
  document.addEventListener('focusin',e=>{if(!activeDecision&&!panel.hidden&&!panel.contains(e.target)&&e.target!==button)close(false);});
  window.addEventListener('focus',resumePreview);
  void desktop('projects').then(display).catch(error=>toast(error.message,true));
}

