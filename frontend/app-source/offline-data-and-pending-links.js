
/* ─────────────────────────────────────────────
   API 请求
───────────────────────────────────────────── */
const API_BASE = '';
const CLIENT_VERSION = '2026.08.21-web-import-timeout';

function fetchWithTimeout(url, options = {}, timeoutMs = 0) {
  if (!timeoutMs || typeof AbortController === 'undefined') return fetch(url, options);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  return fetch(url, { ...options, signal: controller.signal }).finally(() => clearTimeout(timer));
}

function apiTimeoutFor(method, articleRead, caseResearchRead = false) {
  if (method !== 'GET') return 30000;
  if (caseResearchRead) return caseResearchOfflineMode && caseResearchOfflineReady ? 5000 : 30000;
  if (!articleRead) return 15000;
  if (articleOfflineMode && articleOfflineReady) return 5000;
  return articleOfflineReady ? 15000 : 30000;
}

const ARTICLE_OFFLINE_DB_NAME = 'legal-kb-articles-offline';
const ARTICLE_OFFLINE_DB_VERSION = 1;
const ARTICLE_OFFLINE_STORE = 'snapshots';
const ARTICLE_OFFLINE_KEY = 'recent100-max800kb-v2';
const ARTICLE_OFFLINE_LEGACY_KEYS = ['recent100'];
const ARTICLE_OFFLINE_SYNCED_AT_KEY = 'legal_kb_articles_offline_synced_at_v2';
const ARTICLE_OFFLINE_LEGACY_SYNCED_AT_KEYS = ['legal_kb_articles_offline_synced_at'];
const ARTICLE_OFFLINE_MAX_CONTENT_BYTES = 800 * 1024;
const ARTICLE_IMAGE_CACHE_NAME = 'legal-kb-article-images-v1';
const ARTICLE_OFFLINE_REFRESH_AGE = 12 * 60 * 60 * 1000;
let articleOfflineSnapshot = null;
let articleOfflineReady = false;
let articleOfflineMode = false;
let articleOfflineToastShown = false;
let articleLastOnlineProbeAt = 0;
let articleOfflineCacheGeneration = 0;
let articleOfflineClearing = false;
let articleOfflineImageCachePromise = null;
const PENDING_KNOWLEDGE_LINKS_KEY = 'legal_kb_pending_knowledge_links';
const CASE_RESEARCH_OFFLINE_DB_NAME = 'legal-kb-case-research-offline';
const CASE_RESEARCH_OFFLINE_DB_VERSION = 1;
const CASE_RESEARCH_OFFLINE_STORE = 'snapshots';
const CASE_RESEARCH_OFFLINE_KEY = 'all';
const CASE_RESEARCH_OFFLINE_SYNCED_AT_KEY = 'legal_kb_case_research_offline_synced_at';
const CASE_RESEARCH_OFFLINE_REFRESH_AGE = 60 * 60 * 1000;
let caseResearchOfflineSnapshot = null;
let caseResearchOfflineReady = false;
let caseResearchOfflineMode = false;
let caseResearchOfflineToastShown = false;
let caseResearchLastOnlineProbeAt = 0;
const CASE_RESEARCH_PENDING_KEY = 'legal_kb_case_research_pending_ops';
let offlineSnapshotRefreshTimer = null;
let offlineSnapshotRefreshRunning = false;
let forceArticleSnapshotRefresh = false;
let forceResearchSnapshotRefresh = false;
let lastOfflineCacheUserActivityAt = Date.now();

function noteOfflineCacheUserActivity() {
  lastOfflineCacheUserActivityAt = Date.now();
}

['pointerdown', 'touchstart', 'keydown', 'scroll'].forEach(eventName => {
  document.addEventListener(eventName, noteOfflineCacheUserActivity, { passive: true, capture: true });
});

function offlineSnapshotSyncedAt(key, snapshot) {
  const stored = Number(localStorage.getItem(key) || 0);
  if (stored) return stored;
  const generated = Date.parse(snapshot?.generated_at || '');
  return Number.isFinite(generated) ? generated : 0;
}

function offlineSnapshotNeedsRefresh(key, snapshot, maxAge) {
  const syncedAt = offlineSnapshotSyncedAt(key, snapshot);
  return !syncedAt || Date.now() - syncedAt >= maxAge;
}

