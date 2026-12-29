// The paired phone owns the drafts. A receipt from the original workspace is
// the only signal which removes an operation automatically.
(() => {
  'use strict';
  if (window.top !== window) return;
  const page = document.documentElement.dataset;
  const standalone = 'offlineShell' in page;
  const view = window.StellaOfflineView;
  const model = { standalone, installed: standalone, ready: false, connected: !standalone,
    syncing: false, error: '', notice: '', cases: [], pending: [], savedAt: 0 };
  const draw = () => view.render(model);
  const id = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
  const channel = typeof BroadcastChannel === 'function' ? new BroadcastChannel('stella-phone') : null;
  let workspace = page.workspace, db, stopped = false, syncing = false, nextSync, expiryTimer, refreshIndex = true;
  let reading, resumePending = false;
  const storeName = 'records';
  const expired = () => new Error('授权已到期，请连接电脑重新扫码。');
  function openDb() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open('stella-phone-offline', 1);
      request.onupgradeneeded = () => request.result.createObjectStore(storeName);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  // Serialize changes from every tab. Read the outbox again *after* each
  // network response so a new draft saved during the request is never lost.
  function transaction(change, init = false) {
    return new Promise((resolve, reject) => {
      if (stopped || !db) return reject(expired());
      const tx = db.transaction(storeName, 'readwrite');
      const store = tx.objectStore(storeName);
      const read = store.get('active');
      let active, outbox, failed;
      tx.onabort = () => reject(failed || tx.error);
      read.onsuccess = () => {
        active = read.result;
        if (init && !standalone) {
          if (active?.workspace !== workspace) active = { workspace, savedAt: 0, cases: [] };
          active.until = Number(page.until);
          active.phoneName = page.phoneName;
          store.put(active, 'active');
        }
        if (init && standalone) workspace = active?.workspace;
        if (!active || active.workspace !== workspace || !(active.until === 0 || active.until > Date.now() / 1000)) {
          failed = expired();
          tx.abort();
          return;
        }
        const key = 'outbox:' + workspace;
        const queue = store.get(key);
        queue.onsuccess = () => {
          outbox = queue.result || { pending: [], aliases: {} };
          if (!change) return;
          try {
            const action = change(outbox, active);
            if (action !== 'index') store.put(outbox, key);
            if (action === 'index' || action === 'both') store.put(active, 'active');
          } catch (error) {
            failed = error;
            tx.abort();
          }
        };
      };
      tx.oncomplete = () => {
        if (stopped) return resolve();
        model.ready = true;
        if (model.until !== active.until) {
          model.until = active.until;
          watchExpiry();
        }
        model.savedAt = active.savedAt;
        model.phoneName = active.phoneName;
        model.pending = outbox.pending;
        model.hasDetails = active.cases.every(item => item.details);
        const items = new Map(active.cases.map(item => [item.id, item]));
        for (const [temp, real] of Object.entries(outbox.aliases)) {
          if (items.has(real)) items.get(real).localId = temp;
        }
        const added = [];
        for (const op of outbox.pending) {
          if (op.kind === 'case') {
            const item = { ...op.data, id: op.id, todos: [] };
            added.unshift(item);
            items.set(op.id, item);
          }
        }
        for (const {kind, data, createdAt} of outbox.pending) {
          const item = items.get(outbox.aliases[data.case_id] || data.case_id);
          if (!item) continue;
          // Overlay drafts only on the in-memory copy after the transaction.
          // Keep the legacy summary usable until the first detailed refresh.
          if (item.details) {
            if (kind === 'todo') (item.details.todos ??= []).unshift({
              todo_title: data.title, notes: data.notes, remind_at: data.due_date, pending: true,
            });
            if (kind === 'case_note') (item.details.records ??= []).unshift({
              title: '手机补充案情', content: data.notes, happened_at: new Date(createdAt).toLocaleString('zh-CN'), pending: true,
            });
          } else {
            if (kind === 'todo') item.todos.unshift([data.due_date, data.title, data.notes, '待同步'].filter(Boolean).join(' · '));
            if (kind === 'case_note') item.notes = [item.notes, data.notes + ' · 待同步'].filter(Boolean).join('\n\n');
          }
        }
        model.cases = [...added, ...active.cases];
        if (change) channel?.postMessage({workspace, action: 'changed'});
        resolve();
        draw();
      };
    });
  }
  function schedule(delay = 0) {
    clearTimeout(nextSync);
    if (!stopped && !document.hidden) nextSync = setTimeout(sync, delay);
  }
  function resume() {
    if (stopped || document.hidden || !model.ready) return;
    watchExpiry();
    refreshIndex = true;
    if (syncing) {
      // A suspended GET can block the new network for its entire timeout.
      // Let a submitted write finish and process its receipt exactly once.
      resumePending = true;
      reading?.controller.abort();
    } else schedule();
  }
  // Zero means permanent. Timed grants exceed the browser's 32-bit timer range.
  function watchExpiry() {
    clearTimeout(expiryTimer);
    if (stopped || !model.ready || model.until === 0) return;
    const remaining = model.until * 1000 - Date.now();
    if (remaining <= 0) {
      // Another window may have renewed this workspace in the meantime.
      void transaction().then(() => schedule(), () => revoke());
      return;
    }
    expiryTimer = setTimeout(watchExpiry, Math.min(remaining, 2147483647));
  }
  function showOfflineCases() {
    if (view.isOpen() || document.hidden) return;
    const frame = document.querySelector('.tab-page.active iframe[src*="case-manager"]');
    for (const doc of [document, frame?.contentDocument]) {
      if (doc?.activeElement?.matches('input,textarea,select,[contenteditable=true]') ||
          doc?.querySelector('dialog[open],.modal-overlay.open,.modal-overlay.show,.drawer.show')) return;
    }
    view.open('cases', true);
  }
  function disconnected() {
    const transition = model.connected;
    model.connected = false;
    if (!model.ready || stopped) return;
    draw();
    if (transition) {
      showOfflineCases();
      // Cellular data can stay up during a Wi-Fi change, with no online event.
      schedule(2000);
    }
  }
  async function revoke() {
    if (stopped) return;
    stopped = true;
    clearTimeout(nextSync);
    clearTimeout(expiryTimer);
    document.documentElement.replaceChildren();
    try {
      if (!db) db = await openDb();
      const tx = db.transaction(storeName, 'readwrite');
      const store = tx.objectStore(storeName);
      const read = store.get('active');
      read.onsuccess = () => {
        if (read.result?.workspace === workspace) store.delete('active');
      };
      await new Promise(resolve => { tx.oncomplete = tx.onabort = resolve; });
    } finally {
      channel?.postMessage({workspace, action: 'revoked'});
      location.replace('/phone-pair');
    }
  }

  async function request(path, item) {
    const controller = new AbortController();
    if (!item) reading = {controller, startedAt: Date.now()};
    // Keep the same budget after recovering. A slow but usable LAN can
    // otherwise trigger a new disconnect at every periodic check.
    const timeout = setTimeout(() => controller.abort(), item ? 95000 : path === 'index' ? 30000 : 15000);
    try {
      const response = await fetch('/api/phone-sync/' + path, {
        cache: 'no-store', credentials: 'same-origin', method: item ? 'POST' : 'GET',
        headers: {'X-Stella-Workspace': workspace, 'Content-Type': 'application/json'},
        body: item && JSON.stringify({ id: item.id, kind: item.kind, data: item.data }),
        signal: controller.signal,
      });
      if (response.status === 401) { await revoke(); throw expired(); }
      const result = await response.json().catch(() => ({}));
      if (controller.signal.aborted) throw controller.signal.reason;
      if (!response.ok) throw Object.assign(new Error(result.detail || '电脑暂未确认，稍后自动重试。'), {status: response.status});
      return result;
    } finally {
      clearTimeout(timeout);
      reading = null;
    }
  }

  async function send(op) {
    let result;
    try {
      result = await request('inbox', op);
      if (!Number.isSafeInteger(result.id) || result.id <= 0 ||
          (op.kind === 'case' && result.case_id !== result.id)) throw new Error('未收到有效同步回执');
    } catch (error) {
      if (!error.status || error.status === 403) throw error;
      await transaction(({pending}) => {
        const item = pending.find(row => row.id === op.id);
        if (!item) return;
        item.error = error.message;
        item.blocked = error.status < 500 && ![408,429].includes(error.status);
        item.renameable = error.status === 409 && item.kind === 'case';
        item.retryAt = Date.now() + 60000;
      });
      return false;
    }
    await transaction(({pending, aliases}, active) => {
      const pos = pending.findIndex(row => row.id === op.id);
      if (pos < 0) return;
      pending.splice(pos, 1);
      if (op.kind !== 'case') return;
      aliases[op.id] = result.case_id;
      for (const child of pending) {
        if (child.data.case_id === op.id) child.data.case_id = result.case_id;
      }
      if (!active.cases.some(row => row.id === result.case_id)) {
        active.cases.unshift({ ...op.data, id: result.case_id, todos: [] });
      }
      return 'both';
    });
    if (['case', 'case_note', 'todo'].includes(op.kind)) refreshIndex = true;
    return true;
  }

  async function updateGrant(status) {
    if (!model.ready || !status || status.workspace !== workspace ||
        !Number.isSafeInteger(status.until) || status.until < 0 || status.until === model.until) return;
    await transaction((_, active) => {
      active.until = status.until;
      return 'index';
    });
  }

  async function sync() {
    if (!model.ready || stopped || syncing || document.hidden) return;
    if (model.until !== 0 && model.until <= Date.now() / 1000) return watchExpiry();
    syncing = true;
    resumePending = false;
    let completed = 0;
    try {
      const status = await request('changes');
      if (!status.enabled) return disconnected();
      if (status.workspace !== workspace) {
        model.error = '当前地址对应另一台电脑。请连接原电脑，待同步资料已保留。';
        return disconnected();
      }
      await updateGrant(status);
      if (!model.connected) refreshIndex = true;
      model.connected = true;
      model.error = '';
      model.syncing = !!model.pending.length;
      draw();
      // Defer web fetches until local records are safe. A failed case gates
      // only its own children. No unrelated records wait for conflict review.
      const attempted = new Set();
      while (!document.hidden && !stopped && !resumePending) {
        const ready = model.pending.filter(op => !op.blocked && !(op.retryAt > Date.now()) &&
          !attempted.has(op.id) && typeof op.data.case_id !== 'string');
        const op = ready.find(item => item.kind !== 'link') || ready[0];
        if (!op) break;
        attempted.add(op.id);
        if (await send(op)) completed++;
      }
      if (resumePending) return;
      if (refreshIndex || Date.now() - model.savedAt > 300000) {
        refreshIndex = false;
        const { cases } = await request('index');
        if (!Array.isArray(cases)) throw new Error('电脑未返回案件列表');
        await transaction((_, active) => {
          active.cases = cases;
          active.savedAt = Date.now();
          return 'index';
        });
      }
      if (!stopped && !resumePending) view.reconnected();
    } catch (error) {
      if (stopped || resumePending) return;
      refreshIndex = true;
      if (error.name === 'QuotaExceededError') model.error = '手机储存空间不足，未更新离线资料。';
      else if (error.status) model.error = error.message;
      else disconnected();
    } finally {
      syncing = model.syncing = false;
      if (!stopped) {
        if (completed) {
          model.notice = '已同步 ' + completed + ' 项到电脑';
          window.dispatchEvent(new Event('stella:phone-inbox-saved'));
        }
        draw();
        const immediate = model.connected && !model.error && (refreshIndex ||
          model.pending.some(op => !op.blocked && !(op.retryAt > Date.now()) && typeof op.data.case_id !== 'string'));
        schedule(resumePending ? 0 : immediate ? 200 : !model.connected ? 5000 : standalone || model.pending.length ? 15000 : 300000);
      }
    }
  }
  async function add(kind, values) {
    if (!model.ready) throw new Error('手机尚未准备好离线储存，请稍后重试。');
    const data = {...values};
    const identity = id();
    await transaction(({pending, aliases}) => {
      if (data.case_id != null) {
        data.case_id = aliases[data.case_id] || data.case_id;
        if (!model.cases.some(c => c.id === data.case_id && !c.archived)) throw new Error('请重新选择在办案件。');
      }
      pending.push({id: identity, kind, data, createdAt: Date.now()});
    }).catch(error => {
      if (error.name === 'QuotaExceededError') throw new Error('手机空间不足，未保存。请先复制原文。');
      throw error;
    });
    model.notice = '已保存在手机，连接电脑后自动同步';
    draw();
    schedule(100);
    return identity;
  }
  async function remove(identity) {
    if (model.syncing) throw new Error('正在同步，请稍后再操作。');
    await transaction(({pending}) => {
      if (pending.some(op => op.data.case_id === identity)) throw new Error('请先处理该案件的待办和记录。');
      const index = pending.findIndex(op => op.id === identity);
      if (index >= 0) pending.splice(index, 1);
    });
  }
  async function rename(identity, title) {
    if (model.syncing) throw new Error('正在同步，请稍后再操作。');
    await transaction(({pending}) => {
      const parent = pending.find(op => op.id === identity);
      if (!parent?.renameable || !title.trim()) throw new Error('请核对待同步的案件名称和当事人信息。');
      const fresh = id();
      Object.assign(parent, {id: fresh, error: '', retryAt: 0, blocked: false, renameable: false});
      parent.data.title = title.trim();
      for (const op of pending) if (op.data.case_id === identity) op.data.case_id = fresh;
    });
    schedule();
  }
  async function retry() {
    await transaction(({pending}) => {
      for (const op of pending) { op.blocked = false; op.retryAt = 0; }
    });
    resume();
  }

  window.StellaOffline = {
    add, retry, remove, rename, revoke, disconnected,
    get offline() { return !model.connected; },
    changed(areas, status, retryStartedAt = 0) {
      // Replace only reads older than the successful retry. A newer check
      // is already on the recovered network. Writes always keep their receipt.
      if (!model.connected && reading && reading.startedAt < retryStartedAt &&
          status?.enabled && status.workspace === workspace) {
        return resume();
      }
      void updateGrant(status).catch(() => schedule());
      if (areas.includes('cases')) refreshIndex = true;
      if (refreshIndex || !model.connected) schedule(400);
    },
  };
  async function prepare() {
    try {
      db = await openDb();
      await transaction(null, true);
    } catch (error) {
      model.error = error.name === 'Error' ? error.message : '无法保存离线资料，请检查浏览器储存权限和手机空间。';
      draw();
      return;
    }
    if (!model.connected && !standalone) showOfflineCases();
    schedule();
    if (!standalone && navigator.serviceWorker) {
      try {
        await navigator.serviceWorker.register('/phone-offline-sw.js', {updateViaCache: 'none'});
        const reg = await navigator.serviceWorker.ready;
        model.installed = !!reg.active && !!(await caches.match('/phone-offline'));
        draw();
      } catch { /* The entry explicitly indicates that reopening offline isn't available. */ }
    }
  }
  if (channel) channel.onmessage = event => {
    if (event.data?.workspace !== workspace || stopped) return;
    if (event.data.action === 'revoked') void revoke();
    else transaction().catch(() => revoke());
  };
  window.addEventListener('online', resume);
  navigator.connection?.addEventListener('change', resume);
  window.addEventListener('focus', () => { if (!model.connected) resume(); });
  window.addEventListener('offline', disconnected);
  window.addEventListener('pageshow', e => { if (e.persisted) resume(); });
  document.addEventListener('visibilitychange', resume);
  void prepare();
})();
