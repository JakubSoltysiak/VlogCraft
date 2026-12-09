const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const readWeb = name => fs.readFileSync(path.join(__dirname, '../web', name+'.js'), 'utf8');
const source = readWeb('workspace');

function inspectorFixture(){
  let mounts=0,bindings=0,makeContent;
  const document={
    createElement:tag=>new Element(tag),
    createDocumentFragment:()=>new Element('#fragment'),
    getElementById:id=>id==='inspectorContent'?host:host.querySelector('#'+id),
    querySelectorAll:()=>[],
  };
  class Element {
    constructor(tag,text=''){
      this.tag=tag;this.textContent=text;this.childNodes=[];this.dataset={};
      this.open=false;
    }
    get classList(){return {contains:name=>this.className===name};}
    get isConnected(){return document.body.contains(this);}
    get value(){return this.inputValue;}
    set value(value){this.inputValue=String(value);}
    get valueAsNumber(){return this.value?.trim()?Number(this.value):NaN;}
    get firstElementChild(){return this.childNodes[0];}
    get parentElement(){return this.parent;}
    get parentNode(){return this.parent;}
    get nextElementSibling(){
      return this.parent?.childNodes[this.parent.childNodes.indexOf(this)+1]||null;
    }
    contains(node){return node===this||this.childNodes.some(child=>child.contains(node));}
    matches(selector){return this.tag===selector;}
    closest(selector){
      for(let node=this;node;node=node.parentElement){
        if(selector==='details'&&node.tag==='details')return node;
        if(selector.includes('details:not([open])')&&node.tag==='details'&&!node.open)return node;
      }
      return null;
    }
    addEventListener(){}
    querySelector(selector){return this.querySelectorAll(selector)[0]??null;}
    focus(){document.activeElement=this;}
    setSelectionRange(start,end,direction){Object.assign(this,{selectionStart:start,selectionEnd:end,selectionDirection:direction});}
    querySelectorAll(selector){
      const ids=selector.split(',').map(part=>part.trim());
      const predicate=selector==='.inspector-group'?node=>node.className==='inspector-group':
        selector==='.inspector-group details'?node=>node.tag==='details'&&node.className!=='inspector-group':
        selector.startsWith('[id]')?node=>node.id||node.name:
        node=>ids.includes('#'+node.id)||(selector.includes('#graphicEditForm')&&node.id==='graphicText'&&node.draft);
      const nodes=[];
      function collect(node){
        if(predicate(node))nodes.push(node);
        for(const child of node.childNodes)collect(child);
      }
      for(const child of this.childNodes)collect(child);
      return nodes;
    }
    remove(){
      if(this.parent)this.parent.childNodes.splice(this.parent.childNodes.indexOf(this),1);
      this.parent=null;
    }
    insertBefore(node,anchor){
      node.remove();node.parent=this;
      this.childNodes.splice(anchor?this.childNodes.indexOf(anchor):this.childNodes.length,0,node);
    }
    append(...nodes){
      for(const node of nodes){
        if(node.tag==='#fragment'){this.append(...node.childNodes);continue;}
        this.insertBefore(node,null);
      }
    }
    set innerHTML(html){
      assert.equal(this.tag,'template');
      this.content=new Element('#fragment');
      this.content.append(...makeContent(html));
    }
    replaceChildren(content){
      mounts++;
      if(this.contains(document.activeElement))document.activeElement=document.body;
      for(const child of [...this.childNodes])child.remove();
      this.append(content);
    }
  }
  document.body=new Element('body');
  document.activeElement=document.body;
  const host=Object.assign(new Element('aside'),{scrollTop:0});
  document.body.append(host);
  const label=text=>Object.assign(new Element('div',text),{className:'section-label'});
  const control=(name,value,draft=false)=>Object.assign(new Element('input'),
    {id:name,value,draft,selectionStart:name==='graphicText'?0:null});
  const context=vm.createContext({document,$:id=>id==='inspectorContent'?host:null,bind:()=>bindings++});
  vm.runInContext(source+'\nthis.paint=(preset,context,html,refresh)=>{workspacePreset=preset;groupInspector(html,context,bind,refresh);}',context);
  const project={};
  return {host,label,control,document,mounts:()=>mounts,bindings:()=>bindings,
    useContent(content){makeContent=content;},
    run(code){return vm.runInContext(code,context);},
    extend(values){Object.assign(context,values);},
    paint(preset,tab,html,content,key=tab,options={}){
      makeContent=content;
      context.paint(preset,{project,tab,key,...options.context},html,options.refresh);
    }};
}