function scheduleOfflineSnapshotRefresh({ forceArticle = false, forceResearch = false, delay = 30000 } = {}) {
  if (document.documentElement.dataset.phoneSync === 'lan') return false;
  forceArticleSnapshotRefresh ||= forceArticle;
  forceResearchSnapshotRefresh ||= forceResearch;
  if ((forceArticle || forceResearch) && offlineSnapshotRefreshTimer) {
    clearTimeout(offlineSnapshotRefreshTimer);
    offlineSnapshotRefreshTimer = null;
  }
  if (offlineSnapshotRefreshTimer || offlineSnapshotRefreshRunning) return;
  offlineSnapshotRefreshTimer = window.setTimeout(async () => {
    offlineSnapshotRefreshTimer = null;
    const userIsActive = Date.now() - lastOfflineCacheUserActivityAt < 15000;
    if (document.hidden || serverConnectionOnline !== true || userIsActive) {
      scheduleOfflineSnapshotRefresh({ delay: 15000 });
      return;
    }
    offlineSnapshotRefreshRunning = true;
    const articleGeneration = articleOfflineCacheGeneration;
    const refreshArticle = forceArticleSnapshotRefresh || offlineSnapshotNeedsRefresh(
      ARTICLE_OFFLINE_SYNCED_AT_KEY, articleOfflineSnapshot, ARTICLE_OFFLINE_REFRESH_AGE
    );
    const refreshResearch = forceResearchSnapshotRefresh || offlineSnapshotNeedsRefresh(
      CASE_RESEARCH_OFFLINE_SYNCED_AT_KEY, caseResearchOfflineSnapshot, CASE_RESEARCH_OFFLINE_REFRESH_AGE
    );
    forceArticleSnapshotRefresh = false;
    forceResearchSnapshotRefresh = false;
    try {
      if (refreshResearch) await syncCaseResearchOfflineSnapshot(true);
      if (refreshArticle && articleGeneration === articleOfflineCacheGeneration) await syncArticleOfflineSnapshot(true);
    } finally {
      offlineSnapshotRefreshRunning = false;
      if (forceArticleSnapshotRefresh || forceResearchSnapshotRefresh) {
        scheduleOfflineSnapshotRefresh({ delay: 5000 });
      }
    }
  }, Math.max(0, delay));
}

