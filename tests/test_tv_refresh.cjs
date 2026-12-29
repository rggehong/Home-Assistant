const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = file => fs.readFileSync(path.join(__dirname, '../app/static', file), 'utf8');
const active = { configured: true, online: true, power: true };
const foreground = { available: true, package: 'new', name: 'New' };
const next = () => new Promise(resolve => setImmediate(resolve));
function deferred() {
  let finish;
  const promise = new Promise(resolve => { finish = resolve; });
  return { finish, promise };
}

// Run both clients' actual refresh and command handlers without any network.
function page(name) {
  const mobile = name === 'h5';
  const nodes = new Map();
  const node = selector => {
    if (!nodes.has(selector)) nodes.set(selector, {
      dataset: {}, classList: { add() {}, remove() {}, toggle() {} },
      addEventListener(type, fn) { this[type] = fn; },
      removeAttribute(key) { delete this[key]; },
      replaceChildren() {}, querySelector: node,
    });
    return nodes.get(selector);
  };
  const document = {
    body: { dataset: { view: 'tv' } }, hidden: false,
    querySelector: node, querySelectorAll: () => [], createElement: node,
    addEventListener(type, fn) { this[type] = fn; },
  };
  const calls = [];
  const clock = { now: 0 };
  const timers = new Set();
  const context = vm.createContext({
    document, AbortController, sessionStorage: { getItem() {} },
    Date: class extends Date { static now() { return clock.now; } },
    setTimeout(fn) { timers.add(fn); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
  });
  context.window = context;
  vm.runInContext(source('request.js'), context);
  vm.runInContext(source(name + '.js').replace(/^initializeScheduleTime\(\);|^bootstrap\(\);/gm, ''), context);
  const data = vm.runInContext(mobile ? 'model' : 'state', context);
  const responses = {
    '/api/tv': active,
    '/api/tv/foreground': foreground,
    '/api/tv/apps/test': { powered_on: true, foreground },
    '/api/tv/command': active,
  };
  context.api = async (route, options) => {
    calls.push({ route, signal: options.signal });
    const value = responses[route];
    if (value instanceof Error) throw value;
    return value;
  };
  context.showToast = () => {};
  const refresh = async () => {
    if (mobile) await context.loadViewData('tv', true, { realtime: true });
    else await context.loadSecondaryData(['tv']);
    await next();
  };
  const queries = () => calls.filter(call => call.route === '/api/tv/foreground');
  return { data, document, queries, context, refresh, responses, clock, timers };
}

for (const name of ['h5', 'app']) {
  test(name + ': no foreground request until configured, online and awake', async () => {
    const p = page(name);
    for (const flag of ['power', 'online', 'configured']) {
      p.responses['/api/tv'] = { ...active, [flag]: false };
      await p.refresh();
    }
    assert.equal(p.queries().length, 0);
    p.responses['/api/tv'] = active;
    await p.refresh();
    assert.equal(p.queries().length, 1);
    assert.equal(p.data.tvForeground.name, 'New');
    p.responses['/api/tv'] = { ...active, power: false };
    await p.refresh();
    assert.equal(p.data.tvForeground, null);
  });

  test(name + ': independent backoff, screenshot bypass and instant retry on wake', async () => {
    const p = page(name);
    p.responses['/api/tv/foreground'] = new Error('unavailable');
    await p.refresh();
    p.clock.now = 14_999;
    await p.refresh();
    assert.equal(p.queries().length, 1);
    p.clock.now = 15_000;
    await p.refresh();
    p.clock.now = 44_999;
    await p.refresh();
    assert.equal(p.queries().length, 2);
    let captured = false;
    p.context.apiBlob = async () => { captured = true; throw new Error('no image'); };
    await p.context.captureTVScreen();
    assert.equal(captured, true);
    assert.equal(p.queries().length, 3);
    p.responses['/api/tv'] = { ...active, power: false };
    await p.refresh();
    p.responses['/api/tv/foreground'] = foreground;
    await p.context.sendTVCommand({ power: true });
    await next();
    assert.equal(p.queries().length, 4);
    assert.equal(p.data.tvForeground.name, 'New');
  });

  test(name + ': share a slow lookup and ignore stale responses after launching an app', async () => {
    const p = page(name);
    const stale = deferred();
    p.responses['/api/tv/foreground'] = stale.promise;
    await p.refresh();
    await p.refresh();
    assert.equal(p.queries().length, 1);
    await p.context.launchTVApp({ dataset: { tvApp: 'test' }, querySelector: () => null });
    assert.ok(p.queries()[0].signal.aborted);
    stale.finish({ available: true, name: 'Old' });
    await next();
    assert.equal(p.data.tvForeground.name, 'New');
  });

  test(name + ': late standby status cannot undo a shortcut wake', async () => {
    const p = page(name);
    const stale = deferred();
    p.data.tv = { ...active, power: false };
    p.responses['/api/tv'] = stale.promise;
    const poll = p.refresh();
    await p.context.launchTVApp({ dataset: { tvApp: 'test' }, querySelector: () => null });
    stale.finish({ ...active, power: false });
    await poll;
    assert.equal(p.data.tv.power, true);
    assert.equal(p.data.tvForeground.name, 'New');
  });

  test(name + ': backgrounding interrupts lookup and prevents timer rearming', async () => {
    const p = page(name);
    const stale = deferred();
    p.responses['/api/tv/foreground'] = stale.promise;
    await p.refresh();
    p.document.hidden = true;
    p.document.visibilitychange();
    if (name === 'h5') p.context.scheduleRealtimeRefresh();
    else p.context.startDesktopRealtimeRefresh();
    assert.equal(p.timers.size, 0);
    assert.ok(p.queries()[0].signal.aborted);
    stale.finish({ available: true, name: 'Old' });
    await p.refresh();
    assert.equal(p.queries().length, 1);
    assert.equal(p.data.tvForeground, null);
  });
}

test('H5: a late TV status cannot launch foreground polling on another page', async () => {
  const p = page('h5');
  const stale = deferred();
  p.responses['/api/tv'] = stale.promise;
  const poll = p.refresh();
  await p.context.switchView('control');
  stale.finish(active);
  await poll;
  assert.equal(p.queries().length, 0);
  assert.equal(p.data.tv, null);
});
