
/* ─────────────────────────────────────────────
   储存管理
───────────────────────────────────────────── */
let storageDataCache = null;
let storageRequestGeneration = 0;
let storageListFilter = 'all';
let storageListSearch = '';
let storageSortBySize = true;
let articleOfflineBrowserCacheBytes = null;

async function fetchStorageJson(url, options = {}) {
  const response = await fetch(url, {cache: 'no-store', ...options});
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || payload.message || '储存管理请求失败');
  }
  return payload;
}

async function measureArticleOfflineBrowserCacheBytes(generation) {
  if (!('caches' in window)) return 0;
  try {
    if (!(await caches.has(ARTICLE_IMAGE_CACHE_NAME))) return 0;
    const cache = await caches.open(ARTICLE_IMAGE_CACHE_NAME);
    let size = 0;
    for (const request of await cache.keys()) {
      if (storageRequestGeneration !== generation) return null;
      const response = await cache.match(request);
      if (!response || response.type === 'opaque') continue;
      const length = Number(response.headers.get('Content-Length'));
      size += length > 0 && !response.headers.has('Content-Encoding') ? length : (await response.blob()).size;
    }
    return size;
  } catch (e) {
    return null;
  }
}

function storageIsInline() {
  return Boolean(document.getElementById('storage-settings-host')?.contains(document.getElementById('storage-modal-body')) && document.getElementById('settings-modal-overlay')?.classList.contains('open'));
}

function openStorageModal(inSettings = false) {
  const body = document.getElementById('storage-modal-body');
  const inline = inSettings === true || (storageIsInline() && document.getElementById('settings-section-storage')?.classList.contains('settings-accordion-open'));
  const host = inline ? document.getElementById('storage-settings-host') : document.querySelector('#storage-modal-overlay .storage-modal');
  if (host && body && body.parentElement !== host) host.appendChild(body);
  const overlay = document.getElementById('storage-modal-overlay');
  if (overlay) overlay.style.display = inline ? 'none' : 'flex';
  if (body) body.innerHTML = '<div class="storage-loading"><span class="storage-spinner"></span><p>正在加载储存空间信息…</p></div>';
  const requestGeneration = ++storageRequestGeneration;
  storageDataCache = null;
  articleOfflineBrowserCacheBytes = null;
  const measurement = measureArticleOfflineBrowserCacheBytes(requestGeneration);
  return fetchStorageJson('/api/storage-info?compact=true')
    .then(data => {
      if (requestGeneration !== storageRequestGeneration || (!storageIsInline() && overlay?.style.display === 'none')) return;
      storageDataCache = data;
      renderStorageInfo(data);
      return measurement.then(bytes => {
        if (requestGeneration !== storageRequestGeneration || (!storageIsInline() && overlay?.style.display === 'none')) return;
        articleOfflineBrowserCacheBytes = bytes;
        if (body?.querySelector('.storage-offline-item')) renderStorageOffline();
      });
    })
    .catch(error => {
      if (requestGeneration !== storageRequestGeneration) return;
      if (body) body.innerHTML = `<div class="storage-error">加载失败：${escapeHtml(error.message || '请稍后重试')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">重新加载</button></div>`;
    });
}

function closeStorageModal() {
  storageRequestGeneration += 1;
  const overlay = document.getElementById('storage-modal-overlay');
  if (overlay) overlay.style.display = 'none';
  if (settingsStorageReturnPending) {
    settingsStorageReturnPending = false;
    openSettingsModal('storage');
  }
}

function setStorageListFilter(filter) {
  storageListFilter = ['all', ...Object.keys(STORAGE_GROUPS), 'tasks'].includes(filter) ? filter : 'all';
  renderStorageList();
}

function filterStorageItems(value) {
  storageListSearch = String(value || '');
  renderStorageList();
}

function refreshStorageAfterCleanup(message = '') {
  const overlay = document.getElementById('storage-modal-overlay');
  const inline = storageIsInline() && document.getElementById('settings-section-storage')?.classList.contains('settings-accordion-open');
  if (inline || overlay?.style.display === 'flex') {
    openStorageModal(inline);
  } else if (message && typeof showToast === 'function') {
    showToast(message, 'success');
  }
}

function openOfflineCacheManager(inSettings = false) {
  if (window.StellaOfflineView) {
    const target = document.getElementById('offline-cache-settings-host');
    if (!inSettings || !target) return window.StellaOfflineView.open('cases');
    target.innerHTML = '<button type="button" class="btn-secondary">打开离线工作台</button>';
    target.firstElementChild.onclick = () => window.StellaOfflineView.open('cases');
    return;
  }
  const body = document.getElementById('offline-cache-modal-body');
  const host = inSettings === true ? document.getElementById('offline-cache-settings-host') : document.querySelector('#offline-cache-modal-overlay .offline-cache-modal');
  if (host && body && body.parentElement !== host) host.appendChild(body);
  const overlay = document.getElementById('offline-cache-modal-overlay');
  if (!overlay) return;
  renderOfflineCacheManager();
  if (inSettings !== true) overlay.style.display = 'flex';
}

