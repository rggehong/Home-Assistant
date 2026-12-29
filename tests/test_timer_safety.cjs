const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const read = name => fs.readFileSync(path.join(__dirname, '../app/static', name), 'utf8');
const plugId = 'mijia-plug-3';
const bathId = 'aupu-q360a-pro';
const flush = () => new Promise(resolve => setImmediate(resolve));

// Exercise the real handlers, including quick times and requestSubmit, with no browser or devices.
function setup() {
  const nodes = new Map();
  function element() {
    const events = {};
    const classes = new Set();
    return {
      value: '', dataset: {}, options: [], disabled: false,
      get selectedOptions() { return this.options.filter(option => option.value === this.value); },
      replaceChildren(...children) { this.options = children; },
      classList: {
        contains: key => classes.has(key),
        add: key => classes.add(key),
        remove: key => classes.delete(key),
        toggle: (key, enabled) => enabled ? classes.add(key) : classes.delete(key),
      },
      addEventListener(type, fn) { events[type] = fn; },
      trigger(type, target = this) { return events[type]({ target, preventDefault() {} }); },
      requestSubmit() { return this.trigger('submit'); },
      querySelector: selector => node(selector),
      querySelectorAll: () => [quick, submit],
      append() {}, setAttribute() {},
    };
  }
  function node(id) {
    if (!nodes.has(id)) nodes.set(id, element());
    return nodes.get(id);
  }
  const quick = node('[data-schedule-delay]');
  quick.dataset.scheduleDelay = '30';
  const submit = node('#scheduleForm [type="submit"]');
  const document = {
    body: element(), createElement: element, querySelector: node, addEventListener() {},
    querySelectorAll: selector => selector === '[data-schedule-delay]' ? [quick] : [],
  };
  const context = vm.createContext({
    document, sessionStorage: { getItem() {} }, setTimeout() {}, clearTimeout() {},
  });
  context.window = context;
  vm.runInContext(read('request.js'), context);
  vm.runInContext(read('h5.js').replace(/^bootstrap\(\);$/m, ''), context);
  const model = vm.runInContext('model', context);
  const device = { configured: true, online: true, mode: 2, modes: [{ value: 2, label: '强暖风' }] };
  const plug = { configured: true, online: true, on: false };
  const reads = { '/api/plug': plug, '/api/tv': {}, '/api/aupu': device, '/api/schedules': [] };
  const writes = [];
  const schedule = {
    id: 'timer', device_id: bathId, status: 'pending', action: 'off', command: { mode: 0 },
    label: '浴霸强暖风 30分钟后自动关闭 · 模式2', run_at: new Date().toISOString(),
  };
  context.api = async (url, options = {}) => {
    if (!options.method) return reads[url];
    const body = JSON.parse(options.body);
    writes.push({ url, body });
    if (url === '/api/aupu/timed-mode') return { device, schedule };
    if (url === '/api/aupu/command') return { ...device, ...body };
    return { ...body, id: 'created', status: 'pending' };
  };
  model.devices = [{ id: 'living', room: '客厅' }];
  model.selectedId = 'living';
  model.plug = plug;
  model.aupu = device;
  context.renderScheduleTargets();
  const target = node('#scheduleTarget');
  const action = node('#scheduleAction');
  action.value = 'off';
  function choose(id) { target.value = id; target.trigger('change'); }
  function timed() {
    node('#aupuModes').trigger('click', {
      closest: selector => selector.includes('data-aupu-timer') ? { dataset: { aupuTimer: 'mode:2' } } : null,
    });
  }
  return { context, model, node, quick, submit, target, action, choose, timed, writes, reads };
}

test('plug shortcut cannot schedule the previous AC while TV status is delayed', async () => {
  const { node, quick, submit, target, action, writes, reads } = setup();
  let resolve;
  reads['/api/tv'] = new Promise(done => { resolve = done; });
  node('#plugScheduleButton').trigger('click');
  assert.equal(target.value, plugId);
  assert.ok(submit.disabled && quick.disabled);
  quick.trigger('click');
  await node('#scheduleForm').requestSubmit();
  assert.equal(writes.length, 0);
  resolve({});
  await flush();
  assert.equal(action.value, 'on');
  assert.equal(quick.disabled, false);
  quick.trigger('click');
  quick.trigger('click');
  await flush();
  assert.equal(writes.length, 1);
  assert.equal(writes[0].body.device_id, plugId);
  assert.equal(writes[0].body.action, 'on');
});