function openArticleOfflineDb() {
  return new Promise((resolve, reject) => {
    if (!('indexedDB' in window)) return reject(new Error('当前浏览器不支持文章离线缓存'));
    const req = indexedDB.open(ARTICLE_OFFLINE_DB_NAME, ARTICLE_OFFLINE_DB_VERSION);
    req.onupgradeneeded = () => {
      if (!req.result.objectStoreNames.contains(ARTICLE_OFFLINE_STORE)) {
        req.result.createObjectStore(ARTICLE_OFFLINE_STORE);
      }
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function readArticleOfflineSnapshot() {
  const db = await openArticleOfflineDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(ARTICLE_OFFLINE_STORE, 'readonly');
    const req = tx.objectStore(ARTICLE_OFFLINE_STORE).get(ARTICLE_OFFLINE_KEY);
    req.onsuccess = () => resolve(req.result || null);
    req.onerror = () => reject(req.error);
    tx.oncomplete = () => db.close();
  });
}

async function writeArticleOfflineSnapshot(snapshot, generation = articleOfflineCacheGeneration) {
  const db = await openArticleOfflineDb();
  if (generation !== articleOfflineCacheGeneration) {
    db.close();
    return;
  }
  return new Promise((resolve, reject) => {
    const tx = db.transaction(ARTICLE_OFFLINE_STORE, 'readwrite');
    const store = tx.objectStore(ARTICLE_OFFLINE_STORE);
    store.put(snapshot, ARTICLE_OFFLINE_KEY);
    ARTICLE_OFFLINE_LEGACY_KEYS.forEach(key => store.delete(key));
    tx.oncomplete = () => { db.close(); resolve(); };
    tx.onerror = () => { db.close(); reject(tx.error); };
  });
}

// The merge has committed. A failed directory refresh must not bring back the
// source, and older snapshot downloads must not undo the remapped articles.
function cacheMergedDomainNode(plan, result) {
  ++domainDirectoryRequestVersion;
  const roots = _domainsEditorCache || [];
  const source = roots.flatMap(root => root.children || []).find(child => child.id === plan.source_id);
  const aliases = new Set([plan.source_id, ...(source?.merged_ids || [])]);
  for (const root of roots) {
    root.children = (root.children || []).filter(child => child.id !== plan.source_id);
    const target = root.children.find(child => child.id === result.id);
    if (!target) continue;
    if (Number.isInteger(result.domain_count)) root.count = result.domain_count;
    target.count = result.count;
    target.merged_ids = [...new Set([...(target.merged_ids || []), ...aliases])];
  }
  writeNavDirectoryCache(DOMAINS_OFFLINE_CACHE_KEY, roots);

  ++articleOfflineCacheGeneration;
  if (!articleOfflineSnapshot || articleOfflineClearing) return;
  const articles = articleOfflineSnapshot.articles.map(article => {
    if (!article.subcategory_ids?.some(id => aliases.has(id))) return article;
    return {
      ...article,
      domains: [...new Set([...article.domains, result.domain])],
      subcategory_ids: [...new Set(article.subcategory_ids.map(id => aliases.has(id) ? result.id : id))]
    };
  });
  articleOfflineSnapshot = {...articleOfflineSnapshot, articles};
  return writeArticleOfflineSnapshot(articleOfflineSnapshot).catch(() => {
    showToast('分类已合并，文章离线缓存更新失败', 'warning');
  });
}

function articleOfflineContentByteLength(value) {
  const text = String(value || '');
  if (typeof TextEncoder !== 'undefined') return new TextEncoder().encode(text).byteLength;
  return unescape(encodeURIComponent(text)).length;
}

function enforceArticleOfflineSizeLimit(snapshot) {
  if (!snapshot || !Array.isArray(snapshot.articles)) return snapshot;
  const articles = snapshot.articles.filter(article =>
    articleOfflineContentByteLength(article?.content) <= ARTICLE_OFFLINE_MAX_CONTENT_BYTES
  );
  return {
    ...snapshot,
    version: Math.max(Number(snapshot.version || 0), 2),
    max_content_bytes: ARTICLE_OFFLINE_MAX_CONTENT_BYTES,
    client_excluded_oversized: snapshot.articles.length - articles.length,
    articles,
  };
}

async function initArticleOfflineSupport() {
  if (articleOfflineClearing || document.documentElement.dataset.phoneSync === 'lan') return false;
  const generation = articleOfflineCacheGeneration;
  try {
    const snapshot = await readArticleOfflineSnapshot();
    if (snapshot && generation === articleOfflineCacheGeneration) {
      articleOfflineSnapshot = enforceArticleOfflineSizeLimit(snapshot);
      articleOfflineReady = true;
    }
  } catch (e) {
    console.warn('读取文章离线缓存失败:', e);
  }
}

async function syncArticleOfflineSnapshot(silent = true) {
  if (articleOfflineClearing || document.documentElement.dataset.phoneSync === 'lan') return false;
  const cacheGeneration = articleOfflineCacheGeneration;
  try {
    const timeout = articleOfflineReady ? 120000 : 180000;
    const res = await fetchWithTimeout('/api/articles/offline-snapshot?limit=100', { cache: 'no-store' }, timeout);
    if (!res.ok) throw new Error('文章离线快照更新失败');
    const snapshot = enforceArticleOfflineSizeLimit(await res.json());
    if (cacheGeneration !== articleOfflineCacheGeneration) return false;
    await writeArticleOfflineSnapshot(snapshot);
    if (cacheGeneration !== articleOfflineCacheGeneration) return false;
    const imageCachePromise = cacheArticleSnapshotImages(snapshot, cacheGeneration);
    articleOfflineImageCachePromise = imageCachePromise;
    try {
      await imageCachePromise;
    } finally {
      if (articleOfflineImageCachePromise === imageCachePromise) articleOfflineImageCachePromise = null;
    }
    if (cacheGeneration !== articleOfflineCacheGeneration) return false;
    articleOfflineSnapshot = snapshot;
    articleOfflineReady = true;
    articleOfflineMode = false;
    ARTICLE_OFFLINE_LEGACY_SYNCED_AT_KEYS.forEach(key => localStorage.removeItem(key));
    localStorage.setItem(ARTICLE_OFFLINE_SYNCED_AT_KEY, String(Date.now()));
    if (!silent && typeof showToast === 'function') showToast('最近100篇文章已缓存');
    return true;
  } catch (e) {
    if (!silent && articleOfflineReady && typeof showToast === 'function') showToast('当前使用上次文章离线缓存');
    return false;
  }
}

function pendingKnowledgeLinks() {
  try {
    const links = JSON.parse(localStorage.getItem(PENDING_KNOWLEDGE_LINKS_KEY) || '[]');
    return Array.isArray(links) ? links : [];
  } catch (e) {
    return [];
  }
}

function savePendingKnowledgeLinks(links) {
  localStorage.setItem(PENDING_KNOWLEDGE_LINKS_KEY, JSON.stringify(links || []));
  renderPendingKnowledgeQueue();
}

function makePendingKnowledgeId() {
  return `link-${Date.now()}-${Math.floor(Math.random() * 1000000)}`;
}

function normalizeKnowledgeUrl(url) {
  return String(url || '').trim();
}

function enqueuePendingKnowledgeLink(url) {
  const normalized = normalizeKnowledgeUrl(url);
  const links = pendingKnowledgeLinks();
  const existing = links.find(item => normalizeKnowledgeUrl(item.url) === normalized);
  if (existing) {
    existing.status = 'pending';
    existing.last_error = '';
    existing.updated_at = new Date().toISOString();
    savePendingKnowledgeLinks(links);
    return existing;
  }
  const item = {
    id: makePendingKnowledgeId(),
    url: normalized,
    status: 'pending',
    attempts: 0,
    queued_at: new Date().toISOString(),
    last_error: '',
  };
  links.unshift(item);
  savePendingKnowledgeLinks(links);
  return item;
}

function removePendingKnowledgeLink(id) {
  savePendingKnowledgeLinks(pendingKnowledgeLinks().filter(item => item.id !== id));
}

function pendingKnowledgeHostname(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, '');
  } catch (e) {
    return '网页链接';
  }
}