function closeOfflineCacheManager() {
  const overlay = document.getElementById('offline-cache-modal-overlay');
  if (overlay) overlay.style.display = 'none';
  if (settingsOfflineCacheReturnPending) {
    settingsOfflineCacheReturnPending = false;
    openSettingsModal('offline-cache');
  }
}

function formatOfflineCacheTime(timestamp) {
  if (!timestamp) return '尚未完成缓存';
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return '时间未知';
  return date.toLocaleString('zh-CN', {
    month: 'long', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false,
  });
}

function renderOfflineCacheManager(searchText = '') {
  const body = document.getElementById('offline-cache-modal-body');
  if (!body) return;
  const snapshot = articleOfflineSnapshot;
  const articles = Array.isArray(snapshot?.articles) ? snapshot.articles : [];
  const normalizedSearch = String(searchText || '').trim().toLowerCase();
  const visibleArticles = normalizedSearch
    ? articles.filter(article => `${article.title || ''} ${(article.tags || []).join(' ')} ${(article.domains || []).join(' ')}`.toLowerCase().includes(normalizedSearch))
    : articles;
  const contentBytes = articles.reduce((total, article) => total + articleOfflineContentByteLength(article?.content), 0);
  const syncedAt = offlineSnapshotSyncedAt(ARTICLE_OFFLINE_SYNCED_AT_KEY, snapshot);
  const excluded = Number(snapshot?.excluded_oversized || 0) + Number(snapshot?.client_excluded_oversized || 0);
  const online = serverConnectionOnline === true;
  const availability = articles.length
    ? '断开 Tailscale 后可继续阅读下列文章'
    : '尚未保存可离线阅读的文章；请先连接 Tailscale 并点击“立即更新”。';
  const articleRows = visibleArticles.length
    ? visibleArticles.map(article => {
      const labels = [...(Array.isArray(article.domains) ? article.domains : []), ...(Array.isArray(article.tags) ? article.tags : [])].slice(0, 3);
      return `<article class="offline-cache-article">
        <div class="offline-cache-article-copy">
          <strong>${escapeHtml(article.title || '未命名文章')}</strong>
          <span>${escapeHtml(article.summary || '已保存正文，可在离线状态阅读')}</span>
          ${labels.length ? `<div class="offline-cache-labels">${labels.map(label => `<em>${escapeHtml(label)}</em>`).join('')}</div>` : ''}
        </div>
        <time>${escapeHtml(formatOfflineCacheTime(article.created_at))}</time>
      </article>`;
    }).join('')
    : `<div class="offline-cache-empty">${articles.length ? '没有匹配的离线文章' : '当前没有可用的离线文章副本'}</div>`;
  body.innerHTML = `
    <section class="offline-cache-hero ${articles.length ? 'ready' : 'empty'}">
      <div class="offline-cache-status"><i></i>${online ? '已连接 Tailscale / Mac' : '当前未连接 Mac'}</div>
      <h3>${articles.length ? `已保存 ${articles.length} 篇离线文章` : '尚未建立文章离线缓存'}</h3>
      <p>${availability}</p>
      <div class="offline-cache-metrics">
        <span><b>${formatStorageBytes(contentBytes)}</b> 正文副本</span>
        <span><b>${formatOfflineCacheTime(syncedAt)}</b> 最近更新</span>
      </div>
      <div class="offline-cache-actions">
        <button class="btn-primary" type="button" id="offline-cache-refresh-btn" onclick="refreshOfflineCacheNow()" ${online ? '' : 'disabled'}>${online ? '立即更新缓存' : '连接 Tailscale 后可更新'}</button>
        ${articles.length ? '<button class="btn" type="button" onclick="showArticleOfflineCacheCleanConfirm(this)">清理离线副本</button>' : ''}
      </div>
    </section>
    <section class="offline-cache-guide">
      <strong>离线可用范围</strong>
      <span>文章正文、标题、摘要、标签和已缓存图片；不包含搜索新文章、上传、编辑及需要连接 Mac 的功能。</span>
      ${excluded ? `<span>另有 ${excluded} 篇正文超过 800 KB，未写入手机离线缓存。</span>` : ''}
    </section>
    <section class="offline-cache-list-section">
      <div class="offline-cache-list-head">
        <div><h3>可离线阅读的文章</h3><span>${visibleArticles.length}${normalizedSearch ? ` / ${articles.length}` : ''} 篇</span></div>
        <label class="offline-cache-search"><span>⌕</span><input type="search" value="${escapeHtml(searchText)}" placeholder="筛选文章" oninput="filterOfflineCacheArticles(this.value)"></label>
      </div>
      <div class="offline-cache-list">${articleRows}</div>
    </section>`;
}

function filterOfflineCacheArticles(value) {
  renderOfflineCacheManager(value);
  document.querySelector('#offline-cache-modal-body .offline-cache-search input')?.focus();
}