test('Inspector mounts once with mastering or grade first and keeps the original controls',()=>{
  const {host,label,control,mounts,paint}=inspectorFixture();
  const track=control('masterTargetTrack','dialogue'),limiter=control('master-limiter','-1');
  paint('Audio','project','audio',()=>[label('SEQUENCE'),control('sequenceName','Demo'),
    label('TRACK MASTERING'),track,label('FINAL MIX'),limiter]);
  assert.equal(mounts(),1);
  assert.deepEqual(host.childNodes.map(group=>group.dataset.section),['TRACK MASTERING','FINAL MIX','SEQUENCE']);
  assert.ok(host.childNodes.every(group=>group.open));
  assert.equal(host.childNodes[0].childNodes[1],track);
  assert.equal(host.childNodes[1].childNodes[1],limiter);

  const clip=control('clipName','Slate'),grade=control('gradeOpen','Neutral');
  paint('Color','clip','color',()=>[clip,label('TIMING'),control('duration',4),
    label('COMPOSITION'),control('opacity',1),label('COLOR GRADE'),grade]);
  assert.equal(mounts(),2);
  assert.equal(host.childNodes[0],clip);
  const groups=host.childNodes.slice(1);
  assert.deepEqual(groups.map(group=>group.dataset.section),['COLOR GRADE','TIMING','COMPOSITION']);
  assert.deepEqual(groups.map(group=>group.open),[true,true,true]);
  assert.equal(groups[0].childNodes[1],grade);
});

test('Inspector retains disclosures while rebinding only changed markup',()=>{
  const {host,label,control,paint}=inspectorFixture();
  const render=duration=>paint('Edit','clip',duration,value=>[label('TIMING'),control('duration',value)]);
  render(4);
  const old=host.childNodes[0];
  old.open=false;
  render(2);
  const current=host.childNodes[0];
  assert.equal(current.open,false);
  assert.equal(current.childNodes[1].value,'2');
  assert.notEqual(current,old);
  old.open=true;
  render(3);
  assert.equal(host.childNodes[0].open,false);
  assert.equal(host.childNodes[0].childNodes[1].value,'3');
});

test('Color reorders the existing selected clip controls and repeat renders retain node identity',()=>{
  const {host,label,control,paint,mounts,bindings}=inspectorFixture();
  const content=()=>[label('TIMING'),control('duration',4),label('COLOR GRADE'),control('gradeOpen','Neutral')];
  paint('Edit','clip','clip',content);
  const [timing,grade]=host.childNodes;
  timing.open=false;
  paint('Color','clip','clip',content);
  assert.deepEqual(host.childNodes,[grade,timing]);
  assert.equal(grade.open,true);
  paint('Edit','clip','clip',content);
  paint('Edit','clip','clip',content);
  assert.deepEqual(host.childNodes,[timing,grade]);
  assert.equal(timing.open,false);
  assert.equal(mounts(),1);
  assert.equal(bindings(),1);
});

test('Draft controls recover their values, caret and scroll across Inspector views',()=>{
  const {host,label,control,paint,document}=inspectorFixture();
  const clip=()=>[label('TEXT'),control('graphicText','Saved text',true)];
  const project=()=>[label('SEQUENCE'),control('sequenceWidth',3840,true)];
  paint('Edit','clip','title',clip);
  let text=host.childNodes[0].childNodes[1];
  text.value='Draft text';
  text.focus();
  text.setSelectionRange(2,5,'forward');
  host.scrollTop=41;
  paint('Audio','project','project',project);
  host.childNodes[0].childNodes[1].value=1920;
  paint('Edit','clip','title',clip);
  text=host.childNodes[0].childNodes[1];
  assert.equal(text.value,'Draft text');
  assert.equal(document.activeElement,text);
  assert.equal(text.selectionStart,2);
  assert.equal(text.selectionEnd,5);
  assert.equal(host.scrollTop,41);

  const nav=control('audioWorkspace','');
  nav.focus();
  paint('Audio','project','project',project);
  assert.equal(host.childNodes[0].childNodes[1].value,'1920');
  assert.equal(document.activeElement,nav);
  paint('Edit','clip','title',clip,'another clip');
  assert.equal(host.childNodes[0].childNodes[1].value,'Saved text');
});

