const {test} = require('node:test');
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');

const source = readFileSync('web/app.js', 'utf8');
const app = source.slice(0, source.lastIndexOf('\n(async()=>{setup()'));

function fixture() {
  const document = {activeElement: null};
  const nodes = new Map();
  const control = () => ({
    tabIndex: 0, disabled: false, isConnected: true, attrs: {},
    focus() { document.activeElement = this; },
    setAttribute(name, value) { this.attrs[name] = value; },
    matches(selector) { return selector === ':disabled' && this.disabled; },
    getClientRects() { return this.hidden ? [] : [{}]; },
  });
  const modal = Object.assign(control(), {id: 'dialog', hidden: true});
  const first = control(), last = control(), disabled = control();
  disabled.disabled = true;
  modal.querySelector = () => first;
  modal.querySelectorAll = () => [first, last, disabled];
  nodes.set(modal.id, modal);
  const trigger = control(), preexisting = {...control(), inert: true};
  document.activeElement = trigger;
  document.getElementById = id => nodes.get(id);
  document.body = {
    children: [trigger, modal, preexisting],
    append(dialog) { this.children.push(dialog); },
  };
  let latest;
  document.createElement = () => {
    const form = {}, cancel = control(), input = Object.assign(control(), {
      select() { this.selected = true; },
      setCustomValidity(message) { this.validityMessage = message; },
      reportValidity() { this.reported = true; },
    });
    latest = Object.assign(control(), {
      input, cancel, form,
      showModal() {
        this.open = true;
        (this.querySelector('input') || cancel).focus();
      },
      close() {
        this.open = false;
        this.onclose();
      },
      remove() {
        this.isConnected = false;
        document.body.children = document.body.children.filter(node => node !== this);
      },
      querySelector(selector) {
        if (selector === 'input') return this.innerHTML.includes('<input ') ? input : null;
        return selector === 'form' ? form : cancel;
      },
    });
    return latest;
  };
  const context = vm.createContext({document});
  vm.runInContext(app, context);
  return {context, document, nodes, modal, first, last, trigger, preexisting, decision: () => latest};
}

function key(key, shiftKey = false) {
  return {key, shiftKey, preventDefault() { this.prevented = true; }};
}

test('a decision resolves only after an explicit submit and restores focus on dismissal', async () => {
  const {context, document, decision, trigger} = fixture();
  const options = {title: 'Replace export?', message: 'A & B.mp4', action: 'Replace MP4', danger: true};
  const attempted = context.askEditor(options), first = decision();
  assert.equal(first.attrs['aria-labelledby'], 'decisionTitle');
  assert.match(first.innerHTML, /A &amp; B\.mp4/);
  assert.equal(document.activeElement, first.cancel);
  assert.equal(await context.askEditor(options), null);
  first.close();
  assert.equal(await attempted, null);
  assert.equal(document.activeElement, trigger);
  assert.equal(first.isConnected, false);

  const approved = context.askEditor(options);
  decision().form.onsubmit(key('Enter'));
  assert.equal(await approved, true);
  assert.equal(document.activeElement, trigger);
});

test('track names select the current value and reject whitespace before resolving a rename', async () => {
  const {context, document, decision, trigger} = fixture();
  const pending = context.askEditor({title: 'Rename track', action: 'Rename',
    field: {label: 'Track name', value: 'Original name', maxLength: 90}});
  const {form, input} = decision();
  assert.equal(document.activeElement, input);
  assert.equal(input.selected, true);
  assert.equal(input.value, 'Original name');
  input.value = '   ';
  form.onsubmit(key('Enter'));
  assert.equal(input.reported, true);
  assert.equal(decision().open, true);
  input.value = '  Dialogue  ';
  input.oninput();
  assert.equal(input.validityMessage, '');
  form.onsubmit(key('Enter'));
  assert.equal(await pending, 'Dialogue');
  assert.equal(document.activeElement, trigger);
});

test('editor overlays contain tab focus and restore the trigger and background state on Escape', () => {
  const {context, document, modal, first, last, trigger, preexisting} = fixture();
  context.openModal(modal.id);
  assert.equal(modal.hidden, false);
  assert.equal(trigger.inert, true);
  assert.equal(document.activeElement, first);
  const backTab = key('Tab', true);
  context.handleModalKey(backTab, modal);
  assert.equal(backTab.prevented, true);
  assert.equal(document.activeElement, last);
  context.handleModalKey(key('Tab'), modal);
  assert.equal(document.activeElement, first);
  context.handleModalKey(key('Escape'), modal);
  assert.equal(modal.hidden, true);
  assert.equal(trigger.inert, false);
  assert.equal(preexisting.inert, true);
  assert.equal(document.activeElement, trigger);
});

test('AI approval cannot apply a proposal changed while the decision was open', async () => {
  const {context, nodes, decision} = fixture();
  const proposal = {value: '{"summary":"approved"}'};
  nodes.set('proposalJson', proposal);
  context.flushSave = () => assert.fail('A stale decision reached the save path');
  context.request = () => assert.fail('A stale decision reached the AI route');
  vm.runInContext(`
    state={projectId:'current'};
    proposalToken='reviewed';
    proposalSnapshot=$('proposalJson').value;
  `, context);
  const pending = context.applyAi();
  proposal.value = '{"summary":"changed"}';
  decision().form.onsubmit(key('Enter'));
  await pending;
  assert.equal(vm.runInContext('aiWritePending', context), false);
});
