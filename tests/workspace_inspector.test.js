const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../web/workspace.js'), 'utf8');

function inspectorFixture(){
  let mounts=0,bindings=0,makeContent;
  const document={
    createElement:tag=>new Element(tag),
    createDocumentFragment:()=>new Element('#fragment'),
  };
  class Element {
    constructor(tag,text=''){
      this.tag=tag;this.textContent=text;this.childNodes=[];this.dataset={};
      this.open=false;
    }
    get classList(){return {contains:name=>this.className===name};}
    get firstElementChild(){return this.childNodes[0];}
    get parentElement(){return this.parent;}
    get parentNode(){return this.parent;}
    get nextElementSibling(){
      return this.parent?.childNodes[this.parent.childNodes.indexOf(this)+1]||null;
    }
    contains(node){return node===this||this.childNodes.some(child=>child.contains(node));}
    matches(selector){return this.tag===selector;}
    closest(){return null;}
    focus(){document.activeElement=this;}
    setSelectionRange(start,end,direction){Object.assign(this,{selectionStart:start,selectionEnd:end,selectionDirection:direction});}
    querySelectorAll(selector){
      const predicate=selector==='.inspector-group'?node=>node.className==='inspector-group':
        selector==='.inspector-group details'?node=>node.tag==='details'&&node.className!=='inspector-group':
        selector.startsWith('[id]')?node=>node.id||node.name:node=>node.draft;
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
  assert.equal(current.childNodes[1].value,2);
  assert.notEqual(current,old);
  old.open=true;
  render(3);
  assert.equal(host.childNodes[0].open,false);
  assert.equal(host.childNodes[0].childNodes[1].value,3);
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
  assert.equal(host.childNodes[0].childNodes[1].value,1920);
  assert.equal(document.activeElement,nav);
  paint('Edit','clip','title',clip,'another clip');
  assert.equal(host.childNodes[0].childNodes[1].value,'Saved text');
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
