const test=require('node:test');
const assert=require('node:assert/strict');
const {Bindings,fromEvent}=require('../web/shortcuts');
const commands=['copyClips','cutClips','pasteClips','addMarker','deleteSelection','duplicateBtn','redoBtn','save','stepForward','nextMarker','removeLibrary','rippleDelete']
  .map(key=>({key,label:key}));

test('clipboard needs timeline focus and focused delete works in both editing areas',()=>{
  const bindings=new Bindings(commands);
  assert.equal(bindings.match('Ctrl+C','timeline').key,'copyClips');
  for(const area of ['library',undefined])assert.equal(bindings.match('Ctrl+C',area),undefined);
  for(const area of ['timeline','library'])assert.equal(bindings.match('Backspace',area).key,'deleteSelection');
  assert.equal(bindings.match('Shift+Delete','library').key,'removeLibrary');
  assert.equal(bindings.match('Shift+Delete','timeline').key,'rippleDelete');
  assert.equal(bindings.match('Ctrl+Shift+Z','library').key,'redoBtn');
});
test('clearing releases all aliases and allows reassignment across restart',()=>{
  const bindings=new Bindings(commands);
  assert.match(bindings.set('addMarker','Ctrl+D'),/duplicateBtn/);
  assert.equal(bindings.set('duplicateBtn',''),'');
  assert.equal(bindings.set('addMarker','Ctrl+D'),'');
  const reopened=new Bindings(commands,JSON.parse(JSON.stringify(bindings.overrides)));
  assert.equal(reopened.match('Ctrl+D','timeline').key,'addMarker');
  assert.equal(reopened.match('M','timeline'),undefined);
  assert.deepEqual(reopened.keys('duplicateBtn'),[]);
});
test('obsolete, reserved and conflicting preferences recover without ambiguous bindings',()=>{
  const bindings=new Bindings(commands,{unknown:'X',save:'Ctrl+D',copyClips:'Ctrl+R',addMarker:['D']});
  assert.deepEqual(Object.keys(bindings.overrides),[]);
  assert.deepEqual(bindings.keys('save'),['Ctrl+S']);
  for(const chord of ['Ctrl+R','Alt+F4','Ctrl+Alt+V','Meta+D','Tab','F12'])assert.ok(bindings.set('addMarker',chord));
});
test('keyboard input preserves IME and AltGr and canonicalizes actual modifier state',()=>{
  assert.equal(fromEvent({key:'s',ctrlKey:true,shiftKey:true}),'Ctrl+Shift+S');
  for(const event of [{isComposing:true},{keyCode:229},{metaKey:true},{getModifierState:()=>true}])
    assert.equal(fromEvent({key:'v',...event}),'');
});