async function refreshOfflineCacheNow() {
  const button = document.getElementById('offline-cache-refresh-btn');
  if (button) { button.disabled = true; button.textContent = '正在更新…'; }
  try {
    if (!(await isServerReachable(5000))) throw new Error('暂时无法连接 Mac，请确认 Tailscale 已连接');
    const updated = await syncArticleOfflineSnapshot(false);
    if (!updated) throw new Error('更新未完成，请稍后重试');
    renderOfflineCacheManager();
  } catch (error) {
    if (typeof showToast === 'function') showToast(error.message || '离线缓存更新失败', 'warning');
    renderOfflineCacheManager();
  }
}

const STORAGE_CACHE_TYPES = new Set(['browser_runtime_cache', 'safe_cache', 'swift_cache']);
const STORAGE_GROUPS = {cleanable: '可清理', rebuildable: '可重建', optional: '手动管理', system: '系统保护'};

function storageKind(item) {
  if (['system', 'optional', 'rebuildable'].includes(item.kind)) return item.kind;
  if (STORAGE_CACHE_TYPES.has(item.raw) && (!item.kind || item.kind === 'cleanable')) return 'cleanable';
  // Older services included build products in the cache subtotal.
  return ['dist', 'outputs', 'temp_files', 'node_aux', 'project_archives', 'runtime_logs',
    'history_backups', 'scheduled_backups', 'uploads', 'review_artifacts'].includes(item.raw) ? 'optional' : 'system';
}

function storageOfflineItem() {
  const snapshot = articleOfflineSnapshot;
  const count = snapshot?.articles?.length || 0;
  const content = snapshot ? articleOfflineContentByteLength(JSON.stringify(snapshot)) : 0;
  const images = articleOfflineBrowserCacheBytes;
  const size = content + (images || 0);
  return {
    raw: 'offline', name: '离线文章与网页图片', size,
    desc: `${count} 篇文章 · 快照 ${formatStorageBytes(content)} · 图片 ${images == null ? '暂未取得' : formatStorageBytes(images)}`,
    size_fmt: images == null && !content ? '容量未知' : `${images == null ? '至少' : '约'} ${formatStorageBytes(size)}`,
  };
}

function renderStorageOffline() {
  const host = document.querySelector('#storage-modal-body .storage-offline-item');
  if (!host) return;
  const offline = storageDataCache.offline = storageOfflineItem();
  host.innerHTML = `<div><strong>${offline.name}</strong><span>浏览器另计</span>
    <small>${offline.desc}</small></div><b>${offline.size_fmt}</b>
    <button type="button" class="storage-action-btn" ${offline.size ? '' : 'disabled'} onclick="showArticleOfflineCacheCleanConfirm(this)">单独清理</button>`;
}

function renderStorageInfo(data) {
  const body = document.getElementById('storage-modal-body');
  if (!body) return;
  const items = data.items || [];
  const groups = Object.entries(STORAGE_GROUPS).map(([key, label]) => {
    const entries = items.filter(item => storageKind(item) === key);
    return {key, label, count: entries.length, size: entries.reduce((sum, item) => sum + item.size, 0)};
  });
  const total = data.total || 0;
  const accounted = groups.reduce((sum, group) => sum + group.size, 0);
  const batchSize = groups[0].size;
  const fileCount = items.reduce((sum, item) => sum + (item.count || 0), 0);
  const canShowTasks = storageIsInline() && document.getElementById('task-result-storage');
  if (!canShowTasks && storageListFilter === 'tasks') storageListFilter = 'all';
  const tabs = [{key: 'all', label: '全部', count: items.length}, ...groups];
  body.innerHTML = `
    <section class="storage-hero" aria-label="本地空间概览">
      <div class="storage-overview-line">
        <div class="storage-hero-main">
          <div class="storage-total-label">本地文件占用
            <button type="button" class="storage-rescan" aria-label="刷新储存统计" title="刷新储存统计" onclick="openStorageModal()">
              <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 10a8 8 0 1 0-.9 6M20 4v6h-6"/></svg>
            </button>
          </div>
          <strong class="storage-hero-value">${formatStorageBytes(total)}</strong>
          <small>${fileCount.toLocaleString('zh-CN')} 个文件 · ${escapeHtml(data.generated_at)}</small>
        </div>
        <div class="storage-batch-entry">
          <button type="button" class="btn-primary" id="storage-clean-batch" onclick="showStorageCleanup('', this)" ${batchSize ? '' : 'disabled'}>
            <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m14 10 7-7M4 14l6-6 7 7-6 6H4l-2-2 2-5ZM8 10l7 7M8 17l-4 4M16 21h5"/></svg>一键清理缓存
          </button>
          <small>${batchSize ? '预计可清理 ' + formatStorageBytes(batchSize) : '暂无可清理的本地缓存'}</small>
        </div>
      </div>
      <div class="storage-meter" aria-hidden="true">${groups.map(group =>
        `<i class="st-${group.key}" style="width:${total ? 100 * group.size / total : 0}%"></i>`).join('')}</div>
      <div class="storage-legend">${groups.map(group =>
        `<span class="st-${group.key}"><i></i>${group.label} <b>${formatStorageBytes(group.size)}</b></span>`).join('')}</div>
      ${accounted === total ? '' : '<p role="alert">分类合计与总量不一致，请刷新统计。</p>'}
    </section>
    <div class="storage-offline-item"><small>正在统计浏览器离线副本…</small></div>
    <div class="storage-toolbar">
      <div class="storage-tabs" role="group" aria-label="储存项目筛选">
        ${tabs.map(tab => `<button class="storage-tab" type="button" data-filter="${tab.key}">${tab.label} <b>${tab.count}</b></button>`).join('')}
      </div>
      ${canShowTasks ? '<button class="storage-tasks" type="button" data-filter="tasks" aria-controls="task-result-storage">AI 会话记录</button>' : ''}
      <label class="storage-search"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></svg>
        <input type="search" value="${escapeHtml(storageListSearch)}" placeholder="搜索项目或来源" aria-label="搜索储存项目"></label>
    </div>
    <div class="storage-local">
      <div class="storage-section-head">
        <div><strong>空间明细</strong><span class="storage-section-count" role="status"></span></div>
        <button type="button" class="storage-sort"></button>
      </div>
      <div class="storage-list"></div>
      <p class="storage-footnote">按文件内容大小统计运行目录、已配置的数据目录、备份及本地检索资源。链接、独立源码副本和外部案件文件夹不计入。实际腾出的磁盘空间可能不同。</p>
    </div>`;
  const search = body.querySelector('.storage-search input');
  search.oninput = () => filterStorageItems(search.value);
  for (const tab of body.querySelectorAll('[data-filter]')) {
    tab.onclick = () => setStorageListFilter(tab.dataset.filter === 'tasks' && storageListFilter === 'tasks' ? 'all' : tab.dataset.filter);
  }
  body.querySelector('.storage-sort').onclick = () => {
    storageSortBySize = !storageSortBySize;
    renderStorageList();
  };
  renderStorageList();
}

