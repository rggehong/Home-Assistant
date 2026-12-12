const { test } = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
const source = (name) => fs.readFileSync(path.join(__dirname, '../app/static', name), 'utf8');
const tick = () => new Promise((resolve) => setImmediate(resolve));

// Run the actual UI handlers without bootstrapping a session or accessing devices.
function page(name) {
  const h5 = name === 'h5';
  const nodes = new Map();
  const timers = new Set();
  const calls = [];
  const makeNode = () => ({
    dataset: {},
    classList: { contains: () => false, add() {}, remove() {}, toggle() {} },
    style: { setProperty() {} },
    setAttribute(key, value) { this[key] = value; },
    removeAttribute(key) { delete this[key]; },
    setPointerCapture() {},
    getBoundingClientRect: () => ({ left: 0, top: 0, width: 100, height: 100 }),
    contains: () => false,
    querySelector: node,
    querySelectorAll: () => [],
    replaceChildren(...children) { this.children = children; },
    addEventListener(event, fn) { this[event] = fn; },
  });
  function node(selector) {
    if (!nodes.has(selector)) nodes.set(selector, makeNode());
    return nodes.get(selector);
  }
  const ctx = vm.createContext({
    document: {
      querySelector: node,
      querySelectorAll: (selector) => selector.startsWith('#controlView ')
        ? ['#powerButton', '#tempUp', '#fanSelect', '#sleepSwitch'].map(node) : [],
      createElement(tag) {
        const element = makeNode();
        if (tag === 'article') {
          element.controls = [makeNode(), makeNode(), makeNode()];
          element.querySelectorAll = () => element.controls;
        }
        return element;
      },
      addEventListener() {}, body: makeNode(),
    },
    sessionStorage: { getItem() { return null; } },
    setTimeout(fn) { timers.add(fn); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
  });
  vm.runInContext(source('request.js'), ctx);
  vm.runInContext(source(name + '.js').replace(/^initializeScheduleTime\(\);|^bootstrap\(\);/gm, ''), ctx);
  const data = vm.runInContext(h5 ? 'model' : 'state', ctx);
  data.devices = ['living', 'bedroom'].map((id) => ({
    id, room: id, power: id === 'living', online: true, target_temperature: 24,
    capabilities: { vertical_swing: [], horizontal_swing: [] },
  }));
  data.selectedId = 'living';
  for (const device of data.devices) {
    data.drafts.set(device.id, { temperature: 24 });
  }
  ctx.showToast = () => {};
  ctx.render = h5 ? () => { ctx.renderTabs(); ctx.renderDevice(); } : () => {};
  ctx.render();
  ctx.api = async (url, options) => {
    const id = url.split('/')[3];
    const body = JSON.parse(options.body);
    calls.push({ id, ...body });
    return { ...data.devices.find((device) => device.id === id), ...body };
  };
  function click(action) {
    if (h5) return node(action === 'power' ? '#powerButton' : '#tempUp').click();
    const card = { dataset: { id: 'living' }, querySelector: node };
    const button = { dataset: { action } };
    node('#deviceGrid').click({ target: { closest: (sel) => sel === 'button' ? button : card } });
  }
  function flush() {
    for (const fn of [...timers]) {
      timers.delete(fn);
      fn();
    }
  }
  return { click, node, calls, ctx, flush, data };
}

test('H5 changing rooms keeps each delayed adjustment on its original device', () => {
  const p = page('h5');
  p.click('temp-up');
  p.node('#roomTabs').children[1].click();
  p.click('temp-up');
  p.click('temp-up');
  p.flush();
  assert.deepEqual(p.calls, [
    { id: 'living', power: true, target_temperature: 24.5 },
    { id: 'bedroom', power: true, target_temperature: 25 },
  ]);
});

test('H5 silent refresh counts only online devices', async () => {
  const p = page('h5');
  p.data.devices[1].online = false;
  p.ctx.api = async () => p.data.devices;
  await p.ctx.loadAll(true, { silent: true });
  assert.equal(p.node('span').textContent, '1 台空调本地在线');
});

test('H5 blocks an offline dial, leaves navigation available and restores controls on another room', () => {
  const p = page('h5');
  p.data.devices[0].online = false;
  p.ctx.render();
  assert.equal(p.node('#roomTemperature').textContent, '离线 · 状态待确认');
  assert.equal(p.node('#targetTemperature').textContent, '—');
  assert.equal(p.node('#powerButton').disabled, true);
  assert.equal(p.node('#fanSelect').disabled, true);
  assert.equal(p.node('#sleepSwitch').disabled, true);
  for (const selector of ['#syncButton', '#scheduleTarget', '#tvPowerButton']) {
    assert.notEqual(p.node(selector).disabled, true);
  }
  const ring = p.node('#temperatureRing');
  assert.equal(ring['aria-disabled'], 'true');
  assert.equal(ring.tabIndex, -1);
  ring.keydown({ key: 'End', preventDefault() {} });
  ring.pointerdown({ pointerId: 1, clientX: 100, clientY: 50, preventDefault() {} });
  ring.pointerup({ pointerId: 1 });
  p.flush();
  assert.equal(p.data.drafts.get('living').temperature, 24);
  assert.deepEqual(p.calls, []);
  p.node('#roomTabs').children[1].click();
  assert.equal(ring['aria-disabled'], 'false');
  assert.equal(ring.tabIndex, 0);
  assert.equal(p.node('#powerButton').disabled, false);
  assert.equal(p.node('#targetTemperature').textContent, '24');
  p.click('power');
  assert.deepEqual(p.calls, [{ id: 'bedroom', power: true }]);
});

test('H5 cancels an in-progress dial gesture if a refresh detects disconnection', async () => {
  const p = page('h5');
  const ring = p.node('#temperatureRing');
  ring.pointerdown({ pointerId: 2, clientX: 100, clientY: 50, preventDefault() {} });
  assert.notEqual(p.data.drafts.get('living').temperature, 24);
  const api = p.ctx.api;
  p.ctx.api = async () => p.data.devices;
  for (const online of [false, true]) {
    p.data.devices[0].online = online;
    await p.ctx.loadAll(true, { silent: true });
  }
  p.ctx.api = api;
  ring.pointerup({ pointerId: 2 });
  p.flush();
  assert.equal(p.data.drafts.get('living').temperature, 24);
  assert.deepEqual(p.calls, []);
});

test('Desktop marks only the offline card unavailable without showing cached power or temperature', () => {
  const p = page('app');
  p.data.devices[0].online = false;
  const card = p.ctx.createCard(p.data.devices[0]);
  assert.match(card.innerHTML, /离线 · 状态待确认/);
  assert.doesNotMatch(card.className, /is-on/);
  assert.match(card.innerHTML, /class="temp-value">—</);
  assert.ok(card.controls.every((button) => button.disabled));
  assert.ok(p.ctx.createCard(p.data.devices[1]).controls.every((button) => !button.disabled));
});

for (const name of ['h5', 'app']) {
  test(name + ': offline ignores clicks, inputs and queued writes, legacy devices remain usable', async () => {
    const p = page(name);
    p.data.devices[0].online = false;
    p.click('temp-up');
    p.click('power');
    if (name === 'h5') {
      p.node('#fanSelect').change({ target: { value: 'high' } });
    } else {
      p.node('#deviceGrid').change({ target: {
        dataset: { field: 'fan' }, value: 'high', closest: () => ({ dataset: { id: 'living' } }),
      } });
    }
    p.flush();
    await p.ctx.writeClimateCommand('living', { power: true });
    assert.deepEqual(p.calls, []);
    assert.deepEqual(p.data.drafts.get('living'), { temperature: 24 });
    delete p.data.devices[0].online;
    p.ctx.render();
    p.click('power');
    assert.deepEqual(p.calls, [{ id: 'living', power: false }]);
  });

  test(name + ': losing connectivity drops a delayed temperature write even after a quick reconnect', async () => {
    const p = page(name);
    p.click('temp-up');
    const api = p.ctx.api;
    p.ctx.api = async () => p.data.devices;
    for (const online of [false, true]) {
      p.data.devices[0].online = online;
      await p.ctx.loadAll(true, { silent: true, secondary: false });
    }
    p.ctx.api = api;
    p.flush();
    assert.deepEqual(p.calls, []);
    assert.equal(p.data.drafts.get('living').temperature, 24);
  });

  test(name + ': an unconfirmed command rolls the draft back to the last reading', async () => {
    const p = page(name);
    p.ctx.api = async () => { throw new Error('No confirmation'); };
    p.click('temp-up');
    p.flush();
    await tick();
    assert.equal(p.data.drafts.get('living').temperature, 24);
  });

  test(name + ': power-off cancels a delayed temperature change', () => {
    const p = page(name);
    p.click('temp-up');
    p.click('power');
    p.flush();
    assert.deepEqual(p.calls, [{ id: 'living', power: false }]);
  });

  test(name + ': power-off follows an in-flight adjustment and drops any unsent one', async () => {
    const p = page(name);
    const api = p.ctx.api;
    let release;
    p.ctx.api = async (...args) => {
      const result = api(...args);
      if (p.calls.length === 1) await new Promise((resolve) => { release = resolve; });
      return result;
    };
    p.click('temp-up');
    p.flush();
    p.click('temp-up');
    p.flush();
    p.click('power');
    assert.equal(p.calls.length, 1);
    release();
    await tick();
    assert.deepEqual(p.calls, [
      { id: 'living', power: true, target_temperature: 24.5 },
      { id: 'living', power: false },
    ]);
    assert.equal(p.data.devices[0].power, false);
  });

  test(name + ': a slow AC receives only the last queued temperature', async () => {
    const p = page(name);
    for (let n = 0; n < 3; n++) {
      p.click('temp-up');
      p.flush();
    }
    await tick();
    assert.deepEqual(p.calls.map((c) => c.target_temperature), [24.5, 25.5]);
  });

  test(name + ': an older status refresh cannot undo a power change', async () => {
    const p = page(name);
    let release;
    const api = p.ctx.api;
    p.ctx.api = (url, opts) => url.includes('?refresh')
      ? new Promise((resolve) => { release = () => resolve([{ id: 'living', power: true }]); })
      : api(url, opts);
    const refresh = p.ctx.loadAll(true, { silent: true, secondary: false });
    p.click('power');
    await tick();
    release();
    await refresh;
    assert.equal(p.data.devices[0].power, false);
  });
}