test('A caption draft keeps its text range when the workspace button owns focus',()=>{
  const {host,label,control,paint,document}=inspectorFixture();
  const clip=()=>[label('TEXT'),control('graphicText','Saved caption',true)];
  paint('Edit','clip','caption',clip,'cue');
  const field=host.childNodes[0].childNodes[1];
  field.value='Pending caption';
  field.setSelectionRange(1,7,'backward');
  const button=control('audioWorkspace','');
  button.focus();
  paint('Audio','project','project',()=>[label('SEQUENCE'),control('sequenceWidth',3840,true)]);
  paint('Edit','clip','caption',clip,'cue');
  const restored=host.childNodes[0].childNodes[1];
  assert.equal(restored.value,'Pending caption');
  assert.deepEqual([restored.selectionStart,restored.selectionEnd,restored.selectionDirection],[1,7,'backward']);
  assert.equal(document.activeElement,button);
});

test('A rejected control mutation explicitly refreshes identical model markup',()=>{
  const {host,label,control,paint,mounts}=inspectorFixture();
  const content=()=>[label('COLOR GRADE'),control('inputColorProfile','')];
  paint('Color','clip','neutral',content);
  host.childNodes[0].childNodes[1].value='pq2020';
  paint('Color','clip','neutral',content,'clip',{refresh:true});
  assert.equal(host.childNodes[0].childNodes[1].value,'');
  assert.equal(mounts(),2);
});

test('A pending keyframe value only follows the same clip and saved curve',()=>{
  const {host,label,control,paint}=inspectorFixture();
  const clip={};
  const animation=()=>[label('ANIMATION'),control('curveValue','0',true)];
  const audio=()=>[label('FINAL MIX'),control('ceiling','-1')];
  const edit=(curve,selected=clip,project)=>paint('Edit','clip',curve,animation,'clip',{
    context:{animation:curve,clip:selected,...(project?{project}:{})}
  });
  const field=()=>host.childNodes[0].childNodes[1];
  const leave=()=>paint('Audio','project','mix',audio);
  edit('same curve');
  field().value='.7';
  leave();
  edit('same curve');
  assert.equal(field().value,'.7');
  leave();
  edit('changed curve');
  assert.equal(field().value,'0');
  field().value='.8';
  leave();
  edit('changed curve',{});
  assert.equal(field().value,'0');
  field().value='.9';
  leave();
  edit('changed curve',clip,{});
  assert.equal(field().value,'0');
});

