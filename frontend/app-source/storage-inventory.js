
/* ─────────────────────────────────────────────
   储存管理
───────────────────────────────────────────── */
let storageDataCache = null;
let storageRequestGeneration = 0;
let storageListFilter = 'all';
let storageListSearch = '';
let articleOfflineBrowserCacheBytes = 0;

async function fetchStorageJson(url, options = {}) {
  const response = await fetch(url, {cache: 'no-store', ...options});
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(payload.detail || payload.message || '储存管理请求失败');
  }
  return payload;
}

async function measureArticleOfflineBrowserCacheBytes() {
  if (!('caches' in window)) return 0;
  try {
    if (!(await caches.has(ARTICLE_IMAGE_CACHE_NAME))) return 0;
    const cache = await caches.open(ARTICLE_IMAGE_CACHE_NAME);
    let size = 0;
    for (const request of await cache.keys()) {
      const response = await cache.match(request);
      if (response && response.type !== 'opaque') size += (await response.blob()).size;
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
  return fetchStorageJson('/api/storage-info')
    .then(data => {
      if (requestGeneration !== storageRequestGeneration || (!storageIsInline() && overlay?.style.display === 'none')) return;
      storageDataCache = data;
      renderStorageInfo(data);
      return measureArticleOfflineBrowserCacheBytes().then(bytes => {
        if (requestGeneration !== storageRequestGeneration || (!storageIsInline() && overlay?.style.display === 'none')) return;
        articleOfflineBrowserCacheBytes = bytes;
        const input = body?.querySelector('.storage-search input');
        const caret = document.activeElement === input ? [input.selectionStart, input.selectionEnd] : null;
        renderStorageInfo(data);
        if (caret) {
          const next = body.querySelector('.storage-search input');
          next?.focus({preventScroll: true});
          next?.setSelectionRange(...caret);
        }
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
  storageListFilter = ['all', 'cleanable', 'optional', 'system'].includes(filter) ? filter : 'all';
  if (storageDataCache) renderStorageInfo(storageDataCache);
}

function filterStorageItems(value) {
  const previous = document.querySelector('#storage-modal-body .storage-search input');
  const caret = previous ? [previous.selectionStart, previous.selectionEnd] : null;
  storageListSearch = String(value || '');
  if (storageDataCache) renderStorageInfo(storageDataCache);
  const input = document.querySelector('#storage-modal-body .storage-search input');
  input?.focus({preventScroll: true});
  if (caret) input?.setSelectionRange(...caret);
}

function refreshStorageAfterCleanup(message = '') {
  const overlay = document.getElementById('storage-modal-overlay');
  if (storageIsInline() || (overlay && overlay.style.display !== 'none')) {
    openStorageModal();
  } else if (message && typeof showToast === 'function') {
    showToast(message, 'success');
  }
}

function openOfflineCacheManager(inSettings = false) {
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
        ${articles.length ? '<button class="btn" type="button" onclick="showArticleOfflineCacheCleanConfirm()">清理离线副本</button>' : ''}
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

function renderStorageInfo(data) {
  const body = document.getElementById('storage-modal-body');
  if (!body) return;

  // 文件类型说明
  const fileTypeNotes = {
    '后端代码': { desc: '服务器端程序代码（不含浏览器运行资料）', safe: true, note: '不可清理' },
    '浏览器运行缓存': { desc: '法院在线服务下载的 Chromium 页面、组件与模型缓存', safe: false, note: '清理前会关闭后台法院浏览器，不会退出登录' },
    '历史备份文件': { desc: '更新、迁移或维护前创建的历史回滚快照', safe: true, note: '可选择清理' },
    '前端界面': { desc: '知识库页面、工具页、样式、图标和离线静态资源', safe: true, note: '不可清理' },
    '上传文件': { desc: '文章关联的原始文件', safe: false, note: '清理后文章正文内容不受影响' },
    '文章配图': { desc: '文章插图与 PDF 逐页渲染图片（含可选中文字层），阅读页平铺展示直接引用', safe: true, note: '不可清理' },
    '临时文件': { desc: '开发打包、更新工具及验收产物，按用途逐项核对', safe: true, note: '查看清理建议' },
    '测试代码': { desc: '后端功能自动化测试脚本', safe: true, note: '不可清理' },
    '桌面应用壳': { desc: 'macOS 原生应用壳与图标资源', safe: true, note: '不可清理' },
    '导出文件': { desc: '打包、验收和业务导出产物', safe: true, note: '可选择清理' },
    '本地桥接程序': { desc: '日历/通讯录桥接编译产物', safe: true, note: '不可清理' },
    '法答网数据': { desc: '法答网问答缓存数据', safe: true, note: '可重新爬取，建议保留' },
    '打包文件': { desc: '前端构建产物（可重新 build）', safe: false, note: '清理后可运行 build_mac.sh 重建' },
    'Logo 图片': { desc: '网站 Logo 图标文件', safe: true, note: '不可清理' },
    '主数据库': { desc: '当前运行中的 SQLite 数据库：文章正文、标签、笔记、索引和问答记录', safe: true, note: '不可清理' },
    '后端数据库': { desc: '后端数据库副本', safe: true, note: '不可清理' },
    '标签缓存库': { desc: '标签数据临时缓存', safe: true, note: '可安全清理，不影响文章数据' },
    '任务缓存库': { desc: '飞书待处理任务和标签队列', safe: true, note: '请保留' },
    '飞书配置': { desc: '飞书集成配置', safe: true, note: '不可清理' },
    '飞书监听': { desc: '飞书消息监听脚本', safe: true, note: '不可清理' },
    '飞书机器人': { desc: '飞书 Bot 程序', safe: true, note: '不可清理' },
    '无用缓存': { desc: 'Python 缓存、临时缓存、系统索引文件', safe: false, note: '可安全清理' },
    'Node 依赖': { desc: 'MCP/本地工具运行依赖', safe: true, note: '不可清理' },
    'Node 文档/示例/测试': { desc: 'node_modules 中不参与运行的测试、示例和文档目录', safe: true, note: '可选清理' },
    'Swift 编译缓存': { desc: 'calendar_bridge.swift 编译产生的模块缓存，可自动重建', safe: false, note: '可安全清理' },
    'MCP 服务': { desc: 'WorkBuddy 知识库连接服务', safe: true, note: '不可清理' },
    '运行日志': { desc: '服务日志和运行记录，可清空日志内容', safe: true, note: '可选清理' },
    '说明文档': { desc: '安装、部署、修复和使用说明文档', safe: true, note: '不可清理' },
    '维护脚本': { desc: '启动、重启、部署、修复和数据维护脚本', safe: true, note: '不可清理' },
    '本地配置': { desc: '访问密钥、AI 配置、启动项和打包配置', safe: true, note: '不可清理' },
    '包管理文件': { desc: 'Python/Node 依赖清单和锁定文件', safe: true, note: '不可清理' },
    '部署压缩包': { desc: '部署或迁移时生成的脚本归档，不参与运行', safe: true, note: '可选清理' },
    '旧数据库文件': { desc: '非当前运行库的数据库，可能含有历史资料', safe: true, note: '请保留' },
    '其它项目文件': { desc: '未归入上述类别的项目辅助文件', safe: true, note: '不可清理' },
  };

  // 后端返回的 kind 是唯一权威来源；这里仅保留旧版本后端的兼容映射。
  const cleanableTypes = {
    'dist': '打包文件',
    'temp_files': '临时文件',
    'safe_cache': '无用缓存',
    'swift_cache': 'Swift 编译缓存',
    'browser_runtime_cache': '浏览器运行缓存',
  };
  const optionalTypes = new Set(['temp_files', 'node_aux', 'project_archives', 'runtime_logs', 'history_backups', 'uploads']);
  const actionableTypes = new Set([
    ...Object.keys(cleanableTypes), ...optionalTypes,
  ]);

  const itemDisplayKind = item => {
    if (['cleanable', 'optional', 'system'].includes(item.kind)) return item.kind;
    if (optionalTypes.has(item.raw)) return 'optional';
    if (cleanableTypes[item.raw]) return 'cleanable';
    return 'system';
  };
  const normalizedQuery = storageListSearch.trim().toLowerCase();
  const matchesQuery = item => !normalizedQuery || [item.name, item.desc, item.raw]
    .some(value => String(value || '').toLowerCase().includes(normalizedQuery));
  const filteredItems = (data.items || []).filter(item => {
    const kind = itemDisplayKind(item);
    return (storageListFilter === 'all' || storageListFilter === kind) && matchesQuery(item);
  });

  // 分类：可直接清理 / 需确认 / 核心文件。不要把可回收的历史备份混入核心文件。
  const allCleanable = [];
  const allOptional = [];
  const cleanable = [];
  const optional = [];
  const systemFiles = [];
  (data.items || []).forEach(item => {
    const kind = itemDisplayKind(item);
    const normalizedItem = {...item, _storageKind: kind};
    if (kind === 'cleanable') {
      allCleanable.push(normalizedItem);
    } else if (kind === 'optional') {
      allOptional.push(normalizedItem);
    }
    if (!filteredItems.includes(item)) return;
    if (kind === 'cleanable') cleanable.push(normalizedItem);
    else if (kind === 'optional') optional.push(normalizedItem);
    else systemFiles.push(normalizedItem);
  });

  // 项目图标（按项目 raw 覆盖，未覆盖的按 可清理/可选/系统 回落）
  const ICON_DB = '<svg viewBox="0 0 24 24"><ellipse cx="12" cy="5.4" rx="7.2" ry="2.7"/><path d="M4.8 5.4v13.2c0 1.5 3.2 2.7 7.2 2.7s7.2-1.2 7.2-2.7V5.4"/><path d="M4.8 12c0 1.5 3.2 2.7 7.2 2.7s7.2-1.2 7.2-2.7"/></svg>';
  const ICON_TRASH = '<svg viewBox="0 0 24 24"><path d="M3 6.2h18"/><path d="M8.2 6.2V4.4A1.4 1.4 0 019.6 3h4.8a1.4 1.4 0 011.4 1.4v1.8"/><path d="M18.8 6.2l-.9 13.4a2 2 0 01-2 1.9H8.1a2 2 0 01-2-1.9L5.2 6.2"/><path d="M10 11.4v5.4M14 11.4v5.4"/></svg>';
  const ICON_CLOCK = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.6"/><path d="M12 7.4V12l3.2 2"/></svg>';
  const ICON_SHIELD = '<svg viewBox="0 0 24 24"><path d="M12 3l7.2 2.4v5c0 4.6-3 8.3-7 9.8-4-1.5-7-5.2-7-9.8V5.4L12 3z"/><path d="M9 12.6l2.1 2.1 3.9-3.9"/></svg>';
  const ICON_GLOBE = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.6"/><path d="M3.4 12h17.2"/><path d="M12 3.4c2.3 2.3 3.5 5.1 3.5 8.6s-1.2 6.3-3.5 8.6c-2.3-2.3-3.5-5.1-3.5-8.6s1.2-6.3 3.5-8.6z"/></svg>';
  const STORAGE_ICON_MAP = {
    'legal_kb.db': ICON_DB,
    'history_backups': ICON_DB,
    'browser_runtime_cache': ICON_GLOBE,
    'uploads': '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M12 16.2V8.6"/><path d="M8.8 11.6L12 8.4l3.2 3.2"/><path d="M7.5 16.6h9"/></svg>',
    'article_images': '<svg viewBox="0 0 24 24"><rect x="3" y="4.4" width="18" height="15.2" rx="2.2"/><circle cx="9" cy="9.8" r="1.9"/><path d="M4.6 17.2l4.8-4.9 3 3 2.6-2.6 4.4 4.5"/></svg>',
    'temp_files': '<svg viewBox="0 0 24 24"><path d="M4 5.4h16l-1 13.2a1.8 1.8 0 01-1.8 1.6H6.8a1.8 1.8 0 01-1.8-1.6L4 5.4z"/><path d="M8.8 9.2v6.4M12 9.2v6.4M15.2 9.2v6.4"/></svg>',
    'runtime_logs': '<svg viewBox="0 0 24 24"><path d="M6 2.8h8.4l4.8 4.8V21.2H6z"/><path d="M14.4 2.8v4.8h4.8"/><path d="M9 11.5h6M9 15h4"/></svg>',
    'frontend': '<svg viewBox="0 0 24 24"><rect x="3" y="4.2" width="18" height="15.6" rx="2.4"/><path d="M3 9.6h18"/><path d="M7.8 9.6V19.8"/></svg>',
    'dist': '<svg viewBox="0 0 24 24"><path d="M12 2.6l8.2 4.7v9.4L12 21.4l-8.2-4.7V7.3L12 2.6z"/><path d="M12 12l8.2-4.7M12 12v9.4M12 12L3.8 7.3"/></svg>',
    'mcp-server': '<svg viewBox="0 0 24 24"><rect x="4" y="3.8" width="16" height="7" rx="1.8"/><rect x="4" y="13.2" width="16" height="7" rx="1.8"/><path d="M7.2 7.3h.01M7.2 16.7h.01M10.5 7.3H18M10.5 16.7H18"/></svg>',
    'fada-wang': '<svg viewBox="0 0 24 24"><path d="M12 3.2l1.7 4 4 1.7-4 1.7-1.7 4-1.7-4-4-1.7 4-1.7 1.7-4z"/><path d="M18.6 14.6l.8 1.9 1.9.8-1.9.8-.8 1.9-.8-1.9-1.9-.8 1.9-.8.8-1.9z"/></svg>',
    'swift_cache': '<svg viewBox="0 0 24 24"><path d="M8.5 7.5L4 12l4.5 4.5M15.5 7.5L20 12l-4.5 4.5"/><path d="M13.5 5.5l-3 13"/></svg>',
    'pending_tasks.db': '<svg viewBox="0 0 24 24"><path d="M3.5 12.3V4.2a.9.9 0 01.9-.9h8.1c.9 0 .48.1.66.26l7.4 7.4c.6.6.6 1.6 0 2.2l-6.4 6.4c-.6.6-1.6.6-2.2 0l-7.4-7.4a.9.9 0 01-.26-.64z"/><circle cx="8.4" cy="8.4" r="1.4"/></svg>',
  };

  function storageIconFor(item, isCleanable, isOptional) {
    const custom = STORAGE_ICON_MAP[item.raw];
    if (custom) return custom;
    return isCleanable ? ICON_TRASH : isOptional ? ICON_CLOCK : ICON_SHIELD;
  }

  // 生成单个项目卡片
  function renderItemRow(item) {
    const barWidth = data.total > 0 ? Math.round((item.size / data.total) * 100) : 0;
    const itemKind = item._storageKind || itemDisplayKind(item);
    const isCleanable = itemKind === 'cleanable';
    const isOptional = itemKind === 'optional';
    const isActionable = (isCleanable || isOptional) && actionableTypes.has(item.raw);
    const hasFileDetails = Array.isArray(item.files);
    const isInspectable = item.raw === 'temp_files' || item.raw === 'outputs' || item.raw === 'legal_kb.db' || item.raw === 'scheduled_backups' || hasFileDetails;
    const toneCls = isOptional ? 'st-optional' : isCleanable ? 'st-clean' : 'st-system';
    const noteInfo = fileTypeNotes[item.name] || { desc: item.desc || '', safe: !isCleanable, note: isCleanable ? '可安全清理' : '不可清理' };
    const tagText = isOptional ? '可选' : isCleanable ? '可清理' : '系统';
    const actionText = item.raw === 'uploads' || item.raw === 'runtime_logs' || item.raw === 'history_backups' ? '选择清理' : '清理';
    const iconSvg = storageIconFor(item, isCleanable, isOptional);

    return `
      <div class="storage-item ${toneCls}">
        <div class="storage-item-icon">${iconSvg}</div>
        <div class="storage-item-main">
          <div class="storage-item-line">
            <span class="storage-item-name">${escapeHtml(item.name)}</span>
            <span class="storage-tag">${tagText}</span>
          </div>
          <div class="storage-item-desc">${escapeHtml(item.desc || noteInfo.desc)}${item.count ? ` · ${item.count} 个文件` : ''}</div>
          <div class="storage-item-bar"><i style="width:${barWidth}%"></i></div>
        </div>
        <div class="storage-item-side">
          <span class="storage-item-size">${escapeHtml(item.size_fmt)}</span>
          ${isInspectable ? `
            <button class="storage-action-btn" onclick="${item.raw === 'temp_files' ? 'showTemporaryFilesModal()' : item.raw === 'outputs' ? 'showExportFilesModal()' : item.raw === 'scheduled_backups' ? 'openBackupFilesFromStorage()' : hasFileDetails ? `showStorageFileDetails('${item.raw}')` : 'showMainDatabaseDetailsModal()'}">
              <svg width="12" height="12" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9.2"/><path d="M12 15.8v-4.4M12 8.2h.01"/></svg>
              查看明细
            </button>
          ` : isActionable && item.size > 0 ? `
            <button class="storage-action-btn" onclick="showCleanConfirm('${item.raw}')">
              <svg width="12" height="12" viewBox="0 0 24 24"><path d="M3 6.2h18"/><path d="M8.2 6.2V4.4A1.4 1.4 0 019.6 3h4.8a1.4 1.4 0 011.4 1.4v1.8"/><path d="M18.8 6.2l-.9 13.4a2 2 0 01-2 1.9H8.1a2 2 0 01-2-1.9L5.2 6.2"/></svg>
              ${actionText}
            </button>
          ` : `<span class="storage-note-hint">${escapeHtml(noteInfo.note)}</span>`}
        </div>
      </div>`;
  }

  const cachedOfflineArticles = articleOfflineSnapshot?.articles || [];
  const offlineContentBytes = articleOfflineSnapshot
    ? articleOfflineContentByteLength(JSON.stringify(articleOfflineSnapshot))
    : 0;
  const offlineStoredBytes = offlineContentBytes + (Number(articleOfflineBrowserCacheBytes) || 0);
  const offlineCacheSize = offlineStoredBytes > 0 ? `约 ${formatStorageBytes(offlineStoredBytes)}` : '0 B';
  const offlineExcluded = Number(articleOfflineSnapshot?.excluded_oversized || 0)
    + Number(articleOfflineSnapshot?.client_excluded_oversized || 0);
  const offlineVisible = storageListFilter === 'all' || storageListFilter === 'cleanable';
  const offlineMatches = !normalizedQuery || '文章离线缓存 浏览器副本'.includes(normalizedQuery);
  const offlineBarWidth = offlineStoredBytes > 0
    ? Math.min(100, Math.max(2, Math.round((offlineStoredBytes / Math.max((data.total || 0) + offlineStoredBytes, 1)) * 100)))
    : 0;
  const offlineCacheRow = `
    <div class="storage-item st-clean storage-offline-item">
      <div class="storage-item-icon">${ICON_GLOBE}</div>
      <div class="storage-item-main">
        <div class="storage-item-line">
          <span class="storage-item-name">文章离线缓存</span>
          <span class="storage-tag">可清理</span>
        </div>
        <div class="storage-item-desc">浏览器端副本 · ${cachedOfflineArticles.length} 篇 · 离线资料及图片${articleOfflineBrowserCacheBytes === null ? ' · 图片容量暂未取得' : ''}${offlineExcluded ? ` · 已排除 ${offlineExcluded} 篇超大文章` : ''}</div>
        <div class="storage-item-bar"><i style="width:${offlineBarWidth}%"></i></div>
      </div>
      <div class="storage-item-side">
        <span class="storage-item-size">${offlineCacheSize}</span>
        <button class="storage-action-btn" onclick="showArticleOfflineCacheCleanConfirm()" ${offlineStoredBytes > 0 ? '' : 'disabled'}>
          <svg width="12" height="12" viewBox="0 0 24 24"><path d="M3 6.2h18"/><path d="M8.2 6.2V4.4A1.4 1.4 0 019.6 3h4.8a1.4 1.4 0 011.4 1.4v1.8"/><path d="M18.8 6.2l-.9 13.4a2 2 0 01-2 1.9H8.1a2 2 0 01-2-1.9L5.2 6.2"/><path d="M10 11.4v5.4M14 11.4v5.4"/></svg>
          安全清理
        </button>
      </div>
    </div>`;
  const hasOfflineCache = offlineStoredBytes > 0 || cachedOfflineArticles.length > 0;
  const renderGroup = (title, hint, items) => items.length
    ? `<div class="storage-group-head"><span>${title}</span><small>${hint}</small></div>${items.map(item => renderItemRow(item)).join('')}`
    : '';
  const allRows = [
    offlineVisible && offlineMatches && hasOfflineCache ? offlineCacheRow : '',
    renderGroup('可直接清理', '不会影响文章正文和主数据库', cleanable),
    renderGroup('需确认释放', '删除前请查看用途和影响', optional),
    renderGroup('系统文件', '应用运行所需，不提供删除', systemFiles),
  ].join('') || '<div class="storage-empty-state">没有匹配的储存项目</div>';
  const listedTotal = Number.isFinite(data.listed_total)
    ? data.listed_total
    : (data.items || []).reduce((sum, item) => sum + (item.size || 0), 0);
  const listedTotalFmt = data.listed_total_fmt || formatStorageBytes(listedTotal);
  const unclassified = Number.isFinite(data.unclassified) ? data.unclassified : Math.max((data.total || 0) - listedTotal, 0);
  const unclassifiedFmt = data.unclassified_fmt || formatStorageBytes(unclassified);
  const reconcileOk = (data.total || 0) === listedTotal;

  // 概览统计：把需要用户判断的历史备份单独展示，避免误认为都是核心文件。
  const cleanableTotal = allCleanable.reduce((sum, item) => sum + (item.size || 0), 0);
  const optionalTotal = allOptional.reduce((sum, item) => sum + (item.size || 0), 0);
  const cleanableFmt = formatStorageBytes(cleanableTotal);
  const optionalFmt = formatStorageBytes(optionalTotal);
  const coreTotal = Math.max(listedTotal - cleanableTotal - optionalTotal, 0);
  const coreFmt = formatStorageBytes(coreTotal);
  const cleanablePct = listedTotal > 0 ? Math.min(100, Math.round((cleanableTotal / listedTotal) * 100)) : 0;
  const optionalPct = listedTotal > 0 ? Math.min(100, Math.round((optionalTotal / listedTotal) * 100)) : 0;
  const corePct = listedTotal > 0 ? Math.round((coreTotal / listedTotal) * 100) : 0;
  const itemCount = (data.items || []).length;
  const visibleItemCount = filteredItems.length + (offlineVisible && offlineMatches && hasOfflineCache ? 1 : 0);
  const tabCounts = kind => (data.items || []).filter(item => itemDisplayKind(item) === kind).length
    + (kind === 'cleanable' && hasOfflineCache ? 1 : 0);
  const backupItem = allOptional.find(item => item.raw === 'history_backups');
  const recommendation = backupItem && backupItem.size > 0 ? `
    <div class="storage-recommendation">
      <div class="storage-recommendation-icon">!</div>
      <div class="storage-recommendation-copy">
        <strong>发现 ${backupItem.count || 0} 个历史备份文件，占用 ${escapeHtml(backupItem.size_fmt)}</strong>
        <span>备份只用于回滚，不参与当前知识库运行。确认近期不需要恢复到更新前状态后，可手动选择删除。</span>
      </div>
      <button class="storage-recommendation-btn" onclick="showHistoryBackupsModal()">查看备份</button>
    </div>` : '';

  body.innerHTML = `
    <div class="storage-hero">
      <div class="storage-hero-main">
        <span class="storage-hero-label">本地文件总量</span>
        <div class="storage-hero-value">${escapeHtml(data.total_fmt)}</div>
        <div class="storage-hero-meta">${itemCount} 个本地项目 · 浏览器离线缓存另计 · 统计于 ${escapeHtml(data.generated_at)}</div>
        <span class="storage-hero-reconcile ${reconcileOk ? 'ok' : 'warn'}">
          <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">${reconcileOk ? '<path d="M20 6L9 17l-5-5"/>' : '<circle cx="12" cy="12" r="9"/><path d="M12 8v4M12 16h.01"/>'}</svg>
          分类合计 ${listedTotalFmt}${reconcileOk ? '，已与总占用对齐' : `，未分类 ${unclassifiedFmt}`}
        </span>
      </div>
      <div class="storage-hero-stats">
        <div class="storage-mini-stat clean">
          <span class="storage-mini-label"><i></i>可直接清理</span>
          <strong class="storage-mini-value">${cleanableFmt}</strong>
          <div class="storage-mini-bar"><i style="width:${cleanablePct}%"></i></div>
        </div>
        <div class="storage-mini-stat optional">
          <span class="storage-mini-label"><i></i>需确认释放</span>
          <strong class="storage-mini-value">${optionalFmt}</strong>
          <div class="storage-mini-bar"><i style="width:${optionalPct}%"></i></div>
        </div>
        <div class="storage-mini-stat core">
          <span class="storage-mini-label"><i></i>核心文件</span>
          <strong class="storage-mini-value">${coreFmt}</strong>
          <div class="storage-mini-bar"><i style="width:${corePct}%"></i></div>
        </div>
      </div>
    </div>

    ${recommendation}

    <div class="storage-legend">
      <span><i class="dot clean"></i>红色「可直接清理」不影响文章正文与数据库</span>
      <span><i class="dot optional"></i>黄色「需确认释放」删除前可查看用途和影响</span>
      <span><i class="dot system"></i>绿色「系统」为核心文件，请勿清理</span>
    </div>

    <div class="storage-toolbar">
      <div class="storage-tabs" role="tablist" aria-label="储存项目筛选">
        <button type="button" class="storage-tab ${storageListFilter === 'all' ? 'active' : ''}" onclick="setStorageListFilter('all')">全部 <b>${itemCount + Number(hasOfflineCache)}</b></button>
        <button type="button" class="storage-tab ${storageListFilter === 'cleanable' ? 'active' : ''}" onclick="setStorageListFilter('cleanable')">可直接清理 <b>${tabCounts('cleanable')}</b></button>
        <button type="button" class="storage-tab ${storageListFilter === 'optional' ? 'active' : ''}" onclick="setStorageListFilter('optional')">需确认 <b>${tabCounts('optional')}</b></button>
        <button type="button" class="storage-tab ${storageListFilter === 'system' ? 'active' : ''}" onclick="setStorageListFilter('system')">系统文件 <b>${tabCounts('system')}</b></button>
      </div>
      <label class="storage-search"><span>⌕</span><input type="search" value="${escapeHtml(storageListSearch)}" placeholder="搜索项目" oninput="filterStorageItems(this.value)" aria-label="搜索储存项目"></label>
      <button type="button" class="storage-refresh-btn" onclick="openStorageModal()" aria-label="刷新储存统计">刷新</button>
    </div>

    <div class="storage-section-head">
      <h4>空间明细</h4>
      <span class="storage-section-count">${visibleItemCount} 项</span>
    </div>

    <div class="storage-list">
      ${allRows}
    </div>

    <div class="storage-footnote">本地总量按文件内容字节统计，范围为当前运行目录、配置的数据目录和备份。其它源码检出、链接及系统目录元数据不计入。浏览器离线缓存为单独估算，清理后的实际磁盘变化可能不同。</div>`;
}

function formatStorageBytes(b) {
  b = Number(b) || 0;
  if (b < 1024) return `${b} B`;
  if (b < 1024 ** 2) return `${(b / 1024).toFixed(1)} KiB`;
  if (b < 1024 ** 3) return `${(b / 1024 ** 2).toFixed(1)} MiB`;
  return `${(b / 1024 ** 3).toFixed(2)} GiB`;
}

function showArticleOfflineCacheCleanConfirm() {
  const overlay = document.createElement('div');
  overlay.className = 'confirm-modal-overlay';
  overlay.id = 'clean-confirm-overlay';
  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;padding:28px;max-width:390px;width:90%;text-align:center;box-shadow:0 20px 60px rgba(0,0,0,.3)">
      <div style="width:56px;height:56px;margin:0 auto 16px;border-radius:50%;background:rgba(39,174,96,.1);display:flex;align-items:center;justify-content:center">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#27ae60" stroke-width="2"><path d="M3 6h18M19 6v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6m3 0V4a2 2 0 012-2h4a2 2 0 012 2v2"/></svg>
      </div>
      <div style="font-size:17px;font-weight:600;margin-bottom:10px;color:var(--text)">安全清理文章离线缓存</div>
      <div style="font-size:13px;color:var(--text-muted);line-height:1.7;margin-bottom:24px">
        只删除 Safari 网页应用中的文章离线副本、旧版快照和离线图片缓存。<br>
        <strong style="color:var(--text)">不会删除主数据库、文章、笔记、标签、案件或上传原件。</strong><br>
        联网使用不受影响，缓存会在后续周期按“单篇不超过 800 KB”的新规则重建。
      </div>
      <div style="display:flex;gap:10px;justify-content:center">
        <button onclick="closeCleanConfirm()" style="flex:1;padding:11px 20px;border-radius:8px;border:1px solid var(--border);background:transparent;color:var(--text);cursor:pointer;font-size:13px;font-weight:500">取消</button>
        <button onclick="doClearArticleOfflineCache()" style="flex:1;padding:11px 20px;border-radius:8px;border:none;background:#27864b;color:white;cursor:pointer;font-size:13px;font-weight:600">确认安全清理</button>
      </div>
    </div>`;
  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.7);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);
}

async function clearArticleOfflineBrowserCache() {
  articleOfflineCacheGeneration += 1;
  const pendingImageCache = articleOfflineImageCachePromise;
  if (pendingImageCache) {
    await pendingImageCache.catch(() => {});
  }
  if ('indexedDB' in window) {
    const db = await openArticleOfflineDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(ARTICLE_OFFLINE_STORE, 'readwrite');
      tx.objectStore(ARTICLE_OFFLINE_STORE).clear();
      tx.oncomplete = () => { db.close(); resolve(); };
      tx.onerror = () => { db.close(); reject(tx.error); };
      tx.onabort = () => { db.close(); reject(tx.error || new Error('离线缓存事务已取消')); };
    });
  }
  if ('caches' in window) {
    await caches.delete(ARTICLE_IMAGE_CACHE_NAME);
  }
  articleOfflineSnapshot = null;
  articleOfflineBrowserCacheBytes = 0;
  articleOfflineReady = false;
  articleOfflineMode = false;
  ARTICLE_OFFLINE_LEGACY_SYNCED_AT_KEYS.forEach(key => localStorage.removeItem(key));
  // 避免用户刚清理后后台立即重建；12 小时维护周期后按新规则自动恢复。
  localStorage.setItem(ARTICLE_OFFLINE_SYNCED_AT_KEY, String(Date.now()));
}

async function doClearArticleOfflineCache() {
  closeCleanConfirm();
  const body = document.getElementById('storage-modal-body');
  if (body) body.innerHTML = '<div class="storage-loading"><span class="storage-spinner"></span><p>正在安全清理文章离线缓存…</p></div>';
  try {
    await clearArticleOfflineBrowserCache();
    if (typeof showToast === 'function') showToast('文章离线缓存已安全清理，主数据库未改动');
    refreshStorageAfterCleanup('文章离线缓存已安全清理');
  } catch (error) {
    if (body) {
      body.innerHTML = `<div class="storage-error">清理失败：${escapeHtml(error.message || String(error))}</div>`;
    }
  }
}

// 清理确认弹窗（打包文件）
function showDistCleanConfirm(type) {
  if (type === 'temp_files') { showTemporaryFilesModal(); return; }
  const names = {
    'dist': '打包文件',
    'uploads': '上传文件',
    'temp_files': '临时文件',
    'safe_cache': '无用缓存',
    'swift_cache': 'Swift 编译缓存',
    'browser_runtime_cache': '浏览器运行缓存',
    'node_aux': 'Node 文档/示例/测试',
    'project_archives': '部署压缩包',
    'legacy_databases': '旧数据库占位',
    'pending_tasks.db': '任务缓存库',
    'runtime_logs': '运行日志',
    'history_backups': '历史备份文件'
  };
  const msg = type === 'dist'
    ? `清理后可重新运行 <code>build_mac.sh</code> 重新生成。`
    : type === 'temp_files'
      ? `按具体项目查看用途、清理建议及影响；不支持整目录清空。`
      : type === 'safe_cache'
      ? `仅清理 Python 缓存、临时缓存和系统索引文件，不删除数据库、文章、上传文件或代码。`
        : type === 'swift_cache'
          ? `仅删除 Swift 编译缓存目录。该缓存由本地日历桥接组件编译时生成，需要时会自动重建。`
          : type === 'browser_runtime_cache'
            ? `清理前会先关闭后台法院浏览器，再删除其 Chromium 页面、组件与模型缓存。不会删除登录状态、Cookie、本地设置、已下载文书或案件数据；下次使用时部分缓存可能自动重新生成。`
        : type === 'node_aux'
          ? `仅删除 <code>node_modules</code> 中的测试、示例和文档目录，不删除 MCP 服务运行入口和依赖包主体。`
          : type === 'project_archives'
            ? `仅删除部署/迁移时生成的 <code>scripts.zip</code>，不影响知识库运行。`
            : type === 'legacy_databases'
              ? `仅删除非当前运行库的旧数据库占位/副本文件，不删除当前运行中的 <code>legal_kb.db</code> 和数据库备份。`
              : type === 'pending_tasks.db'
                ? `仅清理后台任务记录缓存，不影响文章正文、标签和主数据库。`
                : type === 'runtime_logs'
                  ? `仅清空 <code>*.log</code> 日志内容，不删除数据库、文章、上传文件或程序代码。`
                : type === 'history_backups'
                    ? `仅删除可选择的历史回滚快照，不删除当前运行中的 <code>legal_kb.db</code>、文章或上传文件。`
                    : ``;

  const overlay = document.createElement('div');
  overlay.className = 'confirm-modal-overlay';
  overlay.id = 'clean-confirm-overlay';
  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;padding:28px;max-width:360px;width:90%;text-align:center;box-shadow:0 20px 60px rgba(0,0,0,.3)">
      <div style="width:56px;height:56px;margin:0 auto 16px;border-radius:50%;background:rgba(192,57,43,.1);display:flex;align-items:center;justify-content:center">
        <svg width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#c0392b" stroke-width="2"><path d="M3 6h18M19 6v14a2 2 0 01-2 2H7a2 2 0 01-2-2V6m3 0V4a2 2 0 012-2h4a2 2 0 012 2v2"/></svg>
      </div>
      <div style="font-size:17px;font-weight:600;margin-bottom:10px;color:var(--text)">确认清理${names[type]}</div>
      <div style="font-size:13px;color:var(--text-muted);line-height:1.6;margin-bottom:24px">
        确定要清理"${names[type]}"吗？${msg}
      </div>
      <div style="display:flex;gap:10px;justify-content:center">
        <button onclick="closeCleanConfirm()" style="flex:1;padding:11px 20px;border-radius:8px;border:1px solid var(--border);background:transparent;color:var(--text);cursor:pointer;font-size:13px;font-weight:500">取消</button>
        <button onclick="doClean('${type}')" style="flex:1;padding:11px 20px;border-radius:8px;border:none;background:#c0392b;color:white;cursor:pointer;font-size:13px;font-weight:600">确认</button>
      </div>
    </div>`;
  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.7);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);
}

function closeCleanConfirm() {
  const overlay = document.getElementById('clean-confirm-overlay');
  if (overlay) overlay.remove();
}

async function doClean(type) {
  closeCleanConfirm();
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
      body: JSON.stringify({type: type})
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
        <button onclick="closeMainDatabaseDetailsModal()" style="background:none;border:none;cursor:pointer;color:var(--text-muted);font-size:20px;width:32px;height:32px;border-radius:8px;display:flex;align-items:center;justify-content:center">✕</button>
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
      <span style="font-size:13px;color:var(--text-muted);font-weight:800;white-space:nowrap">${escapeHtml(g.size_fmt || '0 B')}</span>
    </div>`).join('');

  const tableRows = tables.map(t => `
    <tr>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;color:var(--text);word-break:break-all">${escapeHtml(t.name || '')}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-muted)">${escapeHtml(t.group_title || '')}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-muted);text-align:right;white-space:nowrap">${t.row_count === null || t.row_count === undefined ? '-' : escapeHtml(String(t.row_count))}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-muted);text-align:right;white-space:nowrap">${escapeHtml(t.table_size_fmt || '0 B')}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text-muted);text-align:right;white-space:nowrap">${escapeHtml(t.index_size_fmt || '0 B')}</td>
      <td style="padding:9px 10px;border-bottom:1px solid var(--border);font-size:12px;color:var(--text);font-weight:800;text-align:right;white-space:nowrap">${escapeHtml(t.size_fmt || '0 B')}</td>
    </tr>`).join('');

  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:920px;width:96%;max-height:88vh;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,.35)">
      <div style="padding:20px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px">
        <div>
          <div style="font-size:16px;font-weight:800;color:var(--text)">主数据库占用明细</div>
          <div style="font-size:12px;color:var(--text-muted);margin-top:4px">${escapeHtml(data.file_name || 'legal_kb.db')} · 统计于 ${escapeHtml(data.generated_at || '')}</div>
        </div>
        <button onclick="closeMainDatabaseDetailsModal()" style="background:none;border:none;cursor:pointer;color:var(--text-muted);font-size:20px;width:32px;height:32px;border-radius:8px;display:flex;align-items:center;justify-content:center">✕</button>
      </div>
      <div style="padding:14px 24px;border-bottom:1px solid var(--border);display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px">
        <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:rgba(248,250,252,.72)">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">文件总大小</div>
          <div style="font-size:18px;font-weight:900;color:var(--text)">${escapeHtml(data.file_size_fmt || '0 B')}</div>
        </div>
        <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:rgba(248,250,252,.72)">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">有效数据/索引</div>
          <div style="font-size:18px;font-weight:900;color:var(--text)">${escapeHtml(data.active_size_fmt || '0 B')}</div>
        </div>
        <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:rgba(248,250,252,.72)">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">可复用空闲页</div>
          <div style="font-size:18px;font-weight:900;color:#b7791f">${escapeHtml(data.freelist_size_fmt || '0 B')}</div>
        </div>
        <div style="border:1px solid var(--border);border-radius:10px;padding:12px 14px;background:rgba(248,250,252,.72)">
          <div style="font-size:12px;color:var(--text-muted);margin-bottom:4px">页数/页大小</div>
          <div style="font-size:18px;font-weight:900;color:var(--text)">${escapeHtml(String(data.page_count || 0))} × ${escapeHtml(String(data.page_size || 0))}B</div>
        </div>
      </div>
      <div style="padding:12px 24px;background:rgba(183,121,31,.08);border-bottom:1px solid var(--border);font-size:13px;color:#92400e;line-height:1.6">
        主数据库是一个 SQLite 文件，不能像上传附件一样按文件删除。这里展示的是内部表、索引和空闲页；空闲页会被后续写入复用，不会影响正常使用。
      </div>
      <div style="flex:1;overflow-y:auto;padding:16px 20px;min-height:260px">
        <div style="font-size:14px;font-weight:800;color:var(--text);margin:0 0 10px 4px">按用途汇总</div>
        ${groups.length > 0 ? groupRows : '<div style="padding:24px;text-align:center;color:var(--text-muted);font-size:14px">暂无分组数据</div>'}
        <div style="font-size:14px;font-weight:800;color:var(--text);margin:20px 0 10px 4px">表与索引明细 <span style="font-size:12px;color:var(--text-muted);font-weight:500">共 ${tables.length} 张表，已全部展示</span></div>
        <div style="border:1px solid var(--border);border-radius:10px;overflow:auto">
          <table style="width:100%;border-collapse:collapse;min-width:760px;background:rgba(255,255,255,.45)">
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
