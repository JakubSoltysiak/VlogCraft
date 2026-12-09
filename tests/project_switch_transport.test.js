const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const switcher = fs.readFileSync(path.join(__dirname,'../web/project_switcher.js'),'utf8');

function fixture(opened,focused=false){
  const elements = new Map(), actions = [], listeners = new Map();
  const node = () => ({children:[],setAttribute(){},focus(){actions.push('focus');},
    replaceChildren(){this.children=[];},append(el){this.children.push(el);}});
  const element = id => {
    if(!elements.has(id))elements.set(id,node());
    return elements.get(id);
  };
  const app = vm.createContext({
    $:element,state:{name:'First'},saveTimer:null,saveInFlight:Promise.resolve(),modified:0,persisted:0,
    pendingPlayback:{},isPlaying:false,renderedLoading:true,renderedPrefetch:null,
    nativeState:{prepared:true,busy:null},
    document:{addEventListener(){},createElement:node,hasFocus:()=>focused},
    window:{addEventListener:(name,fn)=>listeners.set(name,fn)},
    clearTimeout(){},stopPlayback:()=>actions.push('stop'),invalidateRendered:()=>actions.push('release preview'),
    releaseReference:()=>actions.push('release reference'),nativeStop:()=>actions.push('release native'),
    setProgramStatus:phase=>actions.push(phase),syncPreview:()=>actions.push('restore preview'),
    invalidateTimelineClipboard(){},invalidateGradeSession(){},
    request:async (_, method, {action}) => ({
      'projects':{entries:[],current:{name:'First',path:'fictional.vlogcraft'}},
      'prepare-project':{ticket:'second'},'open-prepared':{opened},
    })[action],
  });
  element('projectSearch').value = '';
  vm.runInContext(switcher+'\nsetupProjectSwitcher()',app);
  return {actions, focus:listeners.get('focus'), switchProject:()=>element('projectSwitcher').onclick({
    target:{closest:()=>({dataset:{command:'recent',id:'second'}})},
  })};
}

test('a successful project switch cancels pending play and sheds owned preparation until the window regains focus',async()=>{
  const {actions,focus,switchProject} = fixture(true);
  await switchProject();
  assert.deepEqual(actions,['stop','release preview','release native','paused','release reference']);
  focus();focus();
  assert.deepEqual(actions,['stop','release preview','release native','paused','release reference','restore preview']);
});

test('a cancelled project activation restores focus and keeps the original playback preparation',async()=>{
  const {actions,focus,switchProject} = fixture(false);
  await switchProject();focus();
  assert.deepEqual(actions,['focus']);
});

test('a project reactivated before switch acknowledgement restores its preview without another focus event',async()=>{
  const {actions,focus,switchProject} = fixture(true,true);
  await switchProject();focus();
  assert.deepEqual(actions,['stop','release preview','release native','paused','release reference','restore preview']);
});