function animationInspectorFixture(){
  const {label,document,run,extend,useContent,mounts}=inspectorFixture();
  const field=id=>document.getElementById(id);
  // Model only the generated animation widgets and Inspector group labels.
  useContent(html=>{
    const sectionLabels=[...html.matchAll(/<div class="section-label"[^>]*>([^<]+)<\/div>/g)]
      .map(([,name])=>label(name));
    const details=html.match(/<details id="animationPanel"[^>]*>([\s\S]*?)<\/details>/);
    if(!details)return sectionLabels;
    const panel=document.createElement('details');
    panel.id='animationPanel';
    panel.append(document.createElement('summary'));
    for(const [,tag,attributes,id] of details[1].matchAll(/<(select|input|canvas|button|div)([^>]*\sid="([^"]+)"[^>]*)>/g)){
      const node=document.createElement(tag);
      node.id=id;
      node.hidden=/\bhidden\b/.test(attributes);
      if(tag==='select'){
        const options=details[1].match(new RegExp(`<select id="${id}"[^>]*>([\\s\\S]*?)</select>`))[1];
        const entries=[...options.matchAll(/<option([^>]*)>([^<]*)<\/option>/g)];
        const [,option,text]=entries.find(([,attrs])=>/\bselected\b/.test(attrs))??entries[0];
        node.value=option.match(/\bvalue="([^"]*)"/)?.[1]??text;
      }else if(tag==='input')node.value=attributes.match(/\bvalue="([^"]*)"/)[1];
      else if(tag==='button')node.textContent=details[1].match(new RegExp(`id="${id}"[^>]*>([^<]+)`))[1];
      panel.append(node);
    }
    sectionLabels.splice(sectionLabels.findIndex(node=>node.textContent==='ANIMATION')+1,0,panel);
    return sectionLabels;
  });
  const noop=()=>{},empty=()=>'';
  let savedProject=null;
  extend({structuredClone,sessionStorage:{},MutationObserver:class {observe(){}},sequenceEnd:2,
    masteringProjectOpened:false,masteringSyncProject:noop,masteringProgramControls:empty,
    bindMasteringControls:noop,bindTextEditForm:noop,bindInputColor:noop,paintMasteringAdmission:noop,
    managedGradeActive:()=>false,gradeValues:noop,gradeIsActive:()=>false,inputColorControls:empty,
    effectControls:empty,gradeDialogContextChanged:noop,invalidateRendered:noop,
    sequenceDimensions:[],setTimeout:noop,clearTimeout:noop,renderedEnabled:()=>false,
    fetch:async (url,{method,body})=>{
      assert.equal(url,'/api/state');
      if(method==='POST')savedProject=body;
      assert.ok(savedProject);
      return {ok:true,json:async()=>JSON.parse(savedProject)};
    },noop,rejectToast:message=>assert.fail(message)});
  for(const name of ['timebase','markers','recovery','edit_commands','animation'])run(readWeb(name));
  const app=readWeb('app');
  run(app.slice(0,app.lastIndexOf('(async()=>{setup();try{')));
  run(`
    positionPlayhead=syncPreview=setSaveStatus=noop;
    redraw=renderInspector;
    toast=rejectToast;
    const still={id:'asset',kind:'image'};
    const clip={id:'clip',assetId:still.id,kind:'image',start:0,end:2,speed:1,position:0,
      keys:{x:[{time:0,value:0,mode:'linear'},{time:1,value:1,mode:'hold'}],
            y:[{time:0,value:0,mode:'linear'},{time:1,value:1,mode:'hold'}]}};
    state={name:'Animation draft',assets:[still],output:{width:1920,height:1080,fps:30},markers:[],
      tracks:[{type:'video',name:'Video',clips:[clip,{...structuredClone(clip),id:'another'}]}]};
    selectedId=clip.id;
    renderInspector();
  `);
  return {field,mounts,run,
    change(id,value){const node=field(id);node.value=value;node.onchange({target:node});},
    workspace(preset){run(`
      rememberInspectorView();
      workspacePreset=${JSON.stringify(preset)};
      insTab=workspacePreset==='Audio'?'project':'clip';
      renderInspector();
    `);},
  };
}

for(const alternate of ['Color','Audio']){
  test(`Edit → ${alternate} → Edit restores pending fields for the selected key`,()=>{
    const {field,change,workspace,mounts,run}=animationInspectorFixture();
    assert.equal(field('curveKeyList').value,'0');
    assert.equal(field('curveValue').value,'0');
    assert.equal(field('curveMode').value,'linear');
    change('curveKeyList','1');
    assert.equal(run('playhead'),1);
    assert.equal(field('curveValue').value,'1');
    assert.equal(field('curveMode').value,'hold');
    field('curveValue').value='0.7';
    field('curveTime').value='1.5';
    change('curveMode','bezier');
    field('curveHandles').value='0.2, 0.3, 0.8, 0.9';
    const editMounts=mounts();
    workspace(alternate);
    if(alternate==='Audio')assert.equal(field('curveValue'),null);
    workspace('Edit');
    assert.equal(field('curveKeyList').value,'1');
    assert.equal(field('curveValue').value,'0.7');
    assert.equal(field('curveTime').value,'1.5');
    assert.equal(field('curveMode').value,'bezier');
    assert.equal(field('curveHandles').value,'0.2, 0.3, 0.8, 0.9');
    assert.equal(field('curveHandlesRow').hidden,false);
    assert.equal(field('keySet').textContent,'Update key');
    if(alternate==='Audio')assert.ok(mounts()>editMounts);
    assert.equal(run('JSON.stringify(sel().clip.keys.x[1])'),'{"time":1,"value":1,"mode":"hold"}');
    assert.equal(run('undoStack.length'),0);
    assert.equal(run('modified'),0);
  });
}

