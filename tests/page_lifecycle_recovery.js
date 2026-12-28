const assert = require('assert');
const fs = require('fs');
const vm = require('vm');
const source = fs.readFileSync('frontend/apex-page-lifecycle.js', 'utf8');

function fixture(embedded = false, initiallyVisible = true) {
  const events = {}, windowEvents = {}, classes = new Set(), timers = [];
  const classList = { toggle(name, value) { value ? classes.add(name) : classes.delete(name); } };
  const document = { visibilityState: initiallyVisible ? 'visible' : 'hidden', readyState: 'complete',
    documentElement: { classList }, body: { classList },
    addEventListener(name, fn) { events[name] = fn; } };
  const window = { addEventListener(name, fn) { windowEvents[name] = fn; },
    dispatchEvent() {}, postMessage() {}, setInterval(fn) { timers.push(fn); return timers.length; } };
  window.parent = embedded ? { postMessage() {} } : window;
  vm.runInNewContext(source, { window, document, location:{origin:'http://localhost'}, CustomEvent: function() {} });
  return { window, document, classes, timers,
    visible(value) { document.visibilityState = value ? 'visible' : 'hidden'; events.visibilitychange(); },
    host(active) { windowEvents.message({ source: window.parent, origin: 'http://localhost',
      data: { type: 'apex:page-visibility', version: 1, active } }); } };
}

for (const embedded of [false, true]) {
  const f = fixture(embedded), changes = [];
  f.window.ApexLifecycle.onChange(value => changes.push(value));
  let ticks = 0;
  f.window.ApexLifecycle.interval(() => ticks++, 1000);
  for (let i = 0; i < 30; i++) {
    f.visible(false); f.timers[0]();
    assert.equal(f.window.ApexLifecycle.active, false);
    assert(f.classes.has('apex-page-inactive'));
    f.visible(true); f.timers[0]();
    assert.equal(f.window.ApexLifecycle.active, true, 'foreground must resume without a parent message');
    assert(!f.classes.has('apex-page-inactive'));
  }
  assert.equal(ticks, 30);
  assert.equal(changes.length, 60);
}
const hidden = fixture(false, false);
hidden.visible(true);
assert.equal(hidden.window.ApexLifecycle.active, true, 'initially hidden documents must recover');
const child = fixture(true);
child.host(false); child.visible(false); child.visible(true);
assert.equal(child.window.ApexLifecycle.active, false, 'unselected iframe must remain paused');
child.visible(false); child.host(true);
assert.equal(child.window.ApexLifecycle.active, false, 'selected iframe cannot run while document is hidden');
child.visible(true);
assert.equal(child.window.ApexLifecycle.active, true);
const nested = fixture(true), hostChanges = [];
nested.window.ApexLifecycle.onHostChange(value => hostChanges.push(value));
nested.window.ApexLifecycle.setLocalActive(false);
assert.equal(nested.window.ApexLifecycle.active, false);
assert.equal(nested.window.ApexLifecycle.hostVisible, true);
nested.host(false); nested.host(true);
assert.deepEqual(hostChanges, [false, true]);
assert.equal(nested.window.ApexLifecycle.active, false, 'host recovery must not activate a hidden local page');
nested.window.ApexLifecycle.setLocalActive(true);
assert.equal(nested.window.ApexLifecycle.active, true);
console.log('Page lifecycle recovery: foreground, initial background, iframe selection and polling passed');

// A document ready notification must re-send only that frame's current state,
// even across reloads which keep the same iframe and WindowProxy.
{
  const host = {}, doc = {}, received = [];
  const frames = ['a', 'b', 'c'].map(id => ({
    closest: () => ({id}),
    contentWindow: {postMessage: message => received.push([id, message.active])}
  }));
  const document = {visibilityState:'visible', getElementsByTagName: () => frames,
    addEventListener: (type, listener) => { doc[type] = listener; }};
  const window = {addEventListener: (type, listener) => { host[type] = listener; }};
  const location = {origin:'http://localhost'}, tabState = {activeTabId:'a'};
  vm.runInNewContext(fs.readFileSync('frontend/apex-performance.js', 'utf8'),
    {window, document, location, tabState, setInterval() {}, setTimeout() {}});
  const publish = window.ApexPerformance.publishPageActivity;
  publish('a');
  publish('a');
  publish(tabState.activeTabId = 'b');
  assert.deepEqual(received.splice(0), [['a',true],['b',false],['c',false],['a',false],['b',true]]);
  const ready = {data:{type:'apex:page-ready',version:1}, source:frames[2].contentWindow, origin:location.origin};
  host.message({...ready, origin:'https://other.test'});
  host.message({...ready, source:{}});
  host.message(ready);
  document.visibilityState = 'hidden';
  doc.visibilitychange();
  host.message({...ready, source:frames[1].contentWindow});
  document.visibilityState = 'visible';
  doc.visibilitychange();
  assert.deepEqual(received, [['c',false],['b',false],['b',false],['b',true]]);
}
