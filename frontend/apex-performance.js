(function () {
  'use strict';

  let longTaskCount = 0;
  let longTaskMaxMs = 0;
  let longTaskSupported = false;
  if ('PerformanceObserver' in window && PerformanceObserver.supportedEntryTypes?.includes('longtask')) {
    try {
      const observer = new PerformanceObserver(list => {
        list.getEntries().forEach(entry => {
          longTaskCount += 1;
          longTaskMaxMs = Math.max(longTaskMaxMs, entry.duration || 0);
        });
      });
      observer.observe({ entryTypes: ['longtask'] });
      longTaskSupported = true;
    } catch (_) { /* Older WebKit does not expose longtask entries. */ }
  }

  function frameIsActive(frame, activeTabId) {
    const page = frame.closest('.tab-page');
    if (!page) return document.visibilityState === 'visible';
    const pageId = page.id === 'tab-page-main' ? 'main' : page.id;
    return document.visibilityState === 'visible' && pageId === activeTabId;
  }

  const lastActivity = new WeakMap();
  function notifyFrame(frame, activeTabId, ready = false) {
    const active = frameIsActive(frame, activeTabId);
    if (!ready && lastActivity.get(frame) === active) return;
    try {
      frame.contentWindow.postMessage({type: 'apex:page-visibility', version: 1, active}, '*');
      lastActivity.set(frame, active);
    } catch (_) { /* A frame may be navigating or closing. */ }
  }

  function publishPageActivity(activeTabId) {
    for (const frame of document.getElementsByTagName('iframe')) notifyFrame(frame, activeTabId);
  }

  function aggregateDomNodes(doc, depth = 0) {
    let count = doc.getElementsByTagName('*').length;
    if (depth < 3) doc.querySelectorAll('iframe').forEach(frame => {
      // WebKit reports a sandbox violation even when the exception is caught.
      if (frame.hasAttribute('sandbox') && !frame.sandbox.contains('allow-same-origin')) return;
      try {
        const child = frame.contentDocument;
        if (child) count += aggregateDomNodes(child, depth + 1);
      } catch (_) { /* Other origins do not expose a document. */ }
    });
    return Math.min(1000000, count);
  }
  function sample() {
    const tabs = typeof tabState === 'object' && Array.isArray(tabState.tabs) ? tabState.tabs.length : 0;
    return {
      openTabs: tabs,
      mountedPages: document.querySelectorAll('.tab-page').length,
      iframes: document.querySelectorAll('iframe').length,
      hibernatedPages: typeof hibernatedTabState === 'object' ? hibernatedTabState.size : 0,
      domNodes: aggregateDomNodes(document),
      longTasks: longTaskCount,
      longTaskSupported,
      longTaskMaxMs: Math.round(longTaskMaxMs * 10) / 10,
      visible: document.visibilityState === 'visible',
    };
  }

  async function report() {
    if (document.visibilityState !== 'visible') return;
    try {
      await fetch('/api/diagnostics/frontend', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(sample()),
        keepalive: true,
      });
    } catch (_) { /* Diagnostics must never interrupt legal work. */ }
  }

  window.ApexPerformance = { sample, report, publishPageActivity };
  document.addEventListener('visibilitychange', () => {
    const activeId = typeof tabState === 'object' ? tabState.activeTabId : 'main';
    publishPageActivity(activeId);
    if (document.visibilityState === 'visible') report();
  });
  window.addEventListener('message', event => {
    if (event.data?.type !== 'apex:page-ready' || event.origin !== location.origin) return;
    // A new document needs its initial state even when the iframe was reused.
    const frame = Array.from(document.getElementsByTagName('iframe')).find(item => item.contentWindow === event.source);
    if (frame) notifyFrame(frame, typeof tabState === 'object' ? tabState.activeTabId : 'main', true);
  });
  setTimeout(report, 5000);
  setInterval(report, 60000);
})();