function renderPendingKnowledgeQueue() {
  const box = typeof $ === 'function' ? $('pending-knowledge-queue') : null;
  if (!box) return;
  const links = pendingKnowledgeLinks();
  if (!links.length) {
    box.style.display = 'none';
    box.innerHTML = '';
    return;
  }
  box.style.display = 'block';
  const pendingCount = links.filter(item => item.status !== 'syncing').length;
  box.innerHTML = `
    <div class="pending-knowledge-head">
      <div>
        <strong>待上传知识队列</strong>
        <span>${pendingCount} 条链接等待恢复 Tailscale 后收录</span>
      </div>
      <button type="button" class="btn-secondary pending-knowledge-sync" onclick="syncPendingKnowledgeLinks(false)">立即同步</button>
    </div>
    <div class="pending-knowledge-list">
      ${links.map(item => `
        <div class="pending-knowledge-item">
          <div class="pending-knowledge-main">
            <div class="pending-knowledge-title">${escapeHtml(pendingKnowledgeHostname(item.url))}</div>
            <div class="pending-knowledge-url">${escapeHtml(item.url)}</div>
            ${item.last_error ? `<div class="pending-knowledge-error">${escapeHtml(item.last_error)}</div>` : ''}
          </div>
          <button type="button" class="btn-icon pending-knowledge-remove" aria-label="移除" onclick="removePendingKnowledgeLink('${escapeAttr(item.id)}')"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
        </div>
      `).join('')}
    </div>
  `;
}

async function submitKnowledgeLinkDirect(url) {
  const form = new FormData();
  form.append('url', url);
  const res = await fetchWithTimeout('/api/submit/url', { method: 'POST', body: form }, 90000);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || data.message || res.statusText || '知识链接上传失败');
  return data;
}

let pendingKnowledgeSyncing = false;
async function syncPendingKnowledgeLinks(silent = true) {
  const links = pendingKnowledgeLinks();
  if (pendingKnowledgeSyncing || !links.length) return false;
  if (!(await isServerReachable(2500))) {
    if (!silent && typeof showToast === 'function') showToast('当前无法连接 Mac，待上传队列会继续保留', 'warning');
    renderPendingKnowledgeQueue();
    return false;
  }
  pendingKnowledgeSyncing = true;
  let changed = false;
  let completed = 0;
  const remaining = [];
  try {
    for (const item of links) {
      const next = { ...item, status: 'syncing', attempts: Number(item.attempts || 0) + 1 };
      try {
        savePendingKnowledgeLinks([...remaining, next, ...links.slice(links.indexOf(item) + 1)]);
        const data = await submitKnowledgeLinkDirect(item.url);
        if (data?.duplicate || data?.success) {
          completed += 1;
          changed = true;
        } else {
          remaining.push({ ...next, status: 'pending', last_error: data?.message || '上传未完成，稍后会重试' });
        }
      } catch (e) {
        remaining.push({ ...next, status: 'pending', last_error: e.message || '上传失败，稍后会重试' });
      }
    }
  } finally {
    pendingKnowledgeSyncing = false;
  }
  savePendingKnowledgeLinks(remaining);
  if (changed) {
    scheduleOfflineSnapshotRefresh({ forceArticle: true, delay: 5000 });
    loadArticles().catch(() => {});
    loadStats().catch(() => {});
    loadDomains().catch(() => {});
    loadAuthors().catch(() => {});
  }
  if (completed && typeof showToast === 'function') {
    showToast(`待上传知识已同步 ${completed} 条`);
  } else if (!silent && remaining.length && typeof showToast === 'function') {
    showToast('暂未同步成功，队列会继续保留', 'warning');
  }
  return completed > 0 && remaining.length === 0;
}