function renderStorageList() {
  const body = document.getElementById('storage-modal-body');
  const list = body?.querySelector('.storage-list');
  if (!list || !storageDataCache) return;
  const tasks = storageListFilter === 'tasks';
  const taskHost = document.getElementById('task-result-storage');
  if (taskHost && storageIsInline()) taskHost.hidden = !tasks;
  body.querySelector('.storage-local').hidden = tasks;
  body.querySelector('.storage-search').hidden = tasks;
  for (const tab of body.querySelectorAll('[data-filter]')) {
    tab.setAttribute('aria-pressed', String(tab.dataset.filter === storageListFilter));
  }
  if (tasks) return;
  const query = storageListSearch.trim().toLowerCase();
  const items = (storageDataCache.items || []).filter(item => {
    if (storageListFilter !== 'all' && storageListFilter !== storageKind(item)) return false;
    return !query || [item.name, item.desc, item.raw, ...(item.breakdown || []).map(row => row.name)]
      .some(value => String(value || '').toLowerCase().includes(query));
  });
  items.sort((a, b) => storageSortBySize ? b.size - a.size : a.name.localeCompare(b.name, 'zh-CN'));
  const subtotal = items.reduce((sum, item) => sum + item.size, 0);
  body.querySelector('.storage-section-count').textContent = `${items.length} 项 · ${formatStorageBytes(subtotal)}`;
  body.querySelector('.storage-sort').textContent = storageSortBySize ? '按占用从大到小 ↓' : '按名称排序 ↑';
  const total = Math.max(1, storageDataCache.total || 0);
  list.innerHTML = items.map((item, index) => {
    const kind = storageKind(item);
    const percent = item.size * 100 / total;
    const ratio = percent && percent < .1 ? '&lt;0.1%' : `${percent.toFixed(1)}%`;
    const review = item.manual_files || kind === 'optional' && ['uploads', 'runtime_logs', 'history_backups', 'temp_files',
      'node_aux', 'project_archives', 'dist', 'review_artifacts', 'outputs'].includes(item.raw);
    const label = kind === 'cleanable' ? '清理' : kind === 'rebuildable' ? '查看清理' : review ? '选择清理' :
      item.raw === 'scheduled_backups' ? '管理备份' : '查看明细';
    return `<article class="storage-item st-${kind}" data-item="${index}">
      <div class="storage-item-main">
        <div class="storage-item-line"><strong>${escapeHtml(item.name)}</strong>
          <span class="storage-tag">${STORAGE_GROUPS[kind]}</span>
          <span>${(item.count || 0).toLocaleString('zh-CN')} 个文件</span></div>
        <div class="storage-item-desc">${escapeHtml(item.desc)}</div>
      </div>
      <div class="storage-item-size"><b>${formatStorageBytes(item.size)}</b><small>${ratio}</small></div>
      <button type="button" class="storage-action-btn" aria-label="${label} · ${escapeHtml(item.name)}">${label}</button>
    </article>`;
  }).join('') || '<div class="storage-empty-state">没有匹配的储存项目</div>';
  list.onclick = event => {
    const row = event.target.closest('button')?.closest('[data-item]');
    if (!row) return;
    const item = items[Number(row.dataset.item)];
    if (storageKind(item) === 'cleanable') return showStorageCleanup(item.raw, row.querySelector('button'));
    if (item.raw === 'legal_kb.db') return showMainDatabaseDetailsModal();
    if (storageKind(item) === 'optional') {
      if (item.raw === 'outputs') return showExportFilesModal();
      if (item.raw === 'temp_files') return showTemporaryFilesModal();
      if (item.raw === 'scheduled_backups') return openBackupFilesFromStorage();
      if (['uploads', 'history_backups', 'runtime_logs', 'node_aux', 'project_archives', 'dist'].includes(item.raw)) {
        return showCleanConfirm(item.raw);
      }
    }
    showStorageFileDetails(item.raw, row.querySelector('button'));
  };
}

