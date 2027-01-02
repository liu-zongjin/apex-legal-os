// Run with node tests/phone_sync_refresh.js. No listener, browser or database.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const script = fs.readFileSync('frontend/phone-sync-refresh.js', 'utf8');
const settle = () => new Promise(resolve => setImmediate(resolve));

async function checkOfflineNavigation() {
  const origin = 'https://computer.local:18867';
  let handle;
  vm.runInNewContext(fs.readFileSync('frontend/phone-offline-sw.js', 'utf8'), {
    self: { location: { origin }, addEventListener(name, fn) { if (name === 'fetch') handle = fn; } },
    URL, AbortController, setTimeout, clearTimeout,
    fetch: async () => { throw new TypeError('unreachable'); },
    caches: { open: async () => ({ match: path => path }) },
  });
  function navigate(path) {
    let response;
    handle({ request: { method: 'GET', mode: 'navigate', destination: 'document', url: origin + path },
      respondWith(value) { response = value; } });
    return response;
  }
  assert.equal(await navigate('/'), '/phone-offline');
  assert.equal(await navigate('/case-manager?case_id=7'), '/phone-offline');
  assert.equal(navigate('/?phone-check=1'), undefined, 'a manual check goes directly to the network');
}

function fixture({ host = '127.0.0.1', phone = false, embedded = false } = {}) {
  const requests = [], events = [], timers = new Map();
  const window = new EventTarget();
  window.parent = embedded ? {} : window;
  window.navigator = { connection: new EventTarget() };
  window.ApexLifecycle = { active: true };
  window.__apexCaseManagerInteractive = true;
  const location = { hostname: host, origin: 'https://' + host, replace: url => events.push(url) };
  const document = Object.assign(new EventTarget(), {
    documentElement: { dataset: phone ? { phoneSync: 'lan' } : {}, replaceChildren: () => events.push('cleared') },
    getElementById: () => null, querySelector: () => null,
  });
  const state = {};
  vm.runInNewContext(script, {
    document, window, location, state, console, AbortController, Event,
    MutationObserver: class {},
    pendingCaseOps: () => [], caseHomeHasOverlay: () => !!state.editing,
    activeTab: 'todos', loadDashboard: () => events.push('counts'), loadList: () => events.push('todos'),
    setTimeout(fn, ms) { timers.set(fn, ms); return fn; },
    clearTimeout(fn) { timers.delete(fn); },
    fetch(url, { headers, signal }) {
      return new Promise((resolve, reject) => {
        requests.push({ url, headers, signal, reject,
          answer: (payload, status = 200) => resolve({ ok: status === 200, status, json: () => payload }),
        });
        signal.addEventListener('abort', () => reject(signal.reason));
      });
    },
  });
  return { window, document, state, requests, events, timers,
    async tick() {
      const [next] = [...timers].sort((a, b) => a[1] - b[1]);
      assert.ok(next, 'expected a scheduled callback');
      timers.delete(next[0]);
      next[0]();
      await settle();
    },
    message(origin, type='apex:phone-cases-changed') {
      window.dispatchEvent(Object.assign(new Event('message'), {
        origin, source: window.parent, data: { type, version: 1 },
      }));
    },
  };
}