test('Explicit off-grid and New key selections retain their own drafts on remount',()=>{
  const {field,change,workspace,run}=animationInspectorFixture();
  run('sel().clip.keys.x[1].time=1.01;renderInspector()');
  change('curveKeyList','1');
  assert.equal(run('playhead'),1);
  assert.equal(field('curveTime').valueAsNumber,1.01);
  field('curveValue').value='0.7';
  workspace('Audio');
  workspace('Edit');
  assert.equal(field('curveKeyList').value,'1');
  assert.equal(field('curveTime').valueAsNumber,1.01);
  assert.equal(field('curveValue').value,'0.7');

  change('curveKeyList','0');
  assert.equal(run('playhead'),0);
  assert.equal(field('curveValue').value,'0');
  change('curveKeyList','');
  field('curveValue').value='0.4';
  field('curveTime').value='0.5';
  workspace('Color');
  workspace('Audio');
  workspace('Edit');
  assert.equal(field('curveKeyList').value,'');
  assert.equal(field('keySet').textContent,'Add key');
  assert.equal(field('curveValue').value,'0.4');
  assert.equal(field('curveTime').value,'0.5');
  change('curveKeyList','1');
  assert.equal(field('curveValue').value,'1');
  assert.equal(field('curveTime').valueAsNumber,1.01);
});

test('A draft does not follow another key, parameter, clip or project',()=>{
  const {field,change,workspace,run}=animationInspectorFixture();
  change('curveKeyList','1');
  field('curveValue').value='0.7';
  workspace('Audio');
  run('seek(0)');
  workspace('Edit');
  assert.equal(field('curveKeyList').value,'0');
  assert.equal(field('curveValue').value,'0');
  change('curveKeyList','1');
  assert.equal(field('curveValue').value,'1');

  field('curveValue').value='0.8';
  change('curveProperty','y');
  assert.equal(field('curveKeyList').value,'1');
  assert.equal(field('curveValue').value,'1');
  change('curveProperty','x');
  assert.equal(field('curveValue').value,'1');

  field('curveValue').value='0.9';
  workspace('Audio');
  run('select("another")');
  workspace('Edit');
  assert.equal(field('curveKeyList').value,'1');
  assert.equal(field('curveValue').value,'1');
  run('select("clip")');
  assert.equal(field('curveValue').value,'1');

  field('curveValue').value='0.6';
  workspace('Audio');
  run('state={...state}');
  workspace('Edit');
  assert.equal(field('curveKeyList').value,'1');
  assert.equal(field('curveValue').value,'1');
});

test('A committed change to the selected curve clears its pending fields',()=>{
  const {field,change,workspace,run}=animationInspectorFixture();
  change('curveKeyList','1');
  field('curveValue').value='0.7';
  workspace('Audio');
  // Keep B’s original value unchanged to exercise curve identity on remount.
  run('snapshot();sel().clip.keys.x[0].value=0.25;save()');
  workspace('Edit');
  assert.equal(field('curveKeyList').value,'1');
  assert.equal(field('curveValue').value,'1');
  assert.equal(run('sel().clip.keys.x[0].value'),0.25);
  assert.equal(run('undoStack.length'),1);
});

test('Update key commits the restored draft once and retains it through history and save',async()=>{
  const {field,change,workspace,run}=animationInspectorFixture();
  change('curveKeyList','1');
  field('curveValue').value='0.7';
  field('curveTime').value='1.5';
  change('curveMode','bezier');
  field('curveHandles').value='0.2, 0.3, 0.8, 0.9';
  workspace('Audio');
  workspace('Edit');
  field('keySet').onclick();
  const original={time:1,value:1,mode:'hold'};
  const committed={time:1.5,value:0.7,mode:'bezier',handles:[0.2,0.3,0.8,0.9]};
  const key=()=>JSON.parse(run('JSON.stringify(sel().clip.keys.x[1])'));
  assert.deepEqual(key(),committed);
  assert.equal(run('sel().clip.keys.x.length'),2);
  assert.equal(run('undoStack.length'),1);
  assert.equal(run('modified'),1);
  run('restoreHistory(undoStack,redoStack);select("clip")');
  assert.deepEqual(key(),original);
  assert.equal(run('undoStack.length'),0);
  assert.equal(run('redoStack.length'),1);
  run('restoreHistory(redoStack,undoStack);select("clip")');
  assert.deepEqual(key(),committed);
  await run('flushSave()');
  await run('(async()=>{state={...await request("state"),assets:[still]};renderInspector()})()');
  assert.deepEqual(key(),committed);
  assert.equal(field('curveKeyList').value,'1');
  assert.equal(field('curveValue').value,'0.7');
});
