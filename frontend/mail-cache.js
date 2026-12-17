// The workspace and its retained mailbox frames share one migration and write queue.
(function () {
  'use strict';
  if (window.StellaMailCache) return;
  try {
    if (window.parent.StellaMailCache) {
      window.StellaMailCache = window.parent.StellaMailCache;
      return;
    }
  } catch (_) { /* A standalone mailbox can have a cross-origin parent. */ }

  const keyFor = (account, folder) => 'qqmail_cache_v3_' + account + '_' + folder;
  let connection;

  function openDatabase() {
    if (connection) return connection;
    connection = new Promise((resolve, reject) => {
      const request = indexedDB.open('stella-mail-cache', 1);
      let expired = false;
      const fail = () => {
        expired = true;
        clearTimeout(timer);
        reject(new Error('邮件缓存暂不可用'));
      };
      const timer = setTimeout(fail, 1500);
      request.onblocked = request.onerror = fail;
      request.onupgradeneeded = () => request.result.createObjectStore('folders');
      request.onsuccess = () => {
        clearTimeout(timer);
        const db = request.result;
        if (expired) { db.close(); return; }
        db.onversionchange = () => { connection = null; db.close(); };
        db.onclose = () => { connection = null; };
        resolve(db);
      };
    });
    return connection;
  }

  // Resolve only after commit, including when a successful put is later aborted.
  async function transaction(mode, action) {
    const db = await openDatabase();
    return new Promise((resolve, reject) => {
      const tx = db.transaction('folders', mode);
      tx.onabort = () => reject(tx.error || new Error('邮件缓存操作已中止'));
      const request = action(tx.objectStore('folders'));
      tx.oncomplete = () => resolve(request.result);
    });
  }

  const get = key => transaction('readonly', store => store.get(key));
  const put = (key, raw) => transaction('readwrite', store => {
    const request = store.put(raw, key);
    store.transaction.commit?.();
    return request;
  });

  function parse(raw) {
    if (!raw) return null;
    try {
      const data = JSON.parse(raw);
      if (typeof data?.scope === 'string' && data.scope && Array.isArray(data.order)
          && data.mails && typeof data.mails === 'object' && !Array.isArray(data.mails)) return data;
    } catch (_) { /* A damaged cache cannot establish mailbox identity. */ }
    return null;
  }

  async function migrate() {
    const keys = [];
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (/^qqmail_cache_v[123]_.+/.test(key)) keys.push(key);
      }
    } catch (_) { return; }

    // Keep the original strings and versioned keys. V1/V2 lack UIDVALIDITY
    // and are never candidates for reads, even when the account name matches.
    for (const key of keys) {
      try {
        const raw = localStorage.getItem(key);
        if (!raw || (key.startsWith('qqmail_cache_v3_') && !parse(raw))) continue;
        await transaction('readwrite', store => {
          const request = store.get(key);
          request.onsuccess = () => {
            if (request.result !== undefined) return;
            try { store.put(raw, key); } catch (_) { store.transaction.abort(); }
          };
          return request;
        });
        // A second transaction verifies durability. A concurrent tab may have
        // refreshed either copy since the first read; never remove its update.
        if (await get(key) === raw && localStorage.getItem(key) === raw) localStorage.removeItem(key);
      } catch (_) { /* Leave the source intact and retry on the next launch. */ }
    }
  }

  // Serialize quota retries with later snapshots and UID invalidations.
  let pending = migrate();
  function enqueue(action, fallback) {
    const result = pending.then(action).catch(() => fallback);
    pending = result.then(() => {});
    return result;
  }

  function read(account, folder, scope) {
    const key = keyFor(account, folder);
    return enqueue(async () => {
      let raw;
      try { raw = await get(key); } catch (_) { /* Offline storage unavailable. */ }
      const cache = parse(raw ?? localStorage.getItem(key));
      return scope && cache?.scope === scope ? cache : null;
    }, null);
  }

  function write(account, folder, cache) {
    const key = keyFor(account, folder);
    let raw;
    try { raw = JSON.stringify(cache); } catch (_) { return Promise.resolve(false); }
    return enqueue(async () => {
      try {
        await put(key, raw);
      } catch (error) {
        if (error.name !== 'QuotaExceededError') return false;
        const summaries = JSON.stringify(JSON.parse(raw), (field, value) => field === '_detail' ? undefined : value);
        if (summaries === raw) return false;
        await put(key, summaries);
      }
      return true;
    }, false);
  }

  function invalidate(account, folder, scope) {
    const key = keyFor(account, folder);
    return enqueue(() => transaction('readwrite', store => {
      const request = store.get(key);
      request.onsuccess = () => {
        if (scope && parse(request.result)?.scope === scope) store.delete(key);
      };
      return request;
    }), null);
  }

  window.StellaMailCache = { read, write, invalidate };
})();
