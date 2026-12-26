
async function* readNdjson(response) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let tail = '';
  try {
    while (true) {
      const { done, value } = await reader.read();
      tail += decoder.decode(value, { stream: !done });
      const lines = tail.split('\n');
      tail = done ? '' : lines.pop();
      for (const line of lines) {
        if (line.trim()) yield JSON.parse(line);
      }
      if (done) return;
    }
  } finally {
    reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}

async function apiFetch(path, options = {}) {
  const url = path.startsWith('http') ? path : `${API_BASE}${path}`;
  const method = String(options.method || 'GET').toUpperCase();
  console.log('apiFetch:', method, url);
  // 单次调用可通过 options.timeoutMs 覆盖默认超时（如扫描版 PDF 需逐页 OCR，解析耗时可达数分钟）
  const timeoutOverride = Number(options.timeoutMs) > 0 ? Number(options.timeoutMs) : 0;
  const fetchOptions = { ...options };
  delete fetchOptions.timeoutMs;
  const articleRead = isArticleOfflineRead(url, method);
  const caseResearchRead = isCaseResearchOfflineRead(url, method);
  if (articleRead && articleOfflineMode && articleOfflineReady) {
    const now = Date.now();
    if (now - articleLastOnlineProbeAt < 8000) return articleOfflineApi(url);
    articleLastOnlineProbeAt = now;
  }
  if (caseResearchRead && caseResearchOfflineMode && caseResearchOfflineReady) {
    const now = Date.now();
    if (now - caseResearchLastOnlineProbeAt < 8000) return caseResearchOfflineApi(url);
    caseResearchLastOnlineProbeAt = now;
  }
  let res;
  try {
    res = await fetchWithTimeout(url, fetchOptions, timeoutOverride || apiTimeoutFor(method, articleRead, caseResearchRead));
  } catch (e) {
    if (articleRead) {
      if (await isServerReachable(5000)) {
        res = await fetchWithTimeout(url, fetchOptions, 30000);
      } else {
      const data = articleOfflineApi(url);
      articleOfflineMode = true;
      if (!articleOfflineToastShown && typeof showToast === 'function') {
        showToast('已切换到最近100篇文章离线缓存');
        articleOfflineToastShown = true;
      }
      return data;
      }
    } else if (caseResearchRead) {
      if (await isServerReachable(5000)) {
        res = await fetchWithTimeout(url, fetchOptions, 30000);
      } else {
        const data = caseResearchOfflineApi(url);
        caseResearchOfflineMode = true;
        if (!caseResearchOfflineToastShown && typeof showToast === 'function') {
          showToast('已切换到案件研究离线缓存');
          caseResearchOfflineToastShown = true;
        }
        return data;
      }
    } else {
      throw e;
    }
  }
  console.log('apiFetch response:', res.status, res.statusText);
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    let message = err.detail || err.message || res.statusText || '请求失败';
    if (Array.isArray(message)) {
      message = message.map(item => {
        if (typeof item === 'string') return item;
        const loc = Array.isArray(item.loc) ? item.loc.join('.') : '';
        return [loc, item.msg].filter(Boolean).join(': ') || JSON.stringify(item);
      }).join('\n');
    } else if (message && typeof message === 'object') {
      message = JSON.stringify(message);
    }
    const error = new Error(message);
    error.status = res.status;
    throw error;
  }
  noteServerSuccess();
  if (articleRead) {
    articleOfflineMode = false;
    articleOfflineToastShown = false;
  }
  if (caseResearchRead) {
    caseResearchOfflineMode = false;
    caseResearchOfflineToastShown = false;
  }
  return res.json();
}

function hasCaseManagerOfflineSnapshot(timeoutMs = 400) {
  return new Promise(resolve => {
    if (!('indexedDB' in window)) return resolve(false);
    const timer = setTimeout(() => resolve(false), timeoutMs);
    const req = indexedDB.open('legal-kb-case-manager', 1);
    req.onerror = () => { clearTimeout(timer); resolve(false); };
    req.onupgradeneeded = () => {
      req.transaction.abort();
      clearTimeout(timer);
      resolve(false);
    };
    req.onsuccess = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains('snapshots')) {
        db.close();
        clearTimeout(timer);
        resolve(false);
        return;
      }
      const tx = db.transaction('snapshots', 'readonly');
      // Startup only checks existence. Leave the full case snapshot in IndexedDB.
      const getReq = tx.objectStore('snapshots').getKey('latest');
      getReq.onsuccess = () => {
        clearTimeout(timer);
        resolve(!!getReq.result);
      };
      getReq.onerror = () => {
        clearTimeout(timer);
        resolve(false);
      };
      tx.oncomplete = () => db.close();
    };
  });
}

async function isServerReachable(timeoutMs = 3500) {
  try {
    const res = await fetchWithTimeout(`/api/server-status?_=${Date.now()}`, { cache: 'no-store' }, timeoutMs);
    return !!res && res.ok;
  } catch (e) {
    return false;
  }
}

let connectivityMonitorTimer = null;
let connectivityProbeFailures = 0;
let connectivityProbeRunning = false;
let serverConnectionOnline = null;
let serverLastSuccessAt = 0;
let serverFailedProbeCount = 0;

function applyServerConnectionState(online, force = false) {
  const previousOnline = serverConnectionOnline;
  if (!online && !force) {
    serverFailedProbeCount += 1;
    const recentlySucceeded = serverLastSuccessAt && Date.now() - serverLastSuccessAt < 15000;
    if (recentlySucceeded || (serverConnectionOnline === true && serverFailedProbeCount < 2)) {
      return serverConnectionOnline;
    }
  }
  if (online) {
    serverLastSuccessAt = Date.now();
    serverFailedProbeCount = 0;
  }
  serverConnectionOnline = online;
  if (articleOfflineReady) articleOfflineMode = !online;
  if (caseResearchOfflineReady) caseResearchOfflineMode = !online;
  if (previousOnline !== online || force) applyHomeOfflineLayout();
  if (online) {
    articleOfflineToastShown = false;
    caseResearchOfflineToastShown = false;
  }
  return online;
}

