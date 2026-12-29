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
      close(value) { this.returnValue = value; this.open = false; this.closeEvent?.(); },
      setAttribute(attr, value) { this[attr] = value; },
      getAttribute(attr) { return this[attr]; },
      remove() { this.removed = true; },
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
      body: { ...node(), dataset: { view: 'purifier' } }, addEventListener() {},
    },
    sessionStorage: { getItem() {} }, setTimeout() {}, clearTimeout() {}, addEventListener() {},
  });
  ctx.window = ctx;
  const html = source(mobile ? 'h5.html' : 'index.html');
  assert.doesNotMatch(html, /192\.168\.0\.138|[Pp]urifierDetail/);
  for (const [, file] of html.matchAll(/<script src="\/static\/(\w+\.js)\?v=/g)) {
    vm.runInContext(source(file).replace(/^initializeScheduleTime\(\);|^bootstrap\(\);/gm, ''), ctx);
  }
  const toasts = [];
  const responses = {};
  const calls = [];
  const surfaces = [];
  const confirmations = [];
  let confirmed = true;
  ctx.window.confirm = message => { confirmations.push(message); return confirmed; };
  ctx.api = async (route, options = {}) => {
    if (route === '/api/purifier/command') surfaces.push(options.headers['X-Control-Surface']);
    calls.push({ route, method: options.method || "GET", body: options.body && JSON.parse(options.body) });
    if (responses[route] instanceof Error) throw responses[route];
    return responses[route];
  };
  ctx.showToast = msg => toasts.push(msg);
  ctx.loadAll = ctx.startDesktopRealtimeRefresh = ctx.scheduleRealtimeRefresh = () => {};
  const dashboard = find(mobile ? '#homeView' : '#desktopOverview');
  const toggle = mobile ? 'hd' : 'do';
  dashboard.querySelectorAll = selector => {
    if (selector !== '[data-' + toggle + '-toggle]') return [];
    dashboard.button = null;
    if (!dashboard.innerHTML.includes('data-' + toggle + '-toggle="purifier"')) return [];
    dashboard.button = node();
    dashboard.button.dataset[toggle + 'Toggle'] = 'purifier';
    return [dashboard.button];
  };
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
    else await ctx.loadSecondaryData(['purifier', 'purifier-schedules']);
  }
  async function login(value) {
    responses['/api/purifier/login'] = value;
    part(mobile ? 'SetupButton' : 'Setup').clickEvent();
    part('Mobile').value = '13000000000';
    part('Captcha').value = '1234';
    await part('SetupForm').submitEvent({ preventDefault() {} });
  }
  return {
    ctx, find, node, dashboard, surfaces, part, read, login, toasts, calls, confirmations, responses,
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

  test(prefix + ': dashboard checks live permission, rejects old taps and ignores pre-command GETs', async () => {
    const { read, part, dashboard, responses, surfaces, calls, toasts } = await page(mobile);
    const click = btn => btn.clickEvent({ stopPropagation() {} });
    await read(ready);
    const oldButton = dashboard.button;
    assert.ok(oldButton);
    for (const blocked of [
      { ...ready, online: false }, { ...ready, stale: true },
      { ...ready, control: { heating: true, writable: true } },
      { ...ready, control: { heating: true, can_write: false } },
      { ...ready, control: { heating: true, can_write: true, pending: true } },
      { ...ready, heating: true, control: { can_write: true } },
      { ...ready, control: { heating: '0', can_write: true } },
    ]) {
      await read(blocked);
      assert.equal(dashboard.button, null);
    }
    await read({ ...heated, power: false, control: { heating: true, can_write: false } });
    assert.match(dashboard.innerHTML, /允许加热 · 整机关闭/);
    assert.equal(dashboard.button, null);
    await read({ ...heated, power: true });
    part('Heating').pointerdownEvent();
    await read(ready);
    await part('Heating').clickEvent();
    assert.equal(surfaces.length, 0);
    await read(heated);
    click(oldButton);
    assert.equal(surfaces.length, 0);
    let finish;
    const late = read(new Promise(resolve => { finish = resolve; }));
    responses['/api/purifier/command'] = { result: 'confirmed', status: ready };
    click(dashboard.button);
    assert.equal(part('Heating').disabled, true);
    await part('Heating').clickEvent();
    await new Promise(resolve => setImmediate(resolve));
    finish(heated);
    await late;
    assert.deepEqual(surfaces, [mobile ? 'home' : 'desktop']);
    assert.deepEqual(calls.find(c => c.method === 'POST').body, { heating: false });
    assert.equal(part('Heating').textContent, '开启加热');
    assert.match(dashboard.innerHTML, /加热关闭/);
    responses['/api/purifier/command'] = { result: 'unconfirmed', status: heated };
    click(dashboard.button);
    await new Promise(resolve => setImmediate(resolve));
    assert.match(toasts.at(-1), /待确认/);
    assert.equal(dashboard.button, null);
    assert.match(dashboard.innerHTML, /加热待确认/);
    await read(ready);
    assert.ok(dashboard.button);
    assert.doesNotMatch(part('HeatingHint').textContent, /待确认/);
  });

  test(prefix + ': protected schedule choice requires explicit stop and reports separate outcomes', async () => {
    const { ctx, node, find, read, responses, calls, confirmations, toasts } = await page(mobile);
    const mount = find('.purifier-sched-mount');
    const endpoint = '/api/purifier/schedules';
    const route = endpoint + '/abc';
    const rule = { id: 'abc', enabled: true, start_time: '07:00', end_time: '19:00' };
    const pause = node(), del = node();
    pause['data-pf-sched-toggle'] = del['data-pf-sched-del'] = rule.id;
    pause['data-pf-sched-next'] = '0';
    mount.querySelectorAll = selector => selector === '[data-pf-sched-toggle]' ? [pause] : [del];
    const writes = () => calls.filter(c => c.method !== 'GET');
    const modal = () => ctx.document.body.children.at(-1);
    const stack = ctx.SmartHomeUI.backStack;
    for (const field of ['heating_owned', 'protection_pending']) {
      responses[endpoint] = [{ ...rule, [field]: true }];
      await read(heated);
      const count = writes().length;
      const cancelled = pause.clickEvent();
      assert.equal(stack.popTop(), true);
      await cancelled;
      assert.equal(writes().length, count);
      responses[route] = { deleted: true };
      const keep = del.clickEvent();
      modal().children.find(b => b.textContent.startsWith('仅删除')).clickEvent();
      await keep;
      assert.equal(writes().at(-1).route, route);
      assert.equal(writes().at(-1).method, 'DELETE');
      assert.match(toasts.at(-1), /已删除.*保留到期保护/);
      assert.equal(stack.size(), 0);
      const stopDelete = del.clickEvent();
      responses[route + '?stop_heating=true'] = { deleted: true };
      modal().children.find(b => b.textContent === '删除并关闭加热').clickEvent();
      await stopDelete;
      assert.equal(writes().at(-1).route, route + '?stop_heating=true');
      assert.equal(writes().at(-1).method, 'DELETE');
      assert.match(toasts.at(-1), /已删除.*关闭加热未确认/);
      for (const [status, text] of [['skipped', /跳过/], ['failed', /失败/],
        ['unconfirmed', /未确认/], ['confirmed', /设备已确认关闭加热/]]) {
        const stop = pause.clickEvent();
        responses[route + '?stop_heating=true'] = { ...rule, enabled: false, heating_stop: { status } };
        modal().children.find(b => b.textContent === '暂停并关闭加热').clickEvent();
        await stop;
        assert.deepEqual(writes().at(-1), { route: route + '?stop_heating=true', method: 'PUT', body: { enabled: false } });
        assert.match(toasts.at(-1), text);
        assert.match(toasts.at(-1), /已暂停/);
        assert.equal(stack.size(), 0);
      }
    }
    assert.equal(confirmations.length, 0);
    responses[endpoint] = [rule];
    responses[route] = { ...rule, enabled: false };
    await read(heated);
    await pause.clickEvent();
    assert.match(confirmations.at(-1), /不会关闭当前加热/);
    assert.equal(writes().at(-1).route, route);
  });

  test(prefix + ': heating is hidden without capability and disabled when not writable', async () => {
    const { part, read, calls } = await page(mobile);
    assert.equal(part('Heating').disabled, true);
    await read(matched);
    assert.equal(part('Control').hidden, true);
    for (const blocked of [
      { ...ready, stale: true }, { ...ready, online: false }, { ...ready, error: 'failed' },
      { ...ready, control: { ...ready.control, pending: true } },
      { ...ready, control: { heating: "false", can_write: true } },
      { ...ready, control: { heating: false, writable: true } },
      { ...ready, control: { ...ready.control, can_write: false, reason: '权限不足' } },
    ]) {
      await read(blocked);
      assert.equal(part('Heating').disabled, true);
      await part('Heating').clickEvent();
    }
    assert.equal(part('HeatingHint').textContent, '权限不足');
    assert.equal(calls.filter(c => c.method === 'POST').length, 0);
  });

  test(prefix + ': enabling heating sends directly without confirm popup; only one command and real readback', async () => {
    const { part, read, calls, confirmations, responses, surfaces } = await page(mobile);
    const button = part('Heating');
    await read(ready);
    assert.equal(part('Control').hidden, false);
    assert.equal(button.textContent, '开启加热');

    let finishRead;
    const lateRead = read(new Promise(resolve => { finishRead = resolve; }));
    let finishCommand;
    responses['/api/purifier/command'] = new Promise(resolve => { finishCommand = resolve; });
    const writing = button.clickEvent();
    assert.equal(button.disabled, true);
    await button.clickEvent();
    await part('SetupForm').submitEvent({ preventDefault() {} });
    assert.deepEqual(calls.filter(c => c.method === 'POST'), [
      { route: '/api/purifier/command', method: 'POST', body: { heating: true } },
    ]);
    assert.equal(confirmations.length, 0);
    assert.deepEqual(surfaces, ['detail']);
    finishCommand({ result: 'confirmed', status: heated });
    await writing;
    finishRead(ready);
    await lateRead;
    assert.equal(button.textContent, '关闭加热');
    assert.equal(part('HeatingState').textContent, '已开启');
    assert.match(part('HeatingHint').textContent, /设备已确认/);

    responses['/api/purifier/command'] = { result: 'unconfirmed', status: heated };
    await button.clickEvent();
    assert.equal(confirmations.length, 0);
    assert.deepEqual(calls.at(-1).body, { heating: false });
    assert.equal(button.textContent, '关闭加热');
    assert.match(part('HeatingHint').textContent, /待确认/);
    assert.equal(button.disabled, true);
    const posts = calls.filter(c => c.method === 'POST').length;
    await button.clickEvent();
    assert.equal(calls.filter(c => c.method === 'POST').length, posts);
    await read(heated);
    assert.equal(button.disabled, false);
    assert.doesNotMatch(part('HeatingHint').textContent, /待确认|设备已确认/);
    responses['/api/purifier/command'] = { result: 'confirmed', status: { ...ready,
      control: { ...ready.control, pending: true } } };
    await button.clickEvent();
    assert.match(part('HeatingHint').textContent, /待确认/);
    await read({ ...heated, power: false, control: { heating: true, can_write: false } });
    assert.match(part('Status').textContent, /整机关闭/);
    assert.doesNotMatch(part('HeatingHint').textContent, /待确认|设备已确认/);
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

  test(prefix + ': apply button sends only the selected setting directly without confirm popup and accepts readback', async () => {
    const { part, read, calls, confirmations, responses } = await page(mobile);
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
    const warm = { ...adjustable, control: {
      ...adjustable.control, keep_warm: { value: 90, can_write: true },
    } };
    responses['/api/purifier/command'] = { result: 'confirmed', status: warm };
    await part('WarmApply').clickEvent();
    assert.match(part('WarmHint').textContent, /设备已确认保温温度：90℃/);
    assert.match(part('WarmState').textContent, /90℃/);
    assert.deepEqual(calls.at(-1).body, { keep_warm: 90 });
    assert.equal(confirmations.length, 0);
    part('RefillValue').value = 'empty_tank';
    part('RefillValue').changeEvent();
    responses['/api/purifier/command'] = { result: 'confirmed', status: { ...warm, control: {
      ...warm.control, refill: { value: 'empty_tank', can_write: true },
    } } };
    await part('RefillApply').clickEvent();
    assert.deepEqual(calls.at(-1).body, { refill: 'empty_tank' });
    assert.match(part('RefillState').textContent, /空胆补水/);
    assert.equal(confirmations.length, 0);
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
