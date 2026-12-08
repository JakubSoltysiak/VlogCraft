// The workspace supplies the commands themselves. Preferences only replace their bindings.
const EditorShortcuts = (() => {
  const defaults = {
    save:['Ctrl+S'], undoBtn:['Ctrl+Z'], redoBtn:['Ctrl+Y','Ctrl+Shift+Z'],
    duplicateBtn:['Ctrl+D'], splitBtn:['S'], playBtn:['Space'], stepBack:['ArrowLeft'],
    stepForward:['ArrowRight'], deleteSelection:['Delete','Backspace'],
    rippleDelete:['Shift+Delete','Shift+Backspace'], removeLibrary:['Shift+Delete','Shift+Backspace'], clearLibrary:['Escape'],
    copyClips:['Ctrl+C'], cutClips:['Ctrl+X'], pasteClips:['Ctrl+V'], addMarker:['M']
  };
  const contexts = {
    copyClips:'timeline', cutClips:'timeline', pasteClips:'timeline', clipCopyGrade:'timeline', clipPasteGrade:'timeline', addMarker:'timeline',
    previousMarker:'timeline', nextMarker:'timeline', deleteSelection:'panel',
    rippleDelete:'timeline', removeLibrary:'library'
  };
  const contextNames = {editor:'Editor', panel:'Library / Timeline', library:'Media Library', timeline:'Timeline'};
  const overlap = (a,b) => a===b || [a,b].includes('editor') || [a,b].includes('panel');
  const chordPattern = /^(Ctrl\+)?(Alt\+)?(Shift\+)?([A-Z0-9]|Space|Escape|Delete|Backspace|ArrowLeft|ArrowRight|ArrowUp|ArrowDown|Home|End|F(?:[1-9]|1[0-2]))$/;
  const reserved = new Set(['Alt+F4','Alt+Space','Alt+ArrowLeft','Alt+ArrowRight','Ctrl+F4',
    'Alt+Home','Ctrl+R','Ctrl+Shift+R','Ctrl+W','Ctrl+T','Ctrl+N','Ctrl+P','Ctrl+F',
    'Ctrl+L','Ctrl+O','Ctrl+A','Ctrl+U','Ctrl+Escape','Ctrl+Shift+Escape','Shift+Escape','Ctrl+F5','Ctrl+Shift+Delete',
    'Ctrl+Shift+I','Ctrl+Shift+J','Ctrl+Shift+C','F1','F3','F5','F6','F7','F10','F11','F12']);
  function valid(chord) {
    return typeof chord==='string' && chordPattern.test(chord) && !reserved.has(chord) &&
      !chord.startsWith('Ctrl+Alt+') && !/^Alt\+(?:Shift\+)?[A-Z0-9]$/.test(chord);
  }
  function fromEvent(event) {
    if(event.isComposing || event.keyCode===229 || event.metaKey || event.getModifierState?.('AltGraph'))return '';
    const key = event.key===' ' ? 'Space' : /^[a-z0-9]$/i.test(event.key) ? event.key.toUpperCase() : event.key;
    return [event.ctrlKey&&'Ctrl',event.altKey&&'Alt',event.shiftKey&&'Shift',key].filter(Boolean).join('+');
  }
  class Bindings {
    constructor(commands, saved={}) {
      this.commands=commands;
      this.overrides=Object.create(null);
      if(!saved || typeof saved!=='object' || Array.isArray(saved))return;
      // Apply as a set so clearing or moving a default frees it for another command at restart.
      for(const {key} of commands){
        if(Object.hasOwn(saved,key) && (saved[key]==='' || valid(saved[key])))this.overrides[key]=saved[key];
      }
      // Recover from hand-edited conflicts. A restored default can expose a second conflict.
      for(let changed=true;changed;){
        changed=false;
        for(const {key} of commands){
          if(!Object.hasOwn(this.overrides,key) || !this.conflict(key,this.overrides[key]))continue;
          delete this.overrides[key];changed=true;
        }
      }
    }
    keys(key){
      if(Object.hasOwn(this.overrides,key))return this.overrides[key]?[this.overrides[key]]:[];
      return defaults[key]||[];
    }
    conflict(key,chord){
      return chord && this.commands.find(other=>other.key!==key && overlap(contexts[key]||'editor', contexts[other.key]||'editor') && this.keys(other.key).includes(chord));
    }
    set(key,chord){
      if(chord!=='' && !valid(chord))return 'Choose a letter, number, arrow or available function key with optional modifiers.';
      const owner=this.conflict(key,chord);
      if(owner)return chord+' is assigned to '+owner.label+'. Clear or change that binding first.';
      this.overrides[key]=chord;
      return '';
    }
    match(chord,area){
      return this.commands.find(({key})=>{
        const scope=contexts[key]||'editor';
        return (scope==='editor'||scope===area||(scope==='panel'&&['library','timeline'].includes(area))) && this.keys(key).includes(chord);
      });
    }
  }
  return {Bindings, fromEvent, contextName:key=>contextNames[contexts[key]||'editor']};
})();
if(typeof module!=='undefined')module.exports=EditorShortcuts;

let editorKeyBindings;