async function run() {
  await checkOfflineNavigation();
  const frameSMS = fixture({embedded:true});
  let arrivals = 0;
  frameSMS.window.addEventListener('stella:judicial-arrival', () => arrivals++);
  frameSMS.message('https://untrusted.invalid','apex:phone-judicial-changed');
  assert.equal(arrivals,0);
  frameSMS.message('https://127.0.0.1','apex:phone-judicial-changed');
  assert.equal(arrivals,1);
  assert.equal(fixture({ host: 'private.example.test' }).requests.length, 0);
  const desktop = fixture();
  assert.equal(desktop.requests[0].headers['X-Stella-Desktop'], '1');
  desktop.requests[0].answer({ enabled: false });
  await settle();
  assert.equal(desktop.timers.size, 0, 'disabled sync stays asleep');
  desktop.window.dispatchEvent(new Event('stella:phone-sync-enabled'));
  desktop.requests[1].answer({ enabled: true, revision: 'epoch:3', areas: [] });
  await settle();
  await desktop.tick();
  assert.equal(desktop.requests[2].url, '/api/phone-sync/changes?since=epoch%3A3');
  desktop.requests[2].reject(new Error('offline'));
  await settle();
  await desktop.tick();
  assert.equal(desktop.requests[3].url, desktop.requests[2].url, 'retry does not skip missed changes');
  desktop.document.hidden = true;
  desktop.document.dispatchEvent(new Event('visibilitychange'));
  assert.ok(desktop.requests[3].signal.aborted);
  desktop.document.hidden = false;
  desktop.document.dispatchEvent(new Event('visibilitychange'));
  await settle();
  assert.equal(desktop.requests[4].url, desktop.requests[2].url);
  desktop.requests[4].answer({ enabled: true, revision: 'epoch:4', areas: ['reminders'] });
  await settle();
  await desktop.tick();
  await desktop.tick();
  assert.deepEqual(desktop.events, ['counts', 'todos']);

  const frame = fixture({ embedded: true });
  assert.equal(frame.requests.length, 0, 'one poll for the entire workspace');
  frame.message('https://other.example.test');
  assert.equal(frame.timers.size, 0);
  frame.window.ApexLifecycle.active = false;
  frame.message('https://127.0.0.1');
  assert.equal(frame.timers.size, 0);
  frame.window.ApexLifecycle.active = true;
  frame.state.editing = true;
  frame.window.dispatchEvent(new Event('apex:page-visibility'));
  await frame.tick();
  assert.deepEqual(frame.events, [], 'do not replace an open editor');
  frame.state.editing = false;
  await frame.tick();
  assert.deepEqual(frame.events, ['counts', 'todos']);

  for (const status of [401, 403]) {
    const mobile = fixture({ host: '192.168.10.7', phone: true });
    assert.equal(mobile.requests[0].headers['X-Stella-Desktop'], undefined);
    mobile.requests[0].answer({}, status);
    await settle();
    assert.deepEqual(mobile.events, ['cleared', '/phone-pair']);
    assert.equal(mobile.timers.size, 0);
  }

  const mobile = fixture({ host: 'computer.local', phone: true });
  const sync = [];
  mobile.window.StellaOffline = {
    changed: areas => sync.push(areas.join(',')),
    disconnected: () => sync.push('offline'),
    revoke: () => sync.push('revoked'),
  };
  mobile.requests[0].answer({ enabled: true, revision: 'test:8', areas: [] });
  await settle();
  await mobile.tick();
  const current = () => mobile.requests.at(-1);
  const cursor = '/api/phone-sync/changes?since=test%3A8';
  assert.equal(current().url, cursor);
  for (const [target, type] of [[mobile.window, 'offline'], [mobile.window, 'online'], [mobile.window.navigator.connection, 'change'],
                                 [mobile.document, 'visibilitychange']]) {
    const held = current();
    target.dispatchEvent(new Event(type));
    await settle();
    assert.ok(held.signal.aborted, 'replace the stale request on a network change or foreground return');
    assert.equal(current().url, cursor + '&immediate=1');
    assert.deepEqual([...mobile.timers.values()], [15000], 'only the new connection check is active');
    assert.deepEqual(sync, [''], 'aborted polls do not mark the phone offline');
  }
  mobile.document.hidden = true;
  mobile.document.dispatchEvent(new Event('visibilitychange'));
  mobile.window.dispatchEvent(new Event('online'));
  await settle();
  assert.ok(current().signal.aborted);
  assert.equal(mobile.timers.size, 0, 'do not resume in the background');
  mobile.document.hidden = false;
  mobile.document.dispatchEvent(new Event('visibilitychange'));
  for (const status of [403, 503, 200, 403, 503]) {
    assert.equal(current().url, cursor + '&immediate=1');
    current().answer({ enabled: false }, status);
    await settle();
    assert.equal(sync.at(-1), 'offline', 'temporary failures must not revoke offline access');
    assert.equal(mobile.timers.size, 1);
    assert.ok([...mobile.timers.values()][0] <= 4000, 'phone reconnection stays responsive');
    await mobile.tick();
    assert.deepEqual([...mobile.timers.values()], [15000], 'a retry keeps the full connection timeout');
  }
  current().answer({ enabled: true, revision: 'test:9', areas: ['cases'] });
  await settle();
  assert.equal(sync.at(-1), 'cases');
  await mobile.tick();
  assert.equal(current().url, '/api/phone-sync/changes?since=test%3A9', 'back to long polling');
  await mobile.tick();
  assert.deepEqual(mobile.events, ['counts', 'todos']);
  current().answer({}, 401);
  await settle();
  assert.equal(sync.at(-1), 'revoked');
  mobile.window.dispatchEvent(new Event('online'));
  assert.equal(mobile.timers.size, 0, 'a revoked grant cannot be reactivated by a network event');
  console.log('Phone sync visibility, reconnect, frame edits and revocation passed.');
}
run().catch(error => { console.error(error); process.exitCode = 1; });
