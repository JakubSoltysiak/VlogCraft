const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../web/workspace.js'), 'utf8');

function inspectorFixture(){
  let mounts=0,makeContent;
  const document={
    createElement:tag=>new Element(tag),
    createDocumentFragment:()=>new Element('#fragment'),
  };
  class Element {
    constructor(tag,text=''){
      this.tag=tag;this.textContent=text;this.childNodes=[];this.dataset={};
      this.events={};this.open=false;
    }
    get classList(){return {contains:name=>this.className===name};}
    get isConnected(){return this===host||!!this.parent?.isConnected;}
    remove(){
      if(this.parent)this.parent.childNodes.splice(this.parent.childNodes.indexOf(this),1);
      this.parent=null;
    }
    append(...nodes){
      for(const node of nodes){
        if(node.tag==='#fragment'){this.append(...node.childNodes);continue;}
        node.remove();node.parent=this;this.childNodes.push(node);
      }
    }
    set innerHTML(html){
      assert.equal(this.tag,'template');
      this.content=new Element('#fragment');
      this.content.append(...makeContent(html));
    }
    addEventListener(name,listener){this.events[name]=listener;}
    replaceChildren(content){
      mounts++;
      assert.equal(content.isConnected,false);
      for(const child of [...this.childNodes])child.remove();
      this.append(content);
    }
  }
  const host=new Element('aside');
  const label=text=>Object.assign(new Element('div',text),{className:'section-label'});
  const control=(name,value)=>Object.assign(new Element('input'),{id:name,value});
  const context=vm.createContext({document,$:id=>id==='inspectorContent'?host:null});
  vm.runInContext(source+'\nthis.paint=(preset,tab,html)=>{workspacePreset=preset;insTab=tab;groupInspector(html);}',context);
  return {host,label,control,mounts:()=>mounts,
    paint(preset,tab,html,content){makeContent=content;context.paint(preset,tab,html);}};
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
  assert.deepEqual(groups.map(group=>group.open),[true,true,false]);
  assert.equal(groups[0].childNodes[1],grade);
});

test('Inspector uses fresh markup while retaining connected group preferences',()=>{
  const {host,label,control,paint}=inspectorFixture();
  const render=duration=>paint('Edit','clip',duration,value=>[label('TIMING'),control('duration',value)]);
  render(4);
  const old=host.childNodes[0];
  old.open=false;old.events.toggle();
  render(2);
  const current=host.childNodes[0];
  assert.equal(current.open,false);
  assert.equal(current.childNodes[1].value,2);
  assert.notEqual(current,old);
  old.open=true;old.events.toggle();
  render(3);
  assert.equal(host.childNodes[0].open,false);
  assert.equal(host.childNodes[0].childNodes[1].value,3);
});