function openCaseResearchOfflineDb() {
  return new Promise((resolve, reject) => {
    if (!('indexedDB' in window)) return reject(new Error('当前浏览器不支持案件研究离线缓存'));
    const req = indexedDB.open(CASE_RESEARCH_OFFLINE_DB_NAME, CASE_RESEARCH_OFFLINE_DB_VERSION);
    req.onupgradeneeded = () => req.result.createObjectStore(CASE_RESEARCH_OFFLINE_STORE);
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function readCaseResearchOfflineSnapshot() {
  const db = await openCaseResearchOfflineDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(CASE_RESEARCH_OFFLINE_STORE, 'readonly');
    const req = tx.objectStore(CASE_RESEARCH_OFFLINE_STORE).get(CASE_RESEARCH_OFFLINE_KEY);
    req.onsuccess = () => resolve(req.result || null);
    req.onerror = () => reject(req.error);
    tx.oncomplete = () => db.close();
  });
}

async function writeCaseResearchOfflineSnapshot(snapshot) {
  const db = await openCaseResearchOfflineDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(CASE_RESEARCH_OFFLINE_STORE, 'readwrite');
    tx.objectStore(CASE_RESEARCH_OFFLINE_STORE).put(snapshot, CASE_RESEARCH_OFFLINE_KEY);
    tx.oncomplete = () => { db.close(); resolve(); };
    tx.onerror = () => { db.close(); reject(tx.error); };
  });
}

async function initCaseResearchOfflineSupport() {
  if (document.documentElement.dataset.phoneSync === 'lan') return false;
  try {
    const snapshot = await readCaseResearchOfflineSnapshot();
    if (snapshot) {
      caseResearchOfflineSnapshot = snapshot;
      caseResearchOfflineReady = true;
    }
  } catch (e) {
    console.warn('读取案件研究离线缓存失败:', e);
  }
}

async function syncCaseResearchOfflineSnapshot(silent = true) {
  if (document.documentElement.dataset.phoneSync === 'lan') return false;
  try {
    const timeout = caseResearchOfflineReady ? 60000 : 120000;
    const res = await fetchWithTimeout('/api/case-research/offline-snapshot?limit=500', { cache: 'no-store' }, timeout);
    if (!res.ok) throw new Error('案件研究离线快照更新失败');
    const snapshot = await res.json();
    await writeCaseResearchOfflineSnapshot(snapshot);
    caseResearchOfflineSnapshot = snapshot;
    caseResearchOfflineReady = true;
    caseResearchOfflineMode = false;
    localStorage.setItem(CASE_RESEARCH_OFFLINE_SYNCED_AT_KEY, String(Date.now()));
    if (!silent && typeof showToast === 'function') showToast('案件研究已缓存到本机');
    return true;
  } catch (e) {
    if (!silent && caseResearchOfflineReady && typeof showToast === 'function') showToast('当前使用上次案件研究离线缓存');
    return false;
  }
}

function pendingResearchOps() {
  try {
    return JSON.parse(localStorage.getItem(CASE_RESEARCH_PENDING_KEY) || '[]');
  } catch (e) {
    return [];
  }
}

function savePendingResearchOps(ops) {
  localStorage.setItem(CASE_RESEARCH_PENDING_KEY, JSON.stringify(ops || []));
}

function makeTempId() {
  return -Math.floor(Date.now() + Math.random() * 1000000);
}

function timelineArrayByType(detail, type) {
  return type === 'ledger' ? (detail.ledgers || (detail.ledgers = [])) : (detail.memo_entries || (detail.memo_entries = []));
}