function formatStorageBytes(b) {
  b = Number(b) || 0;
  if (b < 1024) return `${b} B`;
  if (b < 1024 ** 2) return `${(b / 1024).toFixed(1)} KiB`;
  if (b < 1024 ** 3) return `${(b / 1024 ** 2).toFixed(1)} MiB`;
  return `${(b / 1024 ** 3).toFixed(2)} GiB`;
}

function showArticleOfflineCacheCleanConfirm(opener) {
  showStorageCleanup('offline', opener);
}

function showStorageCleanup(only = '', opener = document.activeElement) {
  if (document.getElementById('storage-cleanup-dialog')) return;
  const offline = only === 'offline' ? storageOfflineItem() : storageDataCache?.offline;
  const choices = (storageDataCache?.items || []).filter(item => item.size > 0 && storageKind(item) === 'cleanable');
  if (offline?.size || (only === 'offline' && offline)) choices.push(offline);
  const rows = choices.filter(item => !only || item.raw === only);
  if (!rows.length) return;
  const descriptions = {
    browser_runtime_cache: '会先关闭空闲的法院浏览器。正在使用时跳过，保留登录信息和已下载文书。',
    safe_cache: '只移除可重新生成的程序缓存，首次运行可能稍慢。',
    swift_cache: '日历和通讯录桥接程序会在需要时重新编译。',
    offline: '清除当前浏览器的文章快照和共享图片。重新联网更新前，离线阅读和部分图片会暂时不可用。'
  };
  const overlay = document.createElement('div');
  overlay.className = 'storage-export-overlay';
  overlay.id = 'storage-cleanup-dialog';
  overlay.innerHTML = `<section class="storage-export-dialog storage-cleanup" role="alertdialog" aria-modal="true" aria-labelledby="storage-clean-title" aria-describedby="storage-clean-info">
    <h3 id="storage-clean-title">${only ? '清理' + escapeHtml(rows[0].name) : '选择要清理的缓存'}</h3>
    <p id="storage-clean-info">保留案件资料、文章原件、备份、AI 会话和待同步记录。缓存会在后续使用时重建。${!only && !offline ? '浏览器副本正在统计，本次仅清理本地缓存。' : ''}</p>
    <div class="storage-cleanup-choices">${rows.map((item, index) => `
      <label><input type="checkbox" data-index="${index}" ${item.raw !== 'offline' || only ? 'checked' : ''}>
        <span><strong>${escapeHtml(item.name)}</strong><small>${descriptions[item.raw]}</small></span>
        <b>${item.raw === 'offline' ? item.size_fmt : formatStorageBytes(item.size)}</b></label>`).join('')}</div>
    <div class="storage-cleanup-status" role="status" tabindex="-1"></div>
    <div class="storage-cleanup-actions"><button type="button" class="btn-secondary">取消</button>
      <button type="button" class="btn-primary">确认清理</button></div>
  </section>`;
  const inputs = [...overlay.querySelectorAll('input')];
  const status = overlay.querySelector('[role="status"]');
  const cancel = overlay.querySelector('.btn-secondary');
  const confirmButton = overlay.querySelector('.btn-primary');
  let busy = false;
  const selected = () => inputs.filter(input => input.checked).map(input => rows[Number(input.dataset.index)]);
  function update() {
    const chosen = selected();
    const localSize = chosen.reduce((n, item) => n + (item.raw === 'offline' ? 0 : item.size), 0);
    const sizes = [];
    if (localSize) sizes.push('本地缓存 ' + formatStorageBytes(localSize));
    if (chosen.includes(offline)) sizes.push('浏览器副本' + offline.size_fmt);
    confirmButton.disabled = !chosen.length;
    status.textContent = chosen.length ? `预计清理${sizes.join('，')}` : '请至少选择一项';
  }
  function close() {
    if (busy) return;
    overlay.remove();
    const target = opener?.isConnected && !opener.disabled ? opener : document.querySelector('#storage-modal-body .storage-rescan');
    target?.focus({preventScroll: true});
  }
  overlay.onchange = update;
  overlay.onclick = event => { if (event.target === overlay) close(); };
  overlay.onkeydown = event => {
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); }
    if (event.key === 'Tab') {
      const controls = [...overlay.querySelectorAll('input:enabled,button:enabled:not([hidden])')];
      if (!controls.length) { event.preventDefault(); return; }
      const first = controls[0], last = controls[controls.length - 1];
      if (document.activeElement === (event.shiftKey ? first : last)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      }
    }
  };
  cancel.onclick = close;
  confirmButton.onclick = async () => {
    const chosen = selected();
    if (!chosen.length || busy) return;
    busy = true;
    for (const input of inputs) input.disabled = true;
    cancel.disabled = confirmButton.disabled = true;
    confirmButton.textContent = '正在清理…';
    status.textContent = '正在核对并清理所选缓存…';
    status.focus();
    const local = chosen.filter(item => item.raw !== 'offline');
    const results = [];
    if (local.length) {
      try {
        const report = await fetchStorageJson('/api/storage/cleanup', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({type: 'cache_batch', categories: local.map(item => item.raw)}),
        });
        for (const item of local) {
          const row = report.results?.find(result => result.type === item.raw);
          results.push({name: item.name, ok: Boolean(row?.ok), bytes: Number(row?.bytes) || 0,
            message: row?.message || report.message || '未收到清理结果，请刷新核对。'});
        }
      } catch (error) {
        results.push({name: '本地缓存', ok: false, message: error.message || '请求中断，请刷新核对。'});
      }
    }
    if (chosen.includes(offline)) {
      status.textContent = '正在清理浏览器离线副本…';
      try {
        await clearArticleOfflineBrowserCache();
        results.push({name: offline.name, ok: true, message: '已清理浏览器副本，清理前' + offline.size_fmt});
      } catch (error) {
        results.push({name: offline.name, ok: false, message: '未完全清理，请刷新核对。' + error.message});
      }
    }
    const failed = results.filter(row => !row.ok).length;
    const bytes = results.reduce((sum, row) => sum + (row.bytes || 0), 0);
    overlay.querySelector('h3').textContent = !failed ? '清理完成' : failed === results.length && !bytes ? '清理未完成' : '部分清理完成';
    overlay.querySelector('#storage-clean-info').textContent = '已按项目列出处理结果，实际磁盘变化取决于系统分配和缓存重建。';
    overlay.querySelector('.storage-cleanup-choices').innerHTML = results.map(row =>
      `<div class="storage-cleanup-result"><strong>${escapeHtml(row.name)}</strong>
        <small>${escapeHtml(row.message)}</small><b>${row.ok ? '已完成' : '未完成'}</b></div>`).join('');
    status.textContent = bytes ? '已清理本地文件 ' + formatStorageBytes(bytes) : '';
    confirmButton.hidden = true;
    cancel.textContent = '完成';
    cancel.disabled = busy = false;
    cancel.focus();
    refreshStorageAfterCleanup();
    if (document.getElementById('offline-cache-modal-overlay')?.style.display === 'flex'
        || document.getElementById('settings-section-offline-cache')?.classList.contains('settings-accordion-open')) {
      renderOfflineCacheManager();
    }
  };
  document.body.appendChild(overlay);
  update();
  cancel.focus();
}

