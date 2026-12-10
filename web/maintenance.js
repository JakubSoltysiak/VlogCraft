/* Optional Windows maintenance stays outside the project command and save model. */
function maintenanceHasDraft(){
  rememberInspectorView();
  return [...inspectorDrafts.values()].some(draft=>draft.fields.size) ||
    !!retainedManagedDraft || !!activeGradeDialog?.open;
}

function openMaintenanceDialog(){
  const dialog=$('maintenanceDialog');
  if(!dialog.open)dialog.dispatchEvent(new Event('maintenanceopen'));
}

async function maintenanceCheckpoint(){
  await saveInFlight;
  if(modified>persisted)await flushSave();
  recoveryCheckpoint(true);
  const expected=recoverySequence;
  await recoverySettled();
  if(recoveryAckSequence<expected)throw Error('Recovery checkpoint is not durable.');
}

(()=>{
  const dialog=document.getElementById('maintenanceDialog');
  const el=id=>dialog.querySelector('#'+id);
  const status=el('maintenanceStatus');
  const installed=el('maintenanceInstalled');
  const release=el('maintenanceRelease');
  const progress=el('maintenanceProgress');
  const actions=new Map([...dialog.querySelectorAll('[data-maintenance]')].map(button=>[button.dataset.maintenance,button]));
  const confirmation=el('maintenanceConfirmation');
  const submit=el('maintenanceConfirm');
  const back=el('maintenanceBack');
  let latest=null,timer,operation,waiting=false,openedFromHelp=false;
  const busyStates=new Set(['checking','downloading','verifying','cancelling','closing']);
  const label=identity=>identity.build ?
    `${identity.version} · build ${identity.build} · ${identity.commit.slice(0,12)}` : identity.version;

  function show(report){
    latest=report;
    const active=busyStates.has(report.state);
    el('maintenanceProduct').textContent=report.name;
    el('maintenanceChannel').textContent=report.channel.replace(/^./, c=>c.toUpperCase())+' channel';
    installed.textContent=label(report);
    installed.title=report.commit||'';
    status.textContent=report.message||(!report.available ?
      'Install this channel with VlogCraft Setup to use Windows maintenance.' :
      !report.updateConfigured ? 'This build has no configured update publisher.' :
      'Update checks and downloads connect to the configured publisher only when requested.');
    const proposed=report.release.build>0;
    release.hidden=!proposed;
    if(proposed){
      el('maintenanceVersion').textContent=label(report.release);
      el('maintenanceVersion').title=report.release.commit;
      el('maintenanceNotes').textContent=report.release.notes;
      el('maintenanceNotes').hidden=!report.release.notes;
    }
    progress.hidden=!['downloading','verifying'].includes(report.state);
    if(!progress.hidden){
      progress.max=report.total;
      progress.value=report.downloaded;
    }
    actions.get('check').hidden=!report.updateConfigured||active||proposed;
    actions.get('download').hidden=!(proposed&&!active&&['review','error','offline'].includes(report.state));
    actions.get('download').textContent=['error','offline'].includes(report.state)?'Retry download':'Download update';
    actions.get('update').hidden=!(proposed&&(report.state==='ready'||(report.state==='error'&&report.staged)));
    if(report.staged)actions.get('download').hidden=true;
    actions.get('cancel').hidden=!['checking','downloading','verifying','ready','review','cancelling'].includes(report.state);
    actions.get('cancel').disabled=report.state==='cancelling';
    actions.get('uninstall').hidden=!report.available||active;
    el('maintenanceClose').disabled=report.state==='closing';
    clearTimeout(timer);
    if(dialog.open&&active)timer=setTimeout(()=>void call('status'),250);
  }

  async function call(action,discard=false){
    if(waiting)return;
    waiting=true;
    try{
      const bridge=window.pywebview?.api?.maintenance;
      const result=bridge?await bridge(action,discard):{
        name:'VlogCraft Studio',channel:'daily',version:document.querySelector('[data-app-version]').textContent,
        release:{},state:'idle',available:false
      };
      if(result.error)throw Error(result.error);
      show(result);
    }catch(error){
      status.textContent=error.message;
    }finally{
      waiting=false;
    }
  }

  function hideConfirmation(){
    confirmation.hidden=true;
    el('maintenanceActions').hidden=false;
    if(operation)actions.get(operation).focus();
    operation=null;
  }

  function confirm(action){
    operation=action;
    const draft=maintenanceHasDraft();
    el('maintenanceDraft').hidden=!draft;
    el('maintenanceConfirmationTitle').textContent=action==='uninstall'?
      'Uninstall '+latest.name+'?':'Restart and update '+latest.name+'?';
    el('maintenanceConfirmationBody').textContent=action==='uninstall'?
      'Setup removes this installation and its shortcuts. Your projects, media, recovery data, preferences, profiles and presets are kept.' :
      'Studio saves the project and closes this window. Setup installs the verified build and reopens your project.';
    submit.textContent=draft?'Discard draft and continue':action==='uninstall'?'Continue to uninstall':'Restart and update';
    confirmation.hidden=false;
    el('maintenanceActions').hidden=true;
    back.focus();
  }

  for(const [action,button] of actions){
    button.onclick=()=>['update','uninstall'].includes(action)?confirm(action):void call(action);
  }
  back.onclick=hideConfirmation;
  submit.onclick=()=>{
    const action=operation,discard=!el('maintenanceDraft').hidden;
    hideConfirmation();
    void call(action,discard);
  };
  dialog.addEventListener('cancel',event=>{
    if(!confirmation.hidden){
      event.preventDefault();
      hideConfirmation();
    }else if(latest?.state==='closing')event.preventDefault();
  });
  dialog.addEventListener('close',()=>{
    clearTimeout(timer);
    hideConfirmation();
    if(openedFromHelp){
      openModal('helpModal');
      $('openMaintenance').focus();
    }else $('menuHelp')?.focus();
  });
  dialog.addEventListener('maintenanceopen',()=>{
    openedFromHelp=!$('helpModal').hidden;
    if(openedFromHelp)closeModal('helpModal');
    dialog.showModal();
    void call('status');
  });
  $('openMaintenance').onclick=openMaintenanceDialog;
})();