function applyCaseResearchTimelineLocal(op) {
  if (!caseResearchOfflineSnapshot || !researchState.activeCaseId) return;
  const detail = caseResearchOfflineSnapshot.details?.[String(researchState.activeCaseId)];
  if (!detail) return;
  const list = timelineArrayByType(detail, op.type);
  const now = new Date().toISOString();
  if (op.action === 'delete') {
    const idx = list.findIndex(item => Number(item.id) === Number(op.id));
    if (idx >= 0) list.splice(idx, 1);
  } else if (op.action === 'upsert') {
    const item = {
      id: op.id,
      project_id: op.project_id,
      title: op.payload.title || '',
      content: op.payload.content || '',
      happened_at: op.payload.happened_at || '',
      created_at: op.created_at || now,
      updated_at: now,
      offline_pending: true,
    };
    const idx = list.findIndex(x => Number(x.id) === Number(op.id));
    if (idx >= 0) list[idx] = { ...list[idx], ...item };
    else list.unshift(item);
  }
  if (op.type === 'ledger') researchState.ledgers = [...list];
  else researchState.memoEntries = [...list];
  writeCaseResearchOfflineSnapshot(caseResearchOfflineSnapshot).catch(() => {});
}

function enqueueCaseResearchTimelineOp(op) {
  const ops = pendingResearchOps();
  ops.push({ ...op, queued_at: new Date().toISOString() });
  savePendingResearchOps(ops);
  applyCaseResearchTimelineLocal(op);
}

async function syncPendingCaseResearchOps() {
  const ops = pendingResearchOps();
  if (!ops.length || !(await isServerReachable(3000))) return false;
  const remaining = [];
  const idMap = {};
  for (const op of ops) {
    try {
      const endpoint = op.type === 'ledger' ? 'ledgers' : 'memo-entries';
      let id = idMap[op.id] || op.id;
      if (op.action === 'delete') {
        if (Number(id) > 0) await apiFetch(`/api/case-research/${endpoint}/${id}`, { method: 'DELETE' });
      } else if (op.action === 'upsert') {
        if (Number(id) > 0) {
          await apiFetch(`/api/case-research/${endpoint}/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(op.payload)
          });
        } else {
          const data = await apiFetch(`/api/case-research/projects/${op.project_id}/${endpoint}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(op.payload)
          });
          if (data?.id) idMap[op.id] = data.id;
        }
      }
    } catch (e) {
      remaining.push(op);
    }
  }
  savePendingResearchOps(remaining);
  if (remaining.length !== ops.length) {
    scheduleOfflineSnapshotRefresh({ forceResearch: true, delay: 3000 });
    if (researchState.activeCaseId) await loadCaseResearchDetail(researchState.activeCaseId);
    renderResearchProjectsPage();
    if (!remaining.length && typeof showToast === 'function') showToast('案件研究离线修改已同步');
  }
  return remaining.length === 0;
}

function extractArticleImageUrls(snapshot) {
  const urls = new Set();
  const parser = new DOMParser();
  (snapshot?.articles || []).forEach(article => {
    const html = String(article.content || '');
    if (!html.includes('<img')) return;
    const doc = parser.parseFromString(html, 'text/html');
    doc.querySelectorAll('img[src]').forEach(img => {
      const raw = img.getAttribute('src') || '';
      if (!raw || raw.startsWith('data:') || raw.startsWith('blob:')) return;
      let url = getProxyImageUrl(raw);
      try {
        url = new URL(url, location.origin).toString();
        urls.add(url);
      } catch (e) {}
    });
  });
  return [...urls];
}

async function cacheArticleSnapshotImages(snapshot, expectedGeneration = articleOfflineCacheGeneration) {
  if (!('caches' in window)) return;
  if (expectedGeneration !== articleOfflineCacheGeneration) return false;
  const urls = extractArticleImageUrls(snapshot);
  if (!urls.length) return true;
  const cache = await caches.open(ARTICLE_IMAGE_CACHE_NAME);
  await Promise.allSettled(urls.map(async url => {
    if (expectedGeneration !== articleOfflineCacheGeneration) return;
    const req = new Request(url, { mode: 'same-origin', credentials: 'same-origin' });
    const cached = await cache.match(req);
    if (cached) return;
    const resp = await fetchWithTimeout(url, { cache: 'force-cache' }, 12000);
    if (expectedGeneration !== articleOfflineCacheGeneration) return;
    if (resp && resp.ok) await cache.put(req, resp.clone());
  }));
  return expectedGeneration === articleOfflineCacheGeneration;
}

function articlePlainText(value) {
  const tmp = document.createElement('div');
  tmp.innerHTML = String(value || '');
  return (tmp.textContent || tmp.innerText || '').replace(/\s+/g, ' ').trim();
}

