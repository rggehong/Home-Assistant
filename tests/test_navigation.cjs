const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const navSrc = fs.readFileSync(path.join(__dirname, '..', 'app', 'static', 'app_nav.js'), 'utf8');

function createHarness({ initialUrl = 'http://127.0.0.1:8765/h5' } = {}) {
  const parsed = new URL(initialUrl);
  const backBtn = {
    hidden: true,
    attrs: {},
    setAttribute(k, v) { this.attrs[k] = v; },
    getAttribute(k) { return this.attrs[k]; },
  };
  const subTitle = { textContent: '' };
  const todayEl = { textContent: '' };
  const navButtons = ['home', 'control', 'scenes', 'schedule'].map((v) => ({
    dataset: { view: v },
    classes: new Set(),
    classList: {
      toggle(cls, on) { if (on) this._set.add(cls); else this._set.delete(cls); },
      _set: null,
    },
  }));
  navButtons.forEach((b) => { b.classList._set = b.classes; });

  const openDialogs = [];
  let sheetOpen = false;
  let scrollY = 0;

  const historyEntries = [{ state: null, url: parsed.pathname + parsed.search + parsed.hash }];
  let historyIdx = 0;
  const listeners = new Map();

  const win = {
    location: { pathname: parsed.pathname, search: parsed.search, hash: parsed.hash },
    get scrollY() { return scrollY; },
    scrollTo(_x, y) { scrollY = y; },
    history: {
      pushState(state, _t, url) {
        historyEntries.splice(historyIdx + 1);
        historyEntries.push({ state, url });
        historyIdx = historyEntries.length - 1;
      },
      replaceState(state, _t, url) {
        historyEntries[historyIdx] = { state, url };
      },
      back() {
        if (historyIdx > 0) {
          historyIdx -= 1;
          const ev = { state: historyEntries[historyIdx].state };
          for (const fn of (listeners.get('popstate') || [])) fn(ev);
        }
      },
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
  };

  const doc = {
    body: { dataset: { view: 'home' } },
    scrollingElement: {
      get scrollTop() { return scrollY; },
      set scrollTop(v) { scrollY = v; },
    },
    querySelector(sel) {
      if (sel === '#subpageBackBtn') return backBtn;
      if (sel === '#subpageTitle') return subTitle;
      if (sel === '#today') return todayEl;
      if (sel === '.sa-v2-sheet-backdrop [data-sa-sheet-close]') {
        return sheetOpen ? { click() { sheetOpen = false; } } : null;
      }
      return null;
    },
    querySelectorAll(sel) {
      if (sel === '.view-nav button') return navButtons;
      if (sel === 'dialog[open]') return openDialogs.slice();
      return [];
    },
  };

  const activations = [];
  const ctx = vm.createContext({ window: win, document: doc, URLSearchParams, Set, Array, Number, Boolean, String, Math, Object, Promise });
  vm.runInContext(navSrc, ctx);
  const nav = ctx.createAppNavigation({
    onViewActivate: async (view, meta) => { activations.push({ view, ...meta }); },
  });

  return {
    nav, doc, win, backBtn, subTitle, todayEl, navButtons, activations,
    setScroll(y) { scrollY = y; },
    getScroll() { return scrollY; },
    openDialog(name) {
      const d = { name, open: true, close() { const i = openDialogs.indexOf(d); if (i >= 0) openDialogs.splice(i, 1); d.open = false; } };
      openDialogs.push(d);
      return d;
    },
    openSheet() { sheetOpen = true; },
    isSheetOpen() { return sheetOpen; },
    getOpenDialogs() { return openDialogs.length; },
  };
}

test('bottom tab entry to AC hides back button; home card entry shows back button and returns to home', async () => {
  const h = createHarness();
  assert.equal(h.nav.canGoBack(), false);
  assert.equal(h.backBtn.hidden, true);

  // Enter AC from bottom tab -> no back button
  await h.nav.navigate('control', { source: 'tab' });
  assert.equal(h.doc.body.dataset.view, 'control');
  assert.equal(h.doc.body.dataset.canBack, 'false');
  assert.equal(h.backBtn.hidden, true);

  // Switch back to home tab, scroll down, then open AC via Home card (push)
  await h.nav.navigate('home', { source: 'tab' });
  h.setScroll(280);
  await h.nav.navigate('control', { source: 'push' });
  assert.equal(h.doc.body.dataset.view, 'control');
  assert.equal(h.doc.body.dataset.canBack, 'true');
  assert.equal(h.backBtn.hidden, false);
  assert.equal(h.backBtn.getAttribute('aria-label'), '返回我的家');
  assert.equal(h.getScroll(), 0);

  // Go back -> returns to home and restores scroll position 280
  await h.nav.goBack();
  assert.equal(h.doc.body.dataset.view, 'home');
  assert.equal(h.doc.body.dataset.canBack, 'false');
  assert.equal(h.getScroll(), 280);
});

test('multi-level stack (home -> plug -> schedule) returns to plug first, then home', async () => {
  const h = createHarness();
  h.setScroll(140);
  await h.nav.navigate('plug', { source: 'push' });
  assert.equal(h.subTitle.textContent, '米家智能插座');
  h.setScroll(90);

  await h.nav.navigate('schedule', { source: 'push', targetId: 'mijia-plug-3' });
  assert.equal(h.doc.body.dataset.view, 'schedule');
  assert.equal(h.doc.body.dataset.canBack, 'true');
  assert.equal(h.backBtn.getAttribute('aria-label'), '返回米家智能插座');

  // First back -> plug (not hardcoded home!)
  await h.nav.goBack();
  assert.equal(h.doc.body.dataset.view, 'plug');
  assert.equal(h.getScroll(), 90);

  // Second back -> home
  await h.nav.goBack();
  assert.equal(h.doc.body.dataset.view, 'home');
  assert.equal(h.getScroll(), 140);
});

test('open modal or bottom sheet closes first on back before leaving page', async () => {
  const h = createHarness();
  await h.nav.navigate('scenes', { source: 'push' });
  h.openSheet();
  h.openDialog('theme');

  // First back closes dialog
  await h.nav.goBack();
  assert.equal(h.getOpenDialogs(), 0);
  assert.equal(h.isSheetOpen(), true);
  assert.equal(h.doc.body.dataset.view, 'scenes');

  // Second back closes bottom sheet
  await h.nav.goBack();
  assert.equal(h.isSheetOpen(), false);
  assert.equal(h.doc.body.dataset.view, 'scenes');

  // Third back leaves scenes -> home
  await h.nav.goBack();
  assert.equal(h.doc.body.dataset.view, 'home');
});

test('direct URL entry to device subpage shows back button and falls back cleanly to home', async () => {
  const h = createHarness({ initialUrl: 'http://127.0.0.1:8765/h5#water-heater' });
  assert.equal(h.doc.body.dataset.view, 'water-heater');
  assert.equal(h.doc.body.dataset.canBack, 'true');
  assert.equal(h.backBtn.hidden, false);
  assert.equal(h.subTitle.textContent, '燃气热水器');

  await h.nav.goBack();
  assert.equal(h.doc.body.dataset.view, 'home');
  assert.equal(h.doc.body.dataset.canBack, 'false');
});

test('deduplication and anti-loop prevent duplicate or circular stack entries', async () => {
  const h = createHarness();
  await h.nav.navigate('opple', { source: 'push' });
  await h.nav.navigate('opple', { source: 'push' });
  assert.equal(h.nav.getStack().length, 2);

  // Pushing home when home is directly underneath pops instead of creating [home, opple, home]
  await h.nav.navigate('home', { source: 'push' });
  assert.equal(h.nav.getStack().length, 1);
  assert.equal(h.doc.body.dataset.view, 'home');
});