async function clearArticleOfflineBrowserCache() {
  if (articleOfflineClearing) throw new Error('离线副本正在清理');
  articleOfflineClearing = true;
  articleOfflineCacheGeneration += 1;
  try {
    await removeArticleOfflineCopies();
  } finally {
    articleOfflineCacheGeneration += 1;
    articleOfflineClearing = false;
  }
}

async function removeArticleOfflineCopies() {
  forceArticleSnapshotRefresh = false;
  const pendingImageCache = articleOfflineImageCachePromise;
  if (pendingImageCache) {
    await pendingImageCache.catch(() => {});
  }
  if ('indexedDB' in window) {
    const db = await openArticleOfflineDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(ARTICLE_OFFLINE_STORE, 'readwrite');
      const snapshots = tx.objectStore(ARTICLE_OFFLINE_STORE);
      for (const key of [ARTICLE_OFFLINE_KEY, ...ARTICLE_OFFLINE_LEGACY_KEYS]) snapshots.delete(key);
      tx.oncomplete = () => { db.close(); resolve(); };
      tx.onerror = () => { db.close(); reject(tx.error); };
      tx.onabort = () => { db.close(); reject(tx.error || new Error('离线缓存事务已取消')); };
    });
  }
  articleOfflineSnapshot = null;
  articleOfflineReady = false;
  articleOfflineMode = false;
  ARTICLE_OFFLINE_LEGACY_SYNCED_AT_KEYS.forEach(key => localStorage.removeItem(key));
  localStorage.setItem(ARTICLE_OFFLINE_SYNCED_AT_KEY, String(Date.now()));
  if ('caches' in window) await caches.delete(ARTICLE_IMAGE_CACHE_NAME);
  articleOfflineBrowserCacheBytes = 0;
}