function noteServerSuccess() {
  applyServerConnectionState(true);
}

function refreshAfterOnlineTransition() {
  recoverArticleOnlineIfPossible(true);
  recoverCaseResearchOnlineIfPossible(true);
  Promise.allSettled([loadStats(), loadDomains(), loadAuthors(), loadCustomTags()]);
}

function handleServerProbeResult(online, refresh = true) {
  const previous = serverConnectionOnline;
  const effectiveOnline = applyServerConnectionState(online);
  connectivityProbeFailures = effectiveOnline ? 0 : Math.min(connectivityProbeFailures + 1, 6);
  // A short backend restart may finish before the monitor ever marks it offline.
  if (online && appStartupComplete && searchScopeRetryNeeded) void syncSearchScopeFromServer();
  if (effectiveOnline && previous !== true && refresh && appStartupComplete) refreshAfterOnlineTransition();
  return effectiveOnline;
}

async function probeServerConnection({ refresh = true, timeoutMs } = {}) {
  if (connectivityProbeRunning) return null;
  connectivityProbeRunning = true;
  try {
    const baseTimeout = timeoutMs || (serverConnectionOnline === false ? 10000 : 5000);
    let online = await isServerReachable(baseTimeout);
    // 单次探测失败不足以定性：立即用短超时复核一次。
    // Tailscale 中继切换/移动网络抖动常造成秒级停顿，双确认可大幅减少误判离线。
    if (!online && serverConnectionOnline !== false) {
      online = await isServerReachable(3000);
    }
    return handleServerProbeResult(online, refresh);
  } finally {
    connectivityProbeRunning = false;
  }
}

function startConnectivityMonitor() {
  if (connectivityMonitorTimer) return;
  const schedule = () => {
    const onlineDelay = 30000;
    const offlineDelay = Math.min(300000, 30000 * Math.pow(2, Math.max(0, connectivityProbeFailures - 1)));
    const delay = document.hidden ? 300000 : (serverConnectionOnline === false ? offlineDelay : onlineDelay);
    connectivityMonitorTimer = window.setTimeout(async () => {
      connectivityMonitorTimer = null;
      if (!document.hidden) await probeServerConnection();
      schedule();
    }, delay);
  };
  schedule();
}

let articleRecoveringOnline = false;
async function recoverArticleOnlineIfPossible(confirmedOnline = false) {
  if (articleRecoveringOnline || (!confirmedOnline && !articleOfflineReady && !pendingKnowledgeLinks().length)) return;
  articleRecoveringOnline = true;
  articleLastOnlineProbeAt = 0;
  try {
    const online = confirmedOnline || await isServerReachable(5000);
    if (!online) return;
    articleOfflineMode = false;
    articleOfflineToastShown = false;
    await syncPendingKnowledgeLinks(true);
    scheduleOfflineSnapshotRefresh({ delay: 30000 });
    if (typeof loadArticles === 'function') {
      loadArticles().catch(e => console.warn('恢复在线文章列表失败:', e));
    }
  } finally {
    articleRecoveringOnline = false;
  }
}

window.addEventListener('pageshow', () => probeServerConnection());
window.addEventListener('focus', () => probeServerConnection());
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) probeServerConnection();
});

let caseResearchRecoveringOnline = false;
async function recoverCaseResearchOnlineIfPossible(confirmedOnline = false) {
  if (caseResearchRecoveringOnline || !caseResearchOfflineReady) return;
  caseResearchRecoveringOnline = true;
  caseResearchLastOnlineProbeAt = 0;
  try {
    const online = confirmedOnline || await isServerReachable(5000);
    if (!online) return;
    caseResearchOfflineMode = false;
    caseResearchOfflineToastShown = false;
    await syncPendingCaseResearchOps();
    scheduleOfflineSnapshotRefresh({ delay: 30000 });
  } finally {
    caseResearchRecoveringOnline = false;
  }
}

window.addEventListener('online', () => probeServerConnection());
// iOS 在后台挂起或切换网络时会触发并不可靠的 offline 事件（Tailscale 仍在路由）。
// 离线状态一律以服务器探针结果为准，这里只触发重新探测，不再强制切换。
window.addEventListener('offline', () => {
  if (!document.hidden) probeServerConnection();
});

/* ─────────────────────────────────────────────
   统计 & 侧边栏初始化
───────────────────────────────────────────── */
async function loadStats() {
  // Imports, deletion and restoration refresh library counts together.
  void loadLawDirectory();
  try {
    const stats = await apiFetch('/api/stats');
    setTextIfExists('stat-total', stats.total);
    setTextIfExists('stat-url', stats.url_count);
    setTextIfExists('stat-file', stats.file_count);
    setTextIfExists('stat-overview-total', stats.total);
    setTextIfExists('stat-overview-notes', stats.articles_with_notes || 0);
    setTextIfExists('stat-overview-url', stats.url_count);
    setTextIfExists('stat-overview-file', stats.file_count);
    setTextIfExists('nav-total', stats.total);
    setTextIfExists('nav-url', stats.url_count);
    setTextIfExists('nav-file', stats.file_count);
    setTextIfExists('nav-notes', stats.note_count || 0);
  } catch (e) { /* ignore */ }
}

function setTextIfExists(id, value) {
  const el = $(id);
  if (el) el.textContent = value;
}

function refreshNavCounts() {
  loadStats();
}
