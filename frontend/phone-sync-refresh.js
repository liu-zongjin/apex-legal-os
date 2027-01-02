// One changes request per visible Stella window. Case frames receive only an
// invalidation, never the other device's data, credentials or edited values.
(() => {
  'use strict';
  const phone = document.documentElement.dataset.phoneSync === 'lan';
  const offlineShell = phone && 'offlineShell' in document.documentElement.dataset;
  if (!phone && !['localhost', '127.0.0.1'].includes(location.hostname)) return;

  const home = document.getElementById('tab-page-main');
  const embedded = window.parent !== window;
  const dirty = new Set();
  const noteReaders = new WeakSet();
  let repaintTimer, refreshing = false;
  const visible = () => !document.hidden && window.ApexLifecycle?.active !== false;
  const activePage = () => document.querySelector('.tab-page.active');
  const editing = () => document.activeElement?.matches('input, textarea, select, [contenteditable=true]')
    || document.activeElement?.isContentEditable
    || document.querySelector('.modal-overlay.show, .modal-overlay.open, dialog[open]');

  // Observe tab selection only on the affected pages. An inactive page keeps
  // its dirty flag without polling, even during a long editing session.
  const tabs = new MutationObserver(() => scheduleRefresh());
  const watchTab = page => tabs.observe(page, { attributeFilter: ['class'] });
  function scheduleRefresh(delay = 150) {
    if (refreshing || !visible() || repaintTimer) return;
    repaintTimer = setTimeout(refresh, delay);
  }

  async function refreshCases() {
    // Never re-render the whole workspace. That resets searches, selections
    // and open editors. The existing per-tab loaders retain their filters.
    if (!window.__apexCaseManagerInteractive || state.offlineMode || pendingCaseOps().length
        || state.caseListEditing || caseHomeHasOverlay() || editing()) return;
    dirty.delete('cases');
    const requests = [loadDashboard()];
    if (activeTab === 'home') requests.push(loadCaseHome(true));
    if (activeTab === 'caseCalendar') requests.push(loadCaseCalendar());
    if (activeTab === 'calendar') requests.push(loadCalendar());
    if (['cases', 'todos', 'hearings', 'preservations', 'appeals'].includes(activeTab)) {
      requests.push(loadList());
    }
    await Promise.all(requests);
  }

  async function refreshWorkspace(page) {
    if (typeof appStartupComplete === 'undefined' || !appStartupComplete) return;
    if (dirty.delete('counts')) void loadStats();
    if (editing()) return;
    if (page === home) {
      if (dirty.has('reminders') && !homeReminderRequest && !homeReminderPopupOpen) {
        dirty.delete('reminders');
        window.dispatchEvent(new Event('apex:phone-case-change'));
        void loadHomeReminderCenter();
      }
      if (dirty.has('articles') && !state.selectedArticleIds.size) {
        dirty.delete('articles');
        const top = page.scrollTop;
        await loadArticles();
        if (page === activePage() && top && !page.scrollTop) page.scrollTop = top;
      }
    } else if (noteReaders.has(page) && !page.querySelector('.note-item.editing, .mn-overlay:not([hidden])')
        && !page.notesWorkspace?.busy) {
      noteReaders.delete(page);
      if (page.notesWorkspace) await page.notesWorkspace.activate();
      else if (page.dataset.articleId) await loadNotesForTab(page.id, Number(page.dataset.articleId));
    }
  }

  async function refresh() {
    repaintTimer = null;
    if (!visible() || refreshing) return;
    refreshing = true;
    try {
      if (home) await refreshWorkspace(activePage());
      else if (dirty.has('cases')) await refreshCases();
    } catch (error) {
      // Offline recovery is owned by the existing workspace lifecycle.
      console.warn('设备同步后刷新页面失败', error);
    } finally {
      refreshing = false;
      const page = activePage();
      if (dirty.has('cases') || dirty.has('counts') || (page === home && dirty.size) || noteReaders.has(page)) {
        scheduleRefresh(900);
      }
    }
  }

  function changed(areas) {
    // The offline entry has its own view and no desktop tabs or case frame.
    if (offlineShell) return;
    if (!phone && areas.includes('judicial')) {
      if (!home) window.dispatchEvent(new Event('stella:judicial-arrival'));
      else document.querySelectorAll('iframe[src*="case-manager"]').forEach(frame => {
        frame.contentWindow?.postMessage({type:'apex:phone-judicial-changed', version:1}, location.origin);
      });
    }
    if (areas.includes('cases') || areas.includes('reminders')) {
      if (!home) dirty.add('cases');
      else {
        dirty.add('reminders');
        document.querySelectorAll('iframe[src*="case-manager"]').forEach(frame => {
          frame.contentWindow?.postMessage({ type: 'apex:phone-cases-changed', version: 1 }, location.origin);
        });
      }
    }
    if (home && (areas.includes('articles') || areas.includes('notes'))) {
      dirty.add('counts');
      dirty.add('articles');
      if (areas.includes('notes')) {
        // My Notes already fetches fresh data on tab activation. Article tabs
        // keep their DOM when inactive, so refresh their note panels on return.
        for (const page of document.querySelectorAll('.tab-page[data-article-id]')) {
          noteReaders.add(page);
          watchTab(page);
        }
        const page = activePage();
        if (page?.notesWorkspace) noteReaders.add(page);
      }
    }
    // The file browser owns its directory SSE subscription and fallback poll.
    if (dirty.size) {
      if (home) watchTab(home);
      scheduleRefresh();
    }
  }

  if (embedded) {
    window.addEventListener('message', event => {
      if (event.origin === location.origin && event.source === window.parent
          && event.data?.type === 'apex:phone-judicial-changed' && event.data.version === 1) changed(['judicial']);
      if (event.origin === location.origin && event.source === window.parent
          && event.data?.type === 'apex:phone-cases-changed' && event.data.version === 1) changed(['cases']);
    });
    window.addEventListener('apex:page-visibility', () => {
      if (dirty.size) scheduleRefresh();
    });
    return;
  }

  let revision = '', controller, pollTimer, retry = 1000, stopped = false;
  function pause() {
    clearTimeout(pollTimer);
    clearTimeout(repaintTimer);
    pollTimer = repaintTimer = null;
    controller?.abort();
    controller = null;
  }
  function revoked() {
    stopped = true;
    pause();
    if (phone) {
      if (window.StellaOffline) return void window.StellaOffline.revoke();
      document.documentElement.replaceChildren();
      location.replace('/phone-pair');
    }
  }
  async function poll(resuming = false) {
    pollTimer = null;
    if (stopped || controller || !visible()) return;
    const request = controller = new AbortController();
    // Revalidate the phone's connection without waiting for a long-poll
    // heartbeat, but still ask for every change since the last good reply.
    const immediate = phone && (resuming || retry > 1000 || !revision);
    const retryStartedAt = phone && retry > 1000 ? Date.now() : 0;
    const timeout = setTimeout(() => request.abort(), immediate ? 15000 : 32000);
    let delay = 100;
    try {
      const query = revision ? '?since=' + encodeURIComponent(revision) + (immediate ? '&immediate=1' : '') : '';
      const response = await fetch('/api/phone-sync/changes' + query, {
        signal: request.signal, cache: 'no-store', credentials: 'same-origin',
        headers: phone ? {} : { 'X-Stella-Desktop': '1' },
      });
      if (controller !== request) return;
      if (phone && response.status === 403 && window.StellaOffline) throw new Error('unreachable');
      if (response.status === 401 || response.status === 403) return revoked();
      if (response.status === 404 && !phone) { stopped = true; return; }
      if (!response.ok) throw new Error(String(response.status));
      const result = await response.json();
      if (controller !== request) return;
      if (!result.enabled && phone && window.StellaOffline) throw new Error('paused');
      if (!result.enabled) { revision = ''; return revoked(); }
      if (phone) window.stellaHomeRequest?.(result.home_request);
      if (phone) window.StellaOffline?.changed(result.update_index ? ['cases'] : result.areas || [], result, retryStartedAt);
      const next = String(result.revision);
      if (next === revision) delay = 500;
      revision = next;
      retry = 1000;
      if (result.areas?.length) changed(result.areas);
    } catch {
      if (controller !== request) return;
      if (phone) window.StellaOffline?.disconnected();
      // Keep the cursor: the server can fill the gap after the network returns.
      delay = retry;
      retry = Math.min(retry * 2, phone ? 4000 : 30000);
    } finally {
      clearTimeout(timeout);
      if (controller === request) {
        controller = null;
        if (!stopped && visible()) pollTimer = setTimeout(poll, delay);
      }
    }
  }
  function resume() {
    if (!visible() || (phone && stopped)) return;
    if (phone) {
      // A switch between Wi-Fi and a hotspot can leave the old fetch pending.
      if (controller) pause();
      retry = 1000;
    }
    if (dirty.size || noteReaders.has(activePage())) scheduleRefresh();
    if (!controller) {
      stopped = false;
      clearTimeout(pollTimer);
      void poll(phone);
    }
  }
  if (phone) {
    window.addEventListener('stella:phone-inbox-saved', () => changed(['cases', 'articles', 'reminders']));
    // The old long poll must not time out after a successful reconnection.
    // Cellular handovers may never deliver a matching online event.
    window.addEventListener('offline', resume);
    window.navigator?.connection?.addEventListener('change', resume);
  }
  window.addEventListener('pagehide', pause);
  window.addEventListener('pageshow', event => { if (event.persisted) resume(); });
  window.addEventListener('online', resume);
  window.addEventListener('focus', () => { if (stopped && !phone) resume(); });
  window.addEventListener('stella:phone-sync-enabled', () => { pause(); resume(); });
  document.addEventListener('visibilitychange', () => document.hidden ? pause() : resume());
  resume();
})();