async function showDistCleanConfirm(type) {
  const item = storageDataCache?.items?.find(row => row.raw === type);
  if (item?.kind === 'system' || !['dist', 'node_aux', 'project_archives'].includes(type)) return;
  const messages = {
    dist: '将删除整个 dist 目录。如仍需保留打包文件，请先另存。',
    node_aux: '将删除 Node 依赖包中的示例、测试和文档目录。',
    project_archives: '将删除部署或迁移时生成的 scripts.zip 文件。'
  };
  if (item && await confirmArticleTrashAction('清理' + item.name + '？', messages[type], '确认清理', true)) {
    doClean(type);
  }
}

async function doClean(type, selection = {}) {
  const body = document.getElementById('storage-modal-body');
  if (body) body.innerHTML = `
    <div class="storage-loading">
      <span class="storage-spinner"></span>
      <p>正在清理…</p>
    </div>`;

  try {
    const result = await fetchStorageJson('/api/storage/cleanup', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({...selection, type})
    });
    if (result.ok) {
      if (typeof showToast === 'function') showToast(result.message || '清理完成', 'success');
      refreshStorageAfterCleanup(result.message || '清理完成');
    } else {
      if (body) body.innerHTML = `<div class="storage-error">${escapeHtml(result.message || '清理失败')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">刷新状态</button></div>`;
    }
  } catch (e) {
    if (body) body.innerHTML = `<div class="storage-error">清理失败：${escapeHtml(e.message || '请稍后重试')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">刷新状态</button></div>`;
  }
}

// 主数据库只读明细弹窗
function showMainDatabaseDetailsModal() {
  renderMainDatabaseDetailsLoading();
  fetch('/api/storage/db-main')
    .then(async r => {
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.detail || data.message || '主数据库明细加载失败');
      return data;
    })
    .then(data => renderMainDatabaseDetailsModal(data))
    .catch(err => renderMainDatabaseDetailsError(err.message));
}

function renderMainDatabaseDetailsLoading() {
  closeMainDatabaseDetailsModal();
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'main-db-details-overlay';
  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:560px;width:92%;box-shadow:0 20px 60px rgba(0,0,0,.35);padding:30px 28px;text-align:center">
      <div style="width:48px;height:48px;margin:0 auto 18px;border-radius:50%;border:3px solid var(--border);border-top-color:var(--kb-theme-ink);animation:spin .8s linear infinite"></div>
      <div style="font-size:17px;font-weight:800;color:var(--text);margin-bottom:8px">正在分析主数据库…</div>
      <div style="font-size:13px;color:var(--text-muted);line-height:1.7">读取 SQLite 表、索引和空闲页占用，只做只读统计。</div>
      <style>@keyframes spin{to{transform:rotate(360deg)}}</style>
    </div>`;
  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.74);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);
}

function renderMainDatabaseDetailsError(message) {
  closeMainDatabaseDetailsModal();
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'main-db-details-overlay';
  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:620px;width:92%;box-shadow:0 20px 60px rgba(0,0,0,.35)">
      <div style="padding:20px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px">
        <div style="font-size:16px;font-weight:800;color:var(--text)">主数据库明细</div>
        <button onclick="closeMainDatabaseDetailsModal()" class="btn-icon" type="button" aria-label="关闭数据库详情"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div style="padding:28px;color:#dc2626;font-size:14px;line-height:1.7">加载失败：${escapeHtml(message || '未知错误')}</div>
    </div>`;
  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.74);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);
}

