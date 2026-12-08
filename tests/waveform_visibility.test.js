const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

test('only completed waveform versions update mounted timeline strips', () => {
  const script = fs.readFileSync(path.join(__dirname, '../web/studio.js'), 'utf8');
  let scans = 0;
  const strip = version => ({dataset: {waveId: 'source', waveVersion: version}, style: {}});
  const old = strip('one'), replacement = strip('two');
  const context = vm.createContext({$: () => ({querySelectorAll: () => { scans++; return [old, replacement]; }})});
  vm.runInContext(script.slice(script.indexOf('let readyWaveforms'), script.indexOf('function audioUrl')), context);
  assert.equal(context.waveformImage('source', 'one'), 'none');
  context.updateReadyWaveforms(['one']);
  assert.match(old.style.backgroundImage, /source\?v=one/);
  assert.equal(replacement.style.backgroundImage, undefined);
  context.updateReadyWaveforms(['one']);
  assert.equal(scans, 1);
  context.updateReadyWaveforms(['two']);
  assert.equal(old.style.backgroundImage, 'none');
  assert.match(replacement.style.backgroundImage, /source\?v=two/);
});
