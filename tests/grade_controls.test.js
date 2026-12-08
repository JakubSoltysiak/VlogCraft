const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');

const source = readFileSync('web/grade.js', 'utf8');
const plain = value => JSON.parse(JSON.stringify(value));
const settle = () => new Promise(resolve => setImmediate(resolve));

function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return {promise, resolve};
}

function fixture() {
  const first = {id: 'first', kind: 'video', assetId: 'camera', position: 0, start: 0, end: 2,
    grade: 'warm', look: {red: [0, .7, .3, .8, 1], midtones: [.2, -.3]}, lutId: 'lut', lutStrength: .5};
  const second = {id: 'second', kind: 'image', assetId: 'photo', position: 2, start: 0, end: 2,
    grade: 'neutral', inputColor: {profile: 'srgb'}, hdrExposure: 2, opacity: .8, volume: .5};
  const title = {id: 'title', kind: 'title', position: 0, start: 0, end: 2};
  const state = {projectId: 'project', output: {}, tracks: [{type: 'video', clips: [first, second, title]}],
    luts: {lut: {name: 'Patch.cube', size: 2}}};
  const assets = [{id: 'camera', kind: 'video', colorPrimaries: 'bt709', colorTransfer: 'bt709', colorSpace: 'bt709',
    colorRange: 'tv', sampleAspectRatio: '1:1'}, {id: 'photo', kind: 'image'}];
  const history = [], messages = [], calls = [];
  const nodes = new Map(), drawing = new Proxy({}, {get: () => () => {}});
  let dialog;
  function element(attributes = {}) {
    return Object.assign({value: '', files: [], style: {}, attrs: {}, hidden: false,
      setAttribute(key, value) { this.attrs[key] = value; }, removeAttribute(key) { delete this[key]; },
      get valueAsNumber() { return this.value === '' ? NaN : Number(this.value); },
      replaceChildren() {}, add() {}, setPointerCapture() {}, getContext() { return drawing; },
      getBoundingClientRect() { return {left: 0, top: 0, width: 260, height: 160}; },
    }, attributes);
  }
  const document = {body: {append() {}}, createElement() {
    dialog = element({classList: {add() {}}, open: false, removed: false});
    Object.defineProperty(dialog, 'innerHTML', {set(html) {
      for (const [tag] of html.matchAll(/<\w+\b[^>]*\sid="[^"]+"[^>]*>/g)) {
        const attrs = Object.fromEntries([...tag.matchAll(/([\w-]+)="([^"]*)"/g)].map(([, key, value]) => [key, value]));
        nodes.set(attrs.id, element(attrs));
      }
      if (nodes.has('curvePoint')) nodes.get('curvePoint').value = '0';
    }});
    dialog.querySelector = () => ({firstElementChild: element()});
    dialog.showModal = () => { dialog.open = true; };
    dialog.close = () => { if (dialog.open) { dialog.open = false; dialog.onclose(); } };
    dialog.remove = () => { dialog.removed = true; };
    return dialog;
  }};
  const context = vm.createContext({state, recoveryEpoch: 5, modified: 0, persisted: 0, playhead: .5,
    isPlaying: false, document, activePlayers: new Map(), Date: {now: () => context.time}, time: 0,
    Image: class { async decode() {} }, Option: class {},
    $: id => id === 'playbackEngine' ? {value: 'interactive'} : nodes.get(id),
    editingIds: () => context.ids, ids: ['first'], chosenClip: id => context.ids.includes(id),
    getActiveClips: () => [], assetById: id => assets.find(asset => asset.id === id),
    frameIndex: time => Math.round(time*30), atFrame: index => index/30, timecode: time => String(time),
    round: number => Math.round(number*1000)/1000, clamp: (n, min, max) => Math.min(max, Math.max(min, n)),
    endOf: clip => clip.position+clip.end-clip.start, seek: time => {context.playhead = time; context.gradeDialogContextChanged();},
    request: async (route, method, data) => {
      calls.push({route, data: plain(data)});
      if (route === 'grade/check') return {ok: true};
      return {...data, image: 'data:image/png;base64,fixture'};
    },
    flushSave: async () => {context.persisted = context.modified;}, structuredClone,
    snapshot: () => history.push(structuredClone(context.state.tracks)), save: () => {context.modified++;},
    redraw: () => {}, toast: message => messages.push(message), referenceChanged: () => {},
  });
  vm.runInContext(source, context);
  function change(id, value, event = 'oninput') {
    const node = nodes.get(id);
    node.value = String(value);
    node[event]();
  }
  return {context, first, second, state, history, messages, calls, nodes, change, dialog: () => dialog};
}

test('all fixed curve points accept numeric edits, pointer edits stay in draft, and channel reset is local', async () => {
  const {context, first, history, calls, nodes, change} = fixture();
  context.gradeDialog();
  change('curveChannel', 'red', 'onchange');
  change('curvePoint', 1, 'onchange');
  assert.equal(nodes.get('curveOutput').value, .7);
  change('curvePoint', 2, 'onchange');
  assert.equal(nodes.get('curveOutput').value, .3);
  const expected = {master: .51, green: .62, blue: .34};
  for (const [channel, value] of Object.entries(expected)) {
    change('curveChannel', channel, 'onchange');
    change('curveOutput', value);
  }
  change('curveChannel', 'red', 'onchange');
  const curve = nodes.get('rgbCurve');
  curve.onpointerdown({button: 0, pointerId: 1, clientX: 192, clientY: 50});
  assert.equal(nodes.get('curvePoint').value, '3');
  assert.equal(nodes.get('curveOutput').value, .7);
  curve.onpointerup({pointerId: 1});
  nodes.get('gradeResetChannel').onclick();
  change('grade-midtones-x', -.8);
  change('gradeStrengthValue', 25.5);
  assert.equal(context.modified, 0);
  assert.equal(first.look.red[3], .8);
  assert.equal(first.lutStrength, .5);
  change('curveOutput', '2');
  assert.equal(nodes.get('gradeApply').disabled, true);
  change('curveOutput', '.75');
  await nodes.get('gradeApply').onclick();
  assert.equal(context.modified, 1);
  assert.equal(history.length, 1);
  assert.equal(calls[0].route, 'grade/check');
  assert.deepEqual(Object.keys(first.look), ['master', 'green', 'blue', 'midtones']);
  assert.deepEqual(first.look.midtones, [-.8, -.3]);
  for (const [channel, value] of Object.entries(expected)) assert.equal(first.look[channel][2], value);
  assert.equal(first.lutId, 'lut');
  assert.equal(first.lutStrength, .255);
});

test('outside-frame audition seeks into the clip and compares a neutral draft with the committed grade', async () => {
  const {context, first, history, calls, nodes, dialog} = fixture();
  context.playhead = 3;
  context.gradeDialog();
  assert.equal(nodes.get('gradePreview').disabled, true);
  assert.equal(nodes.get('gradeSeek').hidden, false);
  nodes.get('gradeReset').onclick();
  nodes.get('gradeSeek').onclick();
  await settle();
  assert.equal(calls[0].data.frame, 29);
  assert.deepEqual(calls[0].data.grade, {grade: 'neutral', look: {}, lutId: null, lutStrength: 1});
  assert.match(nodes.get('gradePreviewStatus').textContent, /^Draft grade/);
  nodes.get('gradeCompare').onclick();
  await settle();
  assert.equal(calls[1].data.frame, calls[0].data.frame);
  assert.deepEqual(calls[1].data.grade, plain(context.gradeValues(first)));
  assert.equal(nodes.get('gradeCompare').attrs['aria-pressed'], 'true');
  assert.match(nodes.get('gradePreviewStatus').textContent, /^Saved grade/);
  nodes.get('gradeCompare').onclick();
  assert.match(nodes.get('gradePreviewStatus').textContent, /^Draft grade/);
  assert.equal(calls.length, 2);
  nodes.get('gradeCancel').onclick();
  assert.equal(dialog().open, false);
  assert.equal(first.lutId, 'lut');
  assert.equal(context.modified, 0);
  assert.equal(history.length, 0);
});

test('audition queue discards obsolete responses, bounds queued work and permits retry', async () => {
  const {context} = fixture();
  const rendered = [], delivered = [], errors = [];
  const slow = deferred();
  const queue = context.createGradePreviewQueue(async job => {
    rendered.push(job.name);
    if (job.name === 'slow') await slow.promise;
    if (job.name === 'bad') throw Error('Render failed');
    return job.name;
  });
  const job = name => ({name, current: () => true, done: value => delivered.push(value), fail: error => errors.push(error.message)});
  queue.replace(job('slow'));
  queue.replace(job('skipped 1'));
  queue.replace(job('skipped 2'));
  queue.clear();
  queue.replace(job('bad'));
  assert.deepEqual(rendered, ['slow']);
  slow.resolve();
  await settle();
  assert.deepEqual(rendered, ['slow', 'bad']);
  assert.deepEqual(delivered, []);
  assert.deepEqual(errors, ['Render failed']);
  queue.replace(job('retry'));
  await settle();
  assert.deepEqual(delivered, ['retry']);
});

test('project-local grade paste rejects mixed targets before mutation and copies creative fields only', async () => {
  const {context, second, state, history, calls, messages} = fixture();
  context.copyColorGrade();
  context.ids = ['second', 'title'];
  await context.pasteColorGrade();
  assert.equal(calls.length, 0);
  assert.match(messages.at(-1), /only media/);
  context.ids = ['second'];
  delete state.luts.lut;
  await context.pasteColorGrade();
  assert.match(messages.at(-1), /missing project LUT/);
  state.luts.lut = {name: 'Patch.cube', size: 2};
  const before = structuredClone(second);
  await context.pasteColorGrade();
  assert.equal(history.length, 1);
  assert.deepEqual(calls[0].data.clipIds, ['second']);
  assert.deepEqual(plain(second), {...before, ...calls[0].data.grade});
  context.state = {...state, projectId: 'different'};
  await context.pasteColorGrade();
  assert.equal(history.length, 1);
  assert.match(messages.at(-1), /this project first/);
});

test('managed SDR presents a one-step clear remedy and preserves technical settings', async () => {
  const {context, first, state, history, nodes} = fixture();
  first.hdrExposure = 1.5;
  state.output.color = {output: 'sdr'};
  context.gradeDialog();
  assert.match(nodes.get('gradeCompatibility').textContent, /^Managed SDR/);
  assert.equal(nodes.get('gradeClear').hidden, false);
  assert.equal(nodes.has('gradePreset'), false);
  await nodes.get('gradeClear').onclick();
  assert.equal(history.length, 1);
  assert.equal(first.hdrExposure, 1.5);
  assert.equal(first.grade, 'neutral');
  assert.deepEqual(plain(first.look), {});
  assert.equal(first.lutId, null);
  assert.equal(first.lutStrength, undefined);
});

function prepareManaged({first, second, state}) {
  Object.assign(first, {grade: 'neutral', look: {}, lutId: null, hdrExposure: 1.5, contrast: 1.2});
  Object.assign(second, {kind: 'video', assetId: 'camera', inputColor: {profile: 'rec709', range: 'full'}});
  delete first.lutStrength;
  state.output.color = {output: 'sdr', sdrWhiteNits: 160};
}

test('managed curve validates, supports keyboard input, compares the same picture and commits in one edit', async () => {
  const f = fixture();
  prepareManaged(f);
  const {context, first, nodes, calls, history, change, dialog} = f;
  const before = structuredClone(first);
  context.gradeDialog();
  const enable = nodes.get('managedCurveEnabled');
  enable.checked = true;
  enable.onchange();
  change('managedCurve18', '73');
  assert.match(nodes.get('gradeCommitStatus').textContent, /4.5 to 72/);
  assert.equal(nodes.get('gradeApply').disabled, true);
  change('managedCurve18', '38');
  change('managedCurve100', '29');
  assert.match(nodes.get('gradeCommitStatus').textContent, /preceding output/);
  change('managedCurve100', '125.25');
  nodes.get('managedCurve100').onkeydown({key: 'ArrowUp', preventDefault() {}});
  change('managedCurve400', '320');
  nodes.get('gradePreview').onclick();
  await settle();
  nodes.get('gradeCompare').onclick();
  await settle();
  const grade = {version: 1, enabled: true, luminanceCurveNits: [38, 126.25, 320]};
  assert.deepEqual(calls[0].data.grade, {managedGrade: grade});
  assert.deepEqual(calls[1].data.grade.managedGrade, {version: 1, enabled: false, luminanceCurveNits: [18, 100, 400]});
  assert.equal(calls[0].data.frame, calls[1].data.frame);
  assert.deepEqual(first, before);
  await nodes.get('gradeApply').onclick();
  assert.equal(dialog().open, false);
  assert.equal(history.length, 1);
  assert.deepEqual(plain(first), {...before, managedGrade: grade});
});

test('projects retain dormant curves and reject clipboard reinterpretation', async () => {
  const f = fixture();
  const {context, first, second, state, nodes, messages, history, calls} = f;
  context.copyColorGrade();
  prepareManaged(f);
  context.ids = ['second'];
  await context.pasteColorGrade();
  assert.match(messages.at(-1), /same legacy or managed/);
  const grade = {enabled: true, version: 1, luminanceCurveNits: [18, 100.00000000001, 400]};
  first.managedGrade = grade;
  context.ids = ['first'];
  context.copyColorGrade();
  context.ids = ['second'];
  const before = structuredClone(second);
  await context.pasteColorGrade();
  assert.deepEqual(plain(second), {...before, managedGrade: grade});
  assert.equal(history.length, 1);
  const nested = {kind: 'sequence', children: [{type: 'video', clips: [first]}]};
  assert.equal(context.hasManagedGrade([{clips: [nested]}]), true);
  assert.equal(context.hasManagedGrade([{hidden: true, clips: [nested]}]), false);
  state.output.color = null;
  await context.pasteColorGrade();
  assert.match(messages.at(-1), /same legacy or managed/);
  context.gradeDialog();
  assert.equal(nodes.get('gradePreview').disabled, true);
  assert.equal(nodes.get('gradeCompare').disabled, true);
  assert.equal(nodes.get('gradeApply').disabled, true);
  nodes.get('managedCurveEnabled').checked = false;
  nodes.get('managedCurveEnabled').onchange();
  await nodes.get('gradeApply').onclick();
  assert.deepEqual(plain(second), {...before, managedGrade: {...grade, enabled: false}});
  assert.equal(calls.length, 2);
});

test('managed drafts ignore a stale completed render after project or draft changes', async () => {
  const f = fixture();
  prepareManaged(f);
  const {context, first, state, nodes, change, dialog} = f;
  const slow = deferred(), calls = [];
  context.request = async (route, method, data) => {
    calls.push(data);
    if (calls.length === 1) await slow.promise;
    return {...data, image: `frame-${data.grade.managedGrade.luminanceCurveNits[0]}`};
  };
  context.gradeDialog();
  change('managedCurve18', 38);
  nodes.get('gradePreview').onclick();
  await settle();
  change('managedCurve18', 49);
  nodes.get('gradePreview').onclick();
  assert.equal(calls.length, 1);
  slow.resolve();
  await settle();
  assert.equal(nodes.get('gradePreviewImage').src, 'frame-49');
  context.state = {...state, projectId: 'other'};
  context.gradeDialogContextChanged();
  assert.equal(dialog().open, false);
  assert.equal(first.managedGrade, undefined);
  assert.equal(context.modified, 0);
});

test('library import can survive closing the dialog without applying to a clip or a switched project', async () => {
  for (const switchProject of [false, true]) {
    const {context, first, state, nodes, dialog} = fixture();
    const started = deferred(), transfer = deferred();
    context.request = (route, method, body) => {
      assert.equal(route, 'lut/import');
      assert.equal(body.projectId, 'project');
      assert.equal(body.epoch, 5);
      started.resolve();
      return transfer.promise;
    };
    context.gradeDialog();
    const input = nodes.get('importLut');
    input.files = [{name: 'Portable.cube', size: 100, text: async () => 'cube data'}];
    input.onchange();
    const pending = nodes.get('gradeImport').onclick();
    await started.promise;
    dialog().close();
    if (switchProject) context.state = {...state, projectId: 'another', luts: {}};
    transfer.resolve({id: 'portable', name: 'Portable.cube', size: 2});
    await pending;
    assert.equal(first.lutId, 'lut');
    assert.equal(Boolean(context.state.luts.portable), !switchProject);
    assert.equal(context.modified, 0);
  }
});

test('grade table failures retry, and invalidated requests cannot later install their results', async () => {
  const {context, first, state, messages} = fixture();
  const payloads = [];
  const response = {ok: true, headers: new Map([['X-Grid-Size', '2']]), arrayBuffer: async () => new Uint8Array(24).buffer};
  const slow = deferred();
  const outcomes = [{ok: false, json: async () => ({error: 'Transform failed'})}, slow.promise, response];
  context.fetch = async (path, opts) => { payloads.push(JSON.parse(opts.body)); return outcomes.shift(); };
  const player = {};
  assert.equal(context.gradeTable(first, player), null);
  assert.equal(context.gradeTable(first, player), null);
  await settle();
  assert.deepEqual(messages, ['Transform failed']);
  assert.equal(context.gradeTable(first, player), null);
  assert.equal(payloads.length, 1);
  context.time = 2000;
  assert.equal(context.gradeTable(first, player), null);
  assert.equal(payloads.length, 2);
  context.invalidateGradeSession();
  slow.resolve(response);
  await settle();
  assert.equal(vm.runInContext('gradeCache.size', context), 0);
  context.state = {...state, projectId: 'different'};
  context.gradeTable({...first, lutStrength: 0}, player);
  await settle();
  const table = context.gradeTable({...first, lutStrength: 0}, player);
  assert.equal(table.data.length, 24);
  assert.equal(payloads[2].projectId, 'different');
  assert.equal(payloads[2].lutStrength, 0);
  assert.equal(context.gradeTable({grade: 'neutral', look: {}}, player), null);
  assert.equal(player.gradeLookup, null);
  assert.equal(payloads.length, 3);
});