function renderMainDatabaseDetailsModal(data = {}) {
  closeMainDatabaseDetailsModal();
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'main-db-details-overlay';

  const groups = data.groups || [];
  const tables = data.tables || [];
  const tableSize = value => data.dbstat_available === false ? '—' : escapeHtml(value || '0 B');
  const groupRows = groups.map(g => `
    <div style="display:grid;grid-template-columns:minmax(0,1fr) auto;gap:14px;padding:14px 16px;border-radius:10px;border:1px solid var(--border);margin-bottom:10px;background:var(--bg-secondary)">
      <div style="min-width:0">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:5px">
          <span style="font-size:14px;font-weight:800;color:var(--text)">${escapeHtml(g.title || '')}</span>
          ${g.table_count ? `<span style="font-size:12px;color:var(--text-muted)">${g.table_count} 张表</span>` : ''}
          ${Number.isFinite(g.row_count) ? `<span style="font-size:12px;color:var(--text-muted)">${g.row_count} 行记录</span>` : ''}
        </div>
        <div style="font-size:13px;line-height:1.55;color:var(--text-muted)">${escapeHtml(g.purpose || '')}</div>
      </div>
      <span style="font-size:13px;color:var(--text-muted);font-weight:800;white-space:nowrap">${tableSize(g.size_fmt)}</span>
    </div>`).join('');

  const tableRows = tables.map(t => `
    <tr>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:var(--text);word-break:break-all">${escapeHtml(t.name || '')}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-muted)">${escapeHtml(t.group_title || '')}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-muted);text-align:right;white-space:nowrap">${t.row_count === null || t.row_count === undefined ? '-' : escapeHtml(String(t.row_count))}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-muted);text-align:right;white-space:nowrap">${tableSize(t.table_size_fmt)}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-muted);text-align:right;white-space:nowrap">${tableSize(t.index_size_fmt)}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text);font-weight:800;text-align:right;white-space:nowrap">${tableSize(t.size_fmt)}</td>
    </tr>`).join('');

  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:920px;width:96%;max-height:88vh;overflow:auto;box-shadow:0 20px 60px rgba(0,0,0,.35)">
      <div style="padding:20px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px">
        <div>
          <div style="font-size:16px;font-weight:800;color:var(--text)">主数据库占用明细</div>
          <div style="font-size:12px;color:var(--text-muted);margin-top:4px">${escapeHtml(data.file_name || 'legal_kb.db')} · 统计于 ${escapeHtml(data.generated_at || '')}</div>
        </div>
        <button onclick="closeMainDatabaseDetailsModal()" class="btn-icon" type="button" aria-label="关闭数据库详情"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div style="padding:14px 24px;border-bottom:1px solid var(--border);display:grid;grid-template-columns:repeat(auto-fit,minmax(min(140px,100%),1fr));gap:12px">
        <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:var(--bg-soft)">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">文件总大小</div>
          <div style="font-size:18px;font-weight:900;color:var(--text)">${escapeHtml(data.file_size_fmt || '0 B')}</div>
        </div>
        <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:var(--bg-soft)">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">有效数据/索引</div>
          <div style="font-size:18px;font-weight:900;color:var(--text)">${escapeHtml(data.active_size_fmt || '0 B')}</div>
        </div>
        <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:var(--bg-soft)">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">可复用空闲页</div>
          <div style="font-size:18px;font-weight:900;color:#b7791f">${escapeHtml(data.freelist_size_fmt || '0 B')}</div>
        </div>
        <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:var(--bg-soft)">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">页数/页大小</div>
          <div style="font-size:18px;font-weight:900;color:var(--text)">${escapeHtml(String(data.page_count || 0))} × ${escapeHtml(String(data.page_size || 0))}B</div>
        </div>
      </div>
      <div style="padding:12px 24px;background:rgba(183,121,31,.08);border-bottom:1px solid var(--border);font-size:13px;color:var(--text);line-height:1.6">
        主数据库由 Stella 维护。空闲页会在后续写入时复用。${data.dbstat_available === false ? '当前 SQLite 无法统计各表和索引的占用，以下仅显示记录数。' : ''}
      </div>
      <div style="flex:1;overflow-y:auto;padding:16px 20px;min-height:260px">
        <div style="font-size:14px;font-weight:800;color:var(--text);margin:0 0 10px 4px">按用途汇总</div>
        ${groups.length > 0 ? groupRows : '<div style="padding:24px;text-align:center;color:var(--text-muted);font-size:14px">暂无分组数据</div>'}
        <div style="font-size:14px;font-weight:800;color:var(--text);margin:20px 0 10px 4px">表与索引明细 <span style="font-size:12px;color:var(--text-muted);font-weight:500">共 ${tables.length} 张表，已全部展示</span></div>
        <div style="border:1px solid var(--border);border-radius:10px;overflow:auto">
          <table style="width:100%;border-collapse:collapse;min-width:760px;background:var(--bg-card)">
            <thead>
              <tr style="background:rgba(148,163,184,.12)">
                <th style="padding:10px;text-align:left;font-size:12px;color:var(--text-muted);border-bottom:1px solid var(--border)">表名</th>
                <th style="padding:10px;text-align:left;font-size:12px;color:var(--text-muted);border-bottom:1px solid var(--border)">类别</th>
                <th style="padding:10px;text-align:right;font-size:12px;color:var(--text-muted);border-bottom:1px solid var(--border)">记录数</th>
                <th style="padding:10px;text-align:right;font-size:12px;color:var(--text-muted);border-bottom:1px solid var(--border)">表数据</th>
                <th style="padding:10px;text-align:right;font-size:12px;color:var(--text-muted);border-bottom:1px solid var(--border)">索引</th>
                <th style="padding:10px;text-align:right;font-size:12px;color:var(--text-muted);border-bottom:1px solid var(--border)">合计</th>
              </tr>
            </thead>
            <tbody>${tableRows || '<tr><td colspan="6" style="padding:24px;text-align:center;color:var(--text-muted);font-size:14px">暂无表明细</td></tr>'}</tbody>
          </table>
        </div>
      </div>
      <div style="padding:16px 24px;border-top:1px solid var(--border);display:flex;justify-content:flex-end">
        <button onclick="closeMainDatabaseDetailsModal()" style="padding:12px 22px;border-radius:10px;border:1px solid var(--border);background:transparent;color:var(--text);cursor:pointer;font-size:14px;font-weight:700">关闭</button>
      </div>
    </div>`;

  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.74);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);
}