function articleSearchText(article, scope = 'all') {
  const tags = (article.tags || []).join(' ');
  const domains = (article.domains || []).join(' ');
  const fields = {
    title: [article.title],
    summary: [article.summary],
    content: [articlePlainText(article.content)],
    tags: [tags, domains],
    author: [tags],
    all: [article.title, article.summary, articlePlainText(article.content), tags, domains],
  };
  return String((fields[scope] || fields.all).join(' ')).toLowerCase();
}

function articleMatchesOffline(article, params) {
  const lawBranch = params.get('law_branch');
  if (lawBranch && (!article.law_branch || (lawBranch !== 'all' && article.law_branch !== lawBranch))) return false;
  const q = String(params.get('q') || '').trim().toLowerCase();
  const scope = params.get('search_scope') || 'all';
  const lawTitleMatch = lawBranch && ['all', 'title'].includes(scope)
    && [article.source_filename, article.law_official_title].some(name => name?.toLowerCase().includes(q));
  if (q && !lawTitleMatch && !articleSearchText(article, scope).includes(q)) return false;
  const domain = params.get('domain');
  if (domain && !(article.domains || []).includes(domain)) return false;
  const child = params.get('subcategory_id');
  if (child && !(article.subcategory_ids || []).map(Number).includes(Number(child))) return false;
  const classification = params.get('classification_status');
  if (classification && article.classification_status !== classification) return false;
  const author = params.get('author');
  if (author && !(article.tags || []).includes(`作者:${author}`)) return false;
  const customTag = params.get('custom_tag');
  if (customTag && !(article.tags || []).includes(customTag)) return false;
  const customTags = String(params.get('custom_tags') || '').split(',').map(x => x.trim()).filter(Boolean);
  if (customTags.length && !customTags.some(tag => (article.tags || []).includes(tag))) return false;
  const sourceType = params.get('source_type');
  if (sourceType && article.source_type !== sourceType) return false;
  return true;
}

function offlineContentSnippets(article, keyword, scope) {
  if (!keyword || !['all', 'content'].includes(scope || 'all')) return [];
  const plain = articlePlainText(article.content);
  const lower = plain.toLowerCase();
  const q = keyword.toLowerCase();
  const snippets = [];
  let start = 0;
  while (snippets.length < 5) {
    const idx = lower.indexOf(q, start);
    if (idx < 0) break;
    const s = Math.max(0, idx - 60);
    const e = Math.min(plain.length, idx + keyword.length + 60);
    snippets.push({
      text: `${s > 0 ? '…' : ''}${plain.slice(s, e)}${e < plain.length ? '…' : ''}`,
      offset: idx,
    });
    start = idx + keyword.length;
  }
  return snippets;
}

function offlineArticleList(url) {
  if (!articleOfflineSnapshot) throw new Error('没有可用的文章离线缓存，请联网打开知识库完成缓存');
  const parsed = new URL(url, location.origin);
  const params = parsed.searchParams;
  const page = Math.max(1, Number(params.get('page') || 1));
  const pageSize = Math.max(1, Number(params.get('page_size') || 10));
  if (params.has('law_branch') && articleOfflineSnapshot.articles.some(article => article.law_branch === undefined))
    throw new Error('此缓存没有法规分类，请联网更新离线资料');
  const q = String(params.get('q') || '').trim();
  const scope = params.get('search_scope') || 'all';
  if ((params.has('subcategory_id') || params.has('classification_status')) && (Number(articleOfflineSnapshot.version || 0) < 3 || (articleOfflineSnapshot.articles || []).some(article => (params.has('subcategory_id') && !Array.isArray(article.subcategory_ids)) || (params.has('classification_status') && typeof article.classification_status !== 'string')))) throw new Error('此分类暂不可离线使用，请联网更新离线缓存');
  const matched = (articleOfflineSnapshot.articles || []).filter(article => articleMatchesOffline(article, params));
  const start = (page - 1) * pageSize;
  const articles = matched.slice(start, start + pageSize).map(article => {
    const item = { ...article };
    item.content_snippets = offlineContentSnippets(article, q, scope);
    delete item.content;
    return item;
  });
  return { total: matched.length, page, page_size: pageSize, articles, search_info: {method: 'keywords', notice: '离线缓存仅支持文字检索'} };
}

function offlineArticleDetail(url) {
  const match = String(url).match(/^\/api\/articles\/(\d+)(?:$|\?)/);
  const id = match ? Number(match[1]) : 0;
  const article = (articleOfflineSnapshot?.articles || []).find(item => Number(item.id) === id)
    || offlineCaseResearchArticle(id);
  if (!article) throw new Error('该文章不在最近100篇或案件研究离线缓存中');
  return { ...article };
}