test('offline plug does not use cached power or default to an AC; refresh can recover', async () => {
  const { node, quick, target, action, writes, reads, context } = setup();
  reads['/api/plug'] = Promise.reject(new Error('offline'));
  node('#plugScheduleButton').trigger('click');
  await flush();
  assert.equal(target.value, plugId);
  assert.ok(quick.disabled);
  await node('#scheduleForm').requestSubmit();
  assert.equal(writes.length, 0);
  reads['/api/plug'] = { configured: true, online: true, on: true };
  await context.loadViewData('schedule');
  assert.equal(action.value, 'off');
  assert.equal(quick.disabled, false);
  reads['/api/plug'] = { configured: false };
  await context.loadViewData('schedule');
  assert.equal(target.value, plugId);
  assert.ok(quick.disabled);
});

test('a previous refresh cannot override a fresh plug shortcut or a later manual choice', async () => {
  const { node, context, target, action, choose, reads } = setup();
  let resolve;
  reads['/api/tv'] = new Promise(done => { resolve = done; });
  const previousVisit = context.switchView('schedule');
  await context.switchView('control');
  reads['/api/tv'] = {};
  reads['/api/plug'] = { configured: true, online: true, on: true };
  node('#plugScheduleButton').trigger('click');
  await flush();
  assert.equal(target.value, plugId);
  assert.equal(action.value, 'off');
  choose('living');
  action.value = 'on';
  resolve({});
  await previousVisit;
  assert.equal(target.value, 'living');
  assert.equal(action.value, 'on');
});

test('generic heater timer forces standby; selecting another device restores the power choice', async () => {
  const { node, context, choose, action, writes } = setup();
  await context.switchView('schedule');
  action.value = 'on';
  choose(bathId);
  assert.ok(action.disabled);
  assert.equal(action.value, 'off');
  assert.match(node('#toast').textContent, /仅支持定时关机/);
  action.value = 'on';
  await node('#scheduleForm').requestSubmit();
  assert.equal(writes.length, 0);
  action.value = 'off';
  await node('#scheduleForm').requestSubmit();
  assert.deepEqual(writes[0].body.command, { mode: 0 });
  assert.equal(writes[0].body.action, 'off');
  choose('living');
  assert.equal(action.disabled, false);
  assert.equal(node('option[value="on"]').disabled, false);
});

test('30-minute mode uses one atomic request, replaces old heater timers and preserves other devices', async () => {
  const { timed, context, writes, model, node } = setup();
  model.schedules = [bathId, plugId].map(device_id => ({ device_id, status: 'pending', id: device_id }));
  timed();
  timed();
  await flush();
  assert.deepEqual(writes, [{ url: '/api/aupu/timed-mode', body: { mode: 2 } }]);
  assert.equal(model.aupuTimers.get('mode:2'), 'timer');
  assert.match(node('#toast').textContent, /30分钟后自动关闭/);
  await context.sendAupuCommand({ mode: 0 });
  assert.equal(writes[1].url, '/api/aupu/command');
  assert.deepEqual(Array.from(model.schedules, row => row.device_id), [plugId]);
});

test('failed or incomplete timed-mode replies never report success or retry plain heat', async () => {
  for (const failed of [true, false]) {
    const { node, context, timed, model } = setup();
    const calls = [];
    context.api = async url => {
      calls.push(url);
      if (failed) throw new Error('timeout');
      return { device: model.aupu };
    };
    timed();
    await flush();
    assert.deepEqual(calls, ['/api/aupu/timed-mode']);
    assert.match(node('#toast').textContent, /未确认.*浴霸.*自动关闭/);
    assert.equal(model.schedules.length, 0);
    assert.equal(node('#aupuView').classList.contains('is-busy'), false);
  }
});