function setupEditorShortcuts(commands, saved) {
  let bindings=new EditorShortcuts.Bindings(commands,saved);
  const label=key=>bindings.keys(key).join(' / ');
  const dialog=$('shortcutsDialog'), filter=$('shortcutFilter'), list=$('shortcutCommands');
  const status=$('shortcutStatus');
  let recording=null;
  const element=(tag,text)=>{const node=document.createElement(tag);node.textContent=text;return node;};
  function refreshGuide(){
    const guide=$('effectiveShortcuts');
    guide.replaceChildren();
    for(const command of commands){
      const keys=label(command.key);
      if(keys)guide.append(element('span',command.label),element('kbd',keys));
      const control=$(command.key);
      if(control && (keys || control.dataset.shortcutTitle)){
        control.dataset.shortcutTitle=command.label;
        control.title=[command.label,keys].filter(Boolean).join(' · ');
      }
    }
    for(const hint of document.querySelectorAll('[data-key-hint]'))hint.textContent=label(hint.dataset.keyHint);
  }
  function saveBindings(){
    saveEditorPreference({shortcuts:{...bindings.overrides}});
    refreshGuide();
  }
  // Desktop project windows have independent loopback origins but share a user profile.
  window.addEventListener('focus',async()=>{
    const pending=editorPreferenceWrite;
    await pending;
    try {
      const prefs=await request('editor-preferences');
      if(dialog.open || pending!==editorPreferenceWrite)return;
      bindings=new EditorShortcuts.Bindings(commands,prefs.shortcuts);
      editorKeyBindings=bindings;
      refreshGuide();
    }catch{ /* The current bindings remain usable if preferences cannot be read. */ }
  });
  function render(focusKey){
    recording=null;list.replaceChildren();
    const query=filter.value.trim().toLowerCase();
    for(const {key,label:name} of commands){
      const context=EditorShortcuts.contextName(key), keys=label(key);
      if(![name,context,keys].join(' ').toLowerCase().includes(query))continue;
      const row=document.createElement('div'), info=element('span',name), keyButton=element('button',keys||'Unassigned');
      row.className='shortcut-row';info.append(element('small',context));
      keyButton.type='button';keyButton.dataset.bind=key;
      keyButton.setAttribute('aria-label','Change shortcut for '+name);
      keyButton.setAttribute('aria-description',keys?'Current shortcut: '+keys:'Unassigned');
      keyButton.onclick=()=>{
        for(const active of list.querySelectorAll('[aria-pressed="true"]')){
          active.textContent=label(active.dataset.bind)||'Unassigned';active.removeAttribute('aria-pressed');
        }
        recording=key;keyButton.setAttribute('aria-pressed','true');keyButton.textContent='Press keys…';
        status.textContent='Press the new shortcut. Escape cancels.';
      };
      keyButton.onblur=()=>{if(recording===key){recording=null;keyButton.textContent=keys||'Unassigned';keyButton.removeAttribute('aria-pressed');}};
      const clear=element('button','Clear');clear.type='button';clear.disabled=!keys;
      clear.setAttribute('aria-label','Clear shortcut for '+name);
      clear.onclick=()=>{bindings.set(key,'');saveBindings();render(key);status.textContent='Cleared shortcut for '+name+'.';};
      row.append(info,keyButton,clear);list.append(row);
      if(key===focusKey)keyButton.focus();
    }
    if(!list.children.length)list.append(element('p','No matching commands.'));
  }
  dialog.addEventListener('keydown',event=>{
    if(!recording || event.isComposing || event.keyCode===229 || event.key==='Tab')return;
    event.preventDefault();event.stopPropagation();
    if(['Control','Alt','Shift','Meta'].includes(event.key))return;
    const key=recording;
    if(event.key==='Escape'){status.textContent='Shortcut unchanged.';render(key);return;}
    const chord=EditorShortcuts.fromEvent(event);
    if(!chord)return;
    const error=bindings.set(key,chord);
    if(error){status.textContent=error;return;}
    saveBindings();render(key);status.textContent='Assigned '+chord+'.';
  });
  filter.oninput=()=>render();
  $('resetShortcuts').onclick=()=>{bindings.overrides=Object.create(null);saveBindings();render();status.textContent='Default shortcuts restored.';};
  dialog.addEventListener('close',()=>{recording=null;});
  refreshGuide();
  editorKeyBindings=bindings;
  return {label,open:()=>{filter.value='';status.textContent='';render();dialog.showModal();filter.focus();}};
}

function handleEditorShortcut(event) {
  if(!editorKeyBindings || event.repeat && event.key==='Escape')return;
  const target=event.target;
  if(target.isContentEditable || target.closest?.('input,textarea,select,[role="textbox"],[role="combobox"],video[controls],audio[controls]'))return;
  const chord=EditorShortcuts.fromEvent(event);
  if(!chord)return;
  if((chord==='Space'||chord==='Enter') && target.closest?.('button,a,summary'))return;
  if(target.closest?.('[role="menubar"],[role="separator"]') && ['ArrowLeft','ArrowRight','ArrowDown','ArrowUp','Home','End'].includes(chord))return;
  const area=target.closest?.('[data-edit-area]')?.dataset.editArea;
  const command=editorKeyBindings.match(chord,area);
  if(!command)return;
  if(command.key==='clearLibrary' && !librarySelection.size)return;
  event.preventDefault();
  if(event.repeat && !['stepBack','stepForward'].includes(command.key))return;
  const reason=command.why?.();
  if(reason){toast(reason,true);return;}
  command.run();
}
