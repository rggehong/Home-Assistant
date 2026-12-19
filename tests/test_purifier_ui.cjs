const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = file => fs.readFileSync(path.join(__dirname, '../app/static', file), 'utf8');
const matched = {
  configured: true, online: true, state: 'connected', room: '厨房',
  reported_at: '2026-11-30 21:40:52', updated_at: Date.now() / 1000,
  metrics: [{ key: 'clean_tds', label: '净水 TDS', value: 0, unit: 'ppm' }],
};

// Mount each page's actual bootstrap, refresh and login handlers with no network or browser.
async function page(mobile) {
  const nodes = new Map();
  function node() {
    return {
      dataset: {}, value: '', textContent: '', children: [],
      addEventListener(type, callback) { this[type + 'Event'] = callback; },
      showModal() { this.open = true; },
      close() { this.open = false; this.closeEvent?.(); },
      append(...elements) { this.children.push(...elements); },
      replaceChildren(...elements) { this.children = elements; },
      querySelector: find,
    };
  }
  function find(selector) {
    if (!nodes.has(selector)) nodes.set(selector, node());
    return nodes.get(selector);
  }
  const ctx = vm.createContext({
    document: {
      querySelector: find, querySelectorAll: () => [], createElement: node,
      body: { dataset: { view: 'purifier' } }, addEventListener() {},
    },
    sessionStorage: { getItem() {} }, setTimeout() {}, clearTimeout() {},
  });
  const html = source(mobile ? 'h5.html' : 'index.html');
  assert.doesNotMatch(html, /192\.168\.0\.138|[Pp]urifierDetail/);
  for (const [, file] of html.matchAll(/<script src="\/static\/(\w+\.js)\?v=/g)) {
    vm.runInContext(source(file).replace(/^initializeScheduleTime\(\);|^bootstrap\(\);/gm, ''), ctx);
  }
  const toasts = [];
  const responses = {};
  const calls = [];
  const confirmations = [];
  let confirmed = true;
  ctx.window = { confirm: message => { confirmations.push(message); return confirmed; } };
  ctx.api = async (route, options = {}) => {
    calls.push({ route, method: options.method || "GET", body: options.body && JSON.parse(options.body) });
    if (responses[route] instanceof Error) throw responses[route];
    return responses[route];
  };
  ctx.showToast = msg => toasts.push(msg);
  ctx.loadAll = ctx.startDesktopRealtimeRefresh = ctx.scheduleRealtimeRefresh = () => {};
  responses['/api/purifier'] = { state: 'unconfigured' };
  await ctx.bootstrap();
  const part = name => {
    const id = (mobile ? 'purifier' : 'desktopPurifier') + name;
    assert.ok(html.includes('id="' + id + '"'), id);
    return find('#' + id);
  };
  async function read(value) {
    responses['/api/purifier'] = value;
    if (mobile) await ctx.loadViewData('purifier');
    else await ctx.loadSecondaryData(['purifier']);
  }
  async function login(value) {
    responses['/api/purifier/login'] = value;
    part(mobile ? 'SetupButton' : 'Setup').clickEvent();
    part('Mobile').value = '13000000000';
    part('Captcha').value = '1234';
    await part('SetupForm').submitEvent({ preventDefault() {} });
  }
  return {
    part, read, login, toasts, calls, confirmations, responses,
    confirm: answer => { confirmed = answer; },
    setClock: now => { ctx.Date = class extends Date { static now() { return now; } }; },
  };
}

for (const mobile of [true, false]) {
  const prefix = mobile ? 'H5' : 'Web';
  test(prefix + ': zero readings survive; use device time and mark stale data', async () => {
    const { part, read } = await page(mobile);
    await read({ ...matched, metrics: [
      ...matched.metrics, { label: '水温', value: null }, { label: '耗材', value: '' },
    ] });
    assert.equal(part('Metrics').children.length, 1);
    assert.equal(part('Metrics').children[0].children[1].textContent, '0');
    assert.match(part('Time').textContent, /设备上报 2026-11-30 21:40:52/);
    await read({ ...matched, report_delayed: true });
    assert.match(part('Hint').textContent, /未更新/);
    for (const value of [{ ...matched, stale: true }, new Error('network')]) {
      await read(value);
      assert.equal(part('Metrics').hidden, false);
      assert.match(part('Status').textContent, /缓存/);
      assert.doesNotMatch(part('Status').textContent, /在线/);
    }
    await read({ ...matched, updated_at: Date.now() / 1000 - 301 });
    await read(new Error('network'));
    assert.equal(part('Metrics').hidden, true);
    await read({ ...matched, state: 'auth_expired' });
    assert.equal(part('Metrics').hidden, true);
    assert.equal(part('Identity').textContent, '');
    assert.match(part('Status').textContent, /过期/);
  });

  test(prefix + ': a late GET cannot overwrite a new login, and authorization alone is not online', async () => {
    const { part, read, login, toasts } = await page(mobile);
    let finish;
    const slow = read(new Promise(resolve => { finish = resolve; }));
    await login({ configured: true, online: null, state: 'not_found' });
    finish(matched);
    await slow;
    assert.match(part('Status').textContent, /未匹配/);
    assert.match(toasts[0], /未匹配/);
    assert.equal(part('Captcha').value, '');
    assert.equal(part('Metrics').hidden, true);
    for (const state of ['unknown', 'offline', 'ambiguous', 'family_required', 'unavailable']) {
      await login({ configured: true, online: null, state });
      assert.doesNotMatch(toasts.at(-1), /在线|已连接/);
    }
    await login(matched);
    assert.match(toasts.at(-1), /设备在线/);
  });

  const ready = { ...matched, control: { heating: false, can_write: true } };
  const heated = { ...matched, control: { heating: true, can_write: true } };
  const adjustable = { ...matched, control: { ...heated.control,
    keep_warm: { value: 80, can_write: true }, refill: { value: "smart", can_write: true },
  } };

  test(prefix + ': heating is hidden without capability and disabled when not writable', async () => {
    const { part, read, calls } = await page(mobile);
    assert.equal(part('Heating').disabled, true);
    await read(matched);
    assert.equal(part('Control').hidden, true);
    for (const blocked of [
      { ...ready, stale: true }, { ...ready, online: false }, { ...ready, error: 'failed' },
      { ...ready, control: { ...ready.control, pending: true } },
      { ...ready, control: { ...ready.control, can_write: false, reason: '权限不足' } },
    ]) {
      await read(blocked);
      assert.equal(part('Heating').disabled, true);
      await part('Heating').clickEvent();
    }
    assert.equal(part('HeatingHint').textContent, '权限不足');
    assert.equal(calls.filter(c => c.method === 'POST').length, 0);
  });

  test(prefix + ': enabling heating requires confirmation; only one command and real readback', async () => {
    const { part, read, calls, confirm, confirmations, responses } = await page(mobile);
    const button = part('Heating');
    await read(ready);
    assert.equal(part('Control').hidden, false);
    assert.equal(button.textContent, '开启加热');
    confirm(false);
    await button.clickEvent();
    assert.equal(calls.filter(c => c.method === 'POST').length, 0);
    assert.match(confirmations[0], /不出水/);

    let finishRead;
    const lateRead = read(new Promise(resolve => { finishRead = resolve; }));
    confirm(true);
    let finishCommand;
    responses['/api/purifier/command'] = new Promise(resolve => { finishCommand = resolve; });
    const writing = button.clickEvent();
    assert.equal(button.disabled, true);
    await button.clickEvent();
    await part('SetupForm').submitEvent({ preventDefault() {} });
    assert.deepEqual(calls.filter(c => c.method === 'POST'), [
      { route: '/api/purifier/command', method: 'POST', body: { heating: true } },
    ]);
    finishCommand({ result: 'confirmed', status: heated });
    await writing;
    finishRead(ready);
    await lateRead;
    assert.equal(button.textContent, '关闭加热');
    assert.equal(part('HeatingState').textContent, '已开启');
    assert.match(part('HeatingHint').textContent, /设备已确认/);

    responses['/api/purifier/command'] = { result: 'unconfirmed', status: heated };
    await button.clickEvent();
    assert.equal(confirmations.length, 2);
    assert.deepEqual(calls.at(-1).body, { heating: false });
    assert.equal(button.textContent, '关闭加热');
    assert.match(part('HeatingHint').textContent, /待确认/);
    assert.equal(button.disabled, true);
    const posts = calls.filter(c => c.method === 'POST').length;
    await button.clickEvent();
    assert.equal(calls.filter(c => c.method === 'POST').length, posts);
    await read(heated);
    assert.equal(button.disabled, false);
  });

  test(prefix + ': network error triggers only a read; old page data cannot trigger a command', async () => {
    const { part, read, calls, responses, setClock } = await page(mobile);
    const button = part('Heating');
    await read(ready);
    const expired = Date.now() + 121_000;
    setClock(expired);
    await button.clickEvent();
    assert.equal(calls.filter(c => c.method === 'POST').length, 0);
    assert.equal(calls.at(-1).route, '/api/purifier');
    responses['/api/purifier/command'] = new Error('connection dropped');
    responses['/api/purifier'] = heated;
    await button.clickEvent();
    assert.deepEqual(calls.slice(-2).map(c => [c.route, c.method]), [
      ['/api/purifier/command', 'POST'],
      ['/api/purifier', 'GET'],
    ]);
    assert.equal(button.textContent, '关闭加热');
    assert.match(part('HeatingHint').textContent, /未确认/);
  });

  test(prefix + ': unsupported settings stay hidden and cannot be written without heating enabled', async () => {
    const { part, read, calls } = await page(mobile);
    await read(heated);
    assert.equal(part('WarmControl').hidden, true);
    assert.equal(part('RefillControl').hidden, true);
    await read({ ...adjustable, control: { ...adjustable.control, heating: false } });
    assert.equal(part('WarmValue').disabled, true);
    assert.equal(part('RefillValue').disabled, true);
    assert.match(part('RefillHint').textContent, /请先开启加热/);
    await part('WarmApply').clickEvent();
    await part('RefillApply').clickEvent();
    assert.equal(calls.filter(c => c.method === 'POST').length, 0);
  });

  test(prefix + ': explicit confirmation sends only the selected setting and accepts readback', async () => {
    const { part, read, calls, confirmations, confirm, responses } = await page(mobile);
    await read(adjustable);
    assert.match(part('WarmState').textContent, /80℃/);
    assert.match(part('RefillHint').textContent, /只更改补水策略/);
    assert.equal(part('WarmApply').disabled, true);
    part('WarmValue').value = '90';
    part('WarmValue').changeEvent();
    await read(adjustable);  // Polling must not erase a pending, unsent selection.
    assert.equal(part('WarmValue').value, '90');
    assert.equal(part('WarmApply').disabled, false);
    assert.equal(calls.filter(c => c.method === 'POST').length, 0);
    confirm(false);
    await part('WarmApply').clickEvent();
    assert.equal(calls.filter(c => c.method === 'POST').length, 0);
    const warm = { ...adjustable, control: {
      ...adjustable.control, keep_warm: { value: 90, can_write: true },
    } };
    confirm(true);
    responses['/api/purifier/command'] = { result: 'confirmed', status: warm };
    await part('WarmApply').clickEvent();
    assert.match(part('WarmHint').textContent, /设备已确认保温温度：90℃/);
    assert.match(part('WarmState').textContent, /90℃/);
    assert.deepEqual(calls.at(-1).body, { keep_warm: 90 });
    assert.match(confirmations.at(-1), /90℃.*不出水/);
    part('RefillValue').value = 'empty_tank';
    part('RefillValue').changeEvent();
    responses['/api/purifier/command'] = { result: 'confirmed', status: { ...warm, control: {
      ...warm.control, refill: { value: 'empty_tank', can_write: true },
    } } };
    await part('RefillApply').clickEvent();
    assert.deepEqual(calls.at(-1).body, { refill: 'empty_tank' });
    assert.match(part('RefillState').textContent, /空胆补水/);
    assert.match(confirmations.at(-1), /只更改补水策略/);
  });

  test(prefix + ': unresolved setting write locks all controls and does not resend', async () => {
    const { part, read, calls, responses } = await page(mobile);
    await read(adjustable);
    part('RefillValue').value = 'empty_tank';
    part('RefillValue').changeEvent();
    responses['/api/purifier/command'] = { result: 'unconfirmed', status: adjustable };
    await part('RefillApply').clickEvent();
    assert.equal(part('WarmValue').disabled, true);
    assert.equal(part('Heating').disabled, true);
    assert.equal(part('RefillApply').disabled, true);
    assert.match(part('RefillState').textContent, /智能补水/);
    assert.match(part('RefillHint').textContent, /待确认/);
    await part('Heating').clickEvent();
    await part('RefillApply').clickEvent();
    assert.equal(calls.filter(c => c.method === 'POST').length, 1);
    await read(adjustable);
    assert.equal(part('RefillValue').disabled, false);
    assert.equal(part('RefillApply').disabled, true);
  });
}
