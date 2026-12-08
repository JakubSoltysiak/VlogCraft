const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');

const source = readFileSync('web/animation.js', 'utf8');

function fixture({open = false, groupOpen = true, inspectorHidden = false} = {}) {
  const clip = {kind: 'title', start: 2, end: 4, position: 5, speed: 1,
    keys: {x: [{time: 2, value: -.5, mode: 'linear'}, {time: 4, value: .5, mode: 'linear'}]}};
  const workspace = {hidden: inspectorHidden};
  const group = {open: groupOpen, addEventListener(type, listener) { this[type] = listener; }};
  const reads = {context: 0, stroke: 0, points: 0};
  const actions = {seeks: [], inspector: 0, focused: 0};
  const context2d = {
    fillRect() {}, beginPath() {}, moveTo() {},
    lineTo() { reads.points++; },
    stroke() { reads.stroke++; },
  };
  const plot = {
    width: 384, height: 96,
    getContext() { reads.context++; return context2d; },
    getBoundingClientRect() { assert.fail('Graph setup must not read layout'); },
    focus() { actions.focused++; },
  };
  const panel = {
    open, isConnected: true, parentElement: {closest: () => group},
    querySelector: () => plot,
    closest(selector) {
      if (selector === '.workspace') return workspace;
      assert.equal(selector, 'details:not([open]), .inspector-closed, [hidden]');
      return this.open && group.open && !workspace.hidden ? null : this;
    },
  };
  const nodes = {animationPanel: panel, curvePlot: plot, curveProperty: {}, curveKeyList: {},
    curveMode: {}, keySet: {}, keyRemove: {}, curveCopy: {}, curvePaste: {}};
  const observers = [];
  const sessionStorage = {curvesOpen: open ? 'yes' : 'no'};
  const context = vm.createContext({
    $: id => nodes[id], sel: () => ({clip, track: {}}), state: {output: {}},
    round: n => n, sessionStorage, playhead: 6, endOf: () => 7, sequenceRate: () => 30,
    seek: time => actions.seeks.push(time), renderInspector: () => actions.inspector++,
    MutationObserver: class {
      constructor(notify) { this.notify = notify; observers.push(this); }
      observe(node, options) {
        assert.equal(node, workspace);
        assert.equal(options.attributes, true);
        assert.deepEqual(Array.from(options.attributeFilter), ['class']);
      }
    },
  });
  vm.runInContext(source, context);
  context.bindAnimation();
  return {context, nodes, panel, group, workspace, plot, reads, actions, observers, sessionStorage, clip};
}

test('a collapsed animation panel retains its handlers and draws once when opened', () => {
  const {context, nodes, panel, plot, clip, reads, actions, sessionStorage} = fixture();
  assert.equal(reads.context, 0);
  assert.equal(typeof nodes.keySet.onclick, 'function');
  assert.equal(typeof nodes.curveCopy.onclick, 'function');
  assert.equal(typeof plot.onclick, 'function');
  assert.equal(typeof plot.onkeydown, 'function');

  panel.open = true;
  panel.ontoggle();
  assert.equal(sessionStorage.curvesOpen, 'yes');
  assert.match(context.animationControls(clip), /<details id="animationPanel" open>/);
  assert.deepEqual(reads, {context: 1, stroke: 1, points: 383});
  let prevented = false;
  plot.onkeydown({key: 'End', preventDefault() { prevented = true; }});
  assert.equal(prevented, true);
  assert.deepEqual(actions, {seeks: [7], inspector: 1, focused: 1});

  panel.open = false;
  panel.ontoggle();
  assert.equal(sessionStorage.curvesOpen, 'no');
  panel.open = true;
  panel.ontoggle();
  assert.equal(reads.context, 1);
});

test('a restored open panel waits for both the group and the Inspector to show', () => {
  const {panel, group, workspace, reads, observers, sessionStorage} =
    fixture({open: true, groupOpen: false, inspectorHidden: true});
  assert.equal(reads.context, 0);
  workspace.hidden = false;
  observers[0].notify();
  assert.equal(reads.context, 0);
  group.open = true;
  group.toggle();
  assert.equal(reads.context, 1);
  panel.isConnected = false;
  panel.open = false;
  panel.ontoggle();
  assert.equal(sessionStorage.curvesOpen, 'yes');
});

test('a visible open panel draws immediately and a hidden Inspector draws when revealed', () => {
  assert.equal(fixture({open: true}).reads.context, 1);
  const {workspace, reads, observers} = fixture({open: true, inspectorHidden: true});
  assert.equal(reads.context, 0);
  workspace.hidden = false;
  observers[0].notify();
  assert.equal(reads.context, 1);
});
