const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {test} = require('node:test');
const vm = require('node:vm');

const monitor = fs.readFileSync(path.join(__dirname, '../web/monitor.js'), 'utf8');
const drain = () => new Promise(resolve => setImmediate(resolve));
function deferred(){
  let resolve;
  const promise = new Promise(done => {resolve = done;});
  return {promise, resolve};
}

function fixture(){
  const elements = new Map(), timers = new Map(), frames = [], warnings = [], decoded = [];
  let timer = 0;
  const element = id => {
    if(!elements.has(id))elements.set(id, {hidden:true});
    return elements.get(id);
  };
  const referenceImage = element('referenceImage');
  referenceImage.removeAttribute = attribute => { delete referenceImage[attribute]; };
  const app = vm.createContext({
    $:element, state:{output:{color:true}}, playhead:4, isPlaying:false, modified:0, persisted:0,
    activeGradeDialog:null, managedGradeMonitor:false, textMonitorNeedsHdrChoice:() => false,
    duration:() => 100, frameIndex:time => time,
    AbortController,crypto:require('node:crypto'),
    request:async (_, method, {frame}) => {frames.push(frame);return {id:String(frame),status:'ready',url:'frame-'+frame};},
    Image:class { decode(){decoded.push(this.src);return Promise.resolve();} },
    setTimeout:callback => {timers.set(++timer,callback);return timer;},
    clearTimeout:id => timers.delete(id),
    toast:message => warnings.push(message),
  });
  app.reference = true;
  element('referenceButton').classList = {contains:() => app.reference};
  element('scopeChoice').value = '';
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/rendered_preview.js'),'utf8')+'\n'+monitor, app);
  return {
    app, frames, warnings, decoded, referenceImage,
    change:() => vm.runInContext('referenceChanged()',app),
    fire:() => {for(const [id, callback] of timers){timers.delete(id);callback();}},
    outstanding:() => timers.size,
  };
}

test('a seek during save skips the obsolete request and starts the latest settled demand immediately', async () => {
  const {app, change, fire, frames, referenceImage, outstanding} = fixture();
  const save = deferred();
  app.modified = 1;
  app.flushSave = () => save.promise;
  change();fire();
  app.playhead = 20;change();fire();
  app.playhead = 24;change();fire();
  assert.deepEqual(frames, []);
  app.persisted = 1;
  save.resolve();await drain();
  assert.deepEqual(frames, [24]);
  assert.equal(outstanding(), 0);
  assert.equal(referenceImage.src, 'frame-24');
  assert.equal(referenceImage.hidden, false);
});

test('a superseded frame response never decodes or publishes after Reference is turned off', async () => {
  const {app, change, fire, referenceImage, decoded} = fixture();
  referenceImage.src = 'previous';referenceImage.hidden = false;
  const request = deferred();
  app.request = () => request.promise;
  change();fire();
  app.reference = false;change();
  request.resolve({image:'obsolete'});await drain();
  assert.equal(referenceImage.hidden, true);
  assert.equal(referenceImage.src, undefined);
  assert.deepEqual(decoded, []);
});

test('a project replacement while decoding fences image publication', async () => {
  const {app, change, fire, referenceImage} = fixture();
  const decode = deferred();
  app.Image = class { decode(){return decode.promise;} };
  change();fire();await drain();
  app.state = {output:{color:false}};
  decode.resolve();await drain();
  assert.equal(referenceImage.hidden, true);
  assert.equal(referenceImage.src, undefined);
});