function isArticleOfflineRead(url, method) {
  const text = String(url);
  return method === 'GET' && (
    /^\/api\/articles(?:\?|$)/.test(text) ||
    /^\/api\/articles\/\d+(?:$|\?)/.test(text)
  );
}

function articleOfflineApi(url) {
  if (/^\/api\/articles\/\d+(?:$|\?)/.test(String(url))) return offlineArticleDetail(url);
  return offlineArticleList(url);
}

function caseResearchText(value) {
  return String(value ?? '').toLowerCase();
}

function caseResearchCaseMatches(item, query) {
  const q = caseResearchText(query).trim();
  if (!q) return true;
  return caseResearchText([
    item.title,
    item.case_type,
    item.memo,
    item.client_names,
    item.court_contact,
    item.party_contact,
  ].join(' ')).includes(q);
}

function requireCaseResearchSnapshot() {
  if (!caseResearchOfflineSnapshot) throw new Error('没有可用的案件研究离线缓存，请联网打开案件研究完成缓存');
  return caseResearchOfflineSnapshot;
}

function offlineCaseResearchCases(url) {
  const snapshot = requireCaseResearchSnapshot();
  const parsed = new URL(url, location.origin);
  const q = parsed.searchParams.get('q') || '';
  const limit = Number(parsed.searchParams.get('limit') || 500);
  const cases = (snapshot.cases || []).filter(item => caseResearchCaseMatches(item, q)).slice(0, limit);
  return { cases };
}

function offlineCaseResearchDetailByCaseId(caseId) {
  const snapshot = requireCaseResearchSnapshot();
  const detail = snapshot.details?.[String(caseId)];
  if (!detail) throw new Error('案件研究离线缓存中未找到该案件');
  return {
    ...detail,
    questions: detail.questions || [],
  };
}

function offlineCaseResearchDetailByProjectId(projectId) {
  const snapshot = requireCaseResearchSnapshot();
  const caseId = snapshot.project_to_case?.[String(projectId)];
  if (!caseId) throw new Error('案件研究离线缓存中未找到该项目');
  return offlineCaseResearchDetailByCaseId(caseId);
}

function offlineResearchQuestions(projectId) {
  const detail = offlineCaseResearchDetailByProjectId(projectId);
  return { questions: detail.questions || [] };
}

function offlineResearchMemo(memoId) {
  const snapshot = requireCaseResearchSnapshot();
  const caseId = snapshot.memo_to_case?.[String(memoId)];
  if (!caseId) throw new Error('案件研究离线缓存中未找到该备忘录');
  const detail = offlineCaseResearchDetailByCaseId(caseId);
  const memo = (detail.memos || []).find(item => Number(item.id) === Number(memoId));
  if (!memo) throw new Error('案件研究离线缓存中未找到该备忘录');
  return { ...memo };
}

function offlineCaseResearchArticle(articleId) {
  const snapshot = caseResearchOfflineSnapshot;
  const article = snapshot?.linked_articles?.[String(articleId)];
  return article ? { ...article } : null;
}

function isCaseResearchOfflineRead(url, method) {
  const text = String(url);
  return method === 'GET' && (
    /^\/api\/case-research\/cases(?:\?|$)/.test(text) ||
    /^\/api\/case-research\/cases\/\d+(?:$|\?)/.test(text) ||
    /^\/api\/research-projects\/\d+(?:$|\?)/.test(text) ||
    /^\/api\/research-projects\/\d+\/questions(?:$|\?)/.test(text) ||
    /^\/api\/research-memos\/\d+(?:$|\?)/.test(text)
  );
}

function caseResearchOfflineApi(url) {
  const text = String(url);
  let match = text.match(/^\/api\/case-research\/cases\/(\d+)(?:$|\?)/);
  if (match) return offlineCaseResearchDetailByCaseId(Number(match[1]));
  match = text.match(/^\/api\/research-projects\/(\d+)\/questions(?:$|\?)/);
  if (match) return offlineResearchQuestions(Number(match[1]));
  match = text.match(/^\/api\/research-projects\/(\d+)(?:$|\?)/);
  if (match) return offlineCaseResearchDetailByProjectId(Number(match[1]));
  match = text.match(/^\/api\/research-memos\/(\d+)(?:$|\?)/);
  if (match) return offlineResearchMemo(Number(match[1]));
  return offlineCaseResearchCases(url);
}
