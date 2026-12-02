
const DOMAINS_OFFLINE_CACHE_KEY = 'legal_kb_domains_cache_v1';
const AUTHORS_OFFLINE_CACHE_KEY = 'legal_kb_authors_cache_v1';

function readNavDirectoryCache(key) {
  try {
    const items = JSON.parse(localStorage.getItem(key) || '[]');
    return Array.isArray(items) ? items : [];
  } catch (e) {
    return [];
  }
}

function writeNavDirectoryCache(key, items) {
  try { localStorage.setItem(key, JSON.stringify(items || [])); } catch (e) { /* ignore */ }
}

function renderDomains(domains) {
    const container = $('domain-list');
    if (!container) return;
    if (!domains.length && !_domainPendingCount) {
      container.innerHTML = '<div style="padding:8px 10px;font-size:12px;color:rgba(255,255,255,.3)">离线且暂无分类缓存</div>';
      return;
    }
    const domainAiSvg = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none"><path d="M13 1H3a1 1 0 00-1 1v8a1 1 0 001 1h2v3l3-3h5a1 1 0 001-1V2a1 1 0 00-1-1z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M5 6h6M5 9h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>`;
    const orderedDomains = _sortedFacetItems(domains.filter(d => Number(d.count) > 0 || (d.children || []).length > 0), 'domain', 'domainOrder');
    if (!orderedDomains.length && !_domainPendingCount) {
      container.innerHTML = '<div class="tags-empty">文章入库后将自动显示专业领域</div>';
      return;
    }
    container.innerHTML = (_domainPendingCount ? `<button type="button" class="domain-child domain-pending ${state.view==='pending-domains'?'active':''}" onclick="selectPendingDomains()"><span>待分类</span><span class="domain-count">${_domainPendingCount}</span></button>` : '') + orderedDomains.map(d => `
      <div class="domain-item ${state.domain === d.domain && !state.subcategoryId ? 'active' : ''}"
           data-domain="${escapeAttr(d.domain)}"
           onclick="selectDomain(this.dataset.domain)">
        ${(d.children || []).length ? `<button type="button" class="domain-expand" aria-label="展开${escapeAttr(d.domain)}的子分类" aria-expanded="false" onclick="event.stopPropagation();toggleDomainChildren(this)">›</button>` : ''}
        <span class="domain-dot"></span>
        <span style="flex:1;overflow:hidden;text-overflow:ellipsis">${escapeHtml(d.domain)}</span>
        <span class="domain-count">${d.count}</span>
        <button class="domain-ask-btn" title="AI增强（${escapeHtml(d.domain)}）"
                onclick="event.stopPropagation(); openDomainAskPanel(this.closest('.domain-item').dataset.domain)"
                >${domainAiSvg}</button>
      </div>${(d.children || []).length ? `<div class="domain-children" hidden>${d.children.map(c => `<button type="button" class="domain-child ${state.subcategoryId===c.id?'active':''}" data-id="${Number(c.id)}" data-domain="${escapeAttr(d.domain)}" data-name="${escapeAttr(c.name)}" onclick="selectSubcategory(Number(this.dataset.id),this.dataset.domain,this.dataset.name)"><span>${escapeHtml(c.name)}</span><span class="domain-count">${Number(c.count)||0}</span></button>`).join('')}</div>` : ''}
    `).join('');
    if (state.subcategoryId) {
      const active = container.querySelector('.domain-child.active');
      if (active) { active.parentElement.hidden = false; active.parentElement.previousElementSibling?.querySelector('.domain-expand')?.setAttribute('aria-expanded','true'); }
    }
}

function toggleDomainChildren(button) {
  const children = button.closest('.domain-item')?.nextElementSibling;
  if (!children?.classList.contains('domain-children')) return;
  children.hidden = !children.hidden;
  button.setAttribute('aria-expanded', String(!children.hidden));
}

function selectSubcategory(id, domain, name) {
  clearActiveSavedView();
  state.domain = domain;
  state.subcategoryId = id;
  state.author = null;
  state.customTag = null;
  state.currentTagGroupId = null;
  state.customCategory = null;
  state.customCategoryTags = null;
  state.view = 'all';
  state.page = 1;
  $('page-title').textContent = `${domain} · ${name}`;
  renderDomains(_domainsEditorCache || []);
  loadArticles();
}

let domainDirectoryRequestVersion = 0;
async function loadDomains(offlineOnly = false) {
  const version = ++domainDirectoryRequestVersion;
  let domains = [];
  try {
    if (offlineOnly) throw new Error('offline');
    const [catalog, pending] = await Promise.all([apiFetch('/api/domains'), apiFetch('/api/domains/pending-count').catch(() => ({count:_domainPendingCount}))]);
    if (version !== domainDirectoryRequestVersion) return;
    domains = catalog;
    _domainPendingCount = Number(pending.count || 0);
    writeNavDirectoryCache(DOMAINS_OFFLINE_CACHE_KEY, domains);
  } catch (e) {
    if (version !== domainDirectoryRequestVersion) return;
    domains = readNavDirectoryCache(DOMAINS_OFFLINE_CACHE_KEY);
  }
  _domainsEditorCache = domains;
  renderDomains(domains);
  if ($('edit-tags-modal')?.classList.contains('open')) renderArticleSubcategories();
}

let _domainPendingCount = 0;

function selectPendingDomains() {
  clearActiveSavedView();
  state.domain = null;
  state.subcategoryId = null;
  state.author = null;
  state.customTag = null;
  state.currentTagGroupId = null;
  state.customCategory = null;
  state.customCategoryTags = null;
  state.view = 'pending-domains';
  state.page = 1;
  $('page-title').textContent = '待分类';
  renderDomains(_domainsEditorCache || []);
  loadArticles();
}

let domainModalParentId = null;
let domainReclassAfterId = 0;
let domainReclassPreview = null;
let domainReclassLoading = false;
let domainDiscoveryTimer = null;
let domainSuggestionFilter = 'all';
let domainSuggestionOffset = 0;
let domainSuggestionTotal = 0;
let domainSuggestionSearchTimer = null;
let domainSuggestionRequestId = 0;
let domainSuggestionLoading = false;
let domainOrderOpenRootId = null;

async function openDomainClassificationModal() {
  $('domain-classification-modal').classList.add('open');
  setDomainModalTab('suggestions');
  await Promise.allSettled([loadDomains(), loadDomainSuggestions(), loadDomainDiscoveryStatus()]);
  renderDomainModalParents();
  renderDomainChildOrder();
}

function closeDomainClassificationModal() {
  $('domain-classification-modal').classList.remove('open');
  if (domainDiscoveryTimer) clearTimeout(domainDiscoveryTimer);
  domainDiscoveryTimer = null;
  if (domainSuggestionSearchTimer) clearTimeout(domainSuggestionSearchTimer);
  domainSuggestionSearchTimer = null;
}

function setDomainModalTab(tab) {
  for (const name of ['suggestions', 'catalog', 'history']) {
    const selected = name === tab;
    $(`domain-tab-${name}`).setAttribute('aria-selected', String(selected));
    $(`domain-tab-${name}`).tabIndex = selected ? 0 : -1;
    $(`domain-pane-${name}`).hidden = !selected;
  }
  $('domain-classification-modal').querySelector('.domain-modal-content').scrollTop = 0;
  if (tab === 'history' && !domainReclassPreview) previewDomainReclassification();
}

function handleDomainModalTabKey(event) {
  const names = ['suggestions', 'catalog', 'history'];
  const index = names.findIndex(name => $(`domain-tab-${name}`) === document.activeElement);
  if (index < 0 || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  event.preventDefault();
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? names.length - 1
    : (index + (event.key === 'ArrowRight' ? 1 : -1) + names.length) % names.length;
  setDomainModalTab(names[next]);
  $(`domain-tab-${names[next]}`).focus();
}

async function loadDomainDiscoveryStatus() {
  try {
    const status = await apiFetch('/api/domains/discovery-status');
    $('domain-discovery-status').textContent = status.queued
      ? `正在分析已有文章：已处理 ${status.processed}/${status.total} 篇，${status.pending_suggestions} 项新分类建议待确认`
      : `已分析 ${status.total} 篇文章，${status.pending_suggestions} 项新分类建议待确认`;
    if (domainDiscoveryTimer) clearTimeout(domainDiscoveryTimer);
    domainDiscoveryTimer = null;
    if (status.queued && $('domain-classification-modal').classList.contains('open') && (typeof directoryState === 'undefined' || directoryState.managerTab === 'domain')) {
      domainDiscoveryTimer = setTimeout(async () => {
        if (!$('domain-classification-modal').classList.contains('open')) return;
        await loadDomainSuggestions();
        await loadDomainDiscoveryStatus();
      }, 3000);
    }
  } catch (error) { $('domain-discovery-status').textContent = '分析进度暂时无法读取'; }
}

async function refreshDomainSuggestions() {
  await Promise.allSettled([loadDomainSuggestions(), loadDomainDiscoveryStatus(), loadDomains()]);
  renderDomainChildOrder();
}

async function restartDomainDiscovery() {
  try {
    await apiFetch('/api/domains/discover', {method:'POST'});
    await refreshDomainSuggestions();
    domainReclassAfterId = 0;
    domainReclassPreview = null;
    await previewDomainReclassification();
    showToast('已开始重新分析全部文章，后台将自动更新分类');
  } catch (error) { showToast(error.message || '重新分析失败', 'error'); }
}

function openLegacyTagOrderEditor() {
  closeDomainClassificationModal();
  _tagEditorTab = 'customLib';
  openTagListEditorModal();
}

function renderDomainChildOrder() {
  const host = $('domain-child-order');
  if (!host) return;
  const roots = _domainsEditorCache || [];
  const childCount = roots.reduce((count, root) => count + (root.children || []).length, 0);
  $('domain-approved-count').textContent = `${roots.length} 个专业领域 · ${childCount} 个已确认子分类`;
  if (domainOrderOpenRootId === null && roots.length) domainOrderOpenRootId = roots[0].id;
  host.innerHTML = roots.map(root => {
    const children = root.children || [];
    const expanded = root.id === domainOrderOpenRootId;
    return `<div class="domain-order-group"><button type="button" class="domain-order-heading" aria-expanded="${expanded}" onclick="setDomainOrderOpenRoot(${Number(root.id)})"><span>${escapeHtml(root.domain)}</span><small>${children.length} 个子分类</small><span class="domain-order-chevron" aria-hidden="true">⌄</span></button>${expanded ? `<div class="domain-order-items">${children.length ? children.map((child, index) => `<div class="domain-order-row"><span>${escapeHtml(child.name)} <small>${Number(child.count) || 0} 篇文章</small></span><div class="domain-order-actions"><button type="button" aria-label="${escapeAttr(child.name)}上移" onclick="moveDomainChild(${Number(root.id)},${index},-1)" ${index===0?'disabled':''}>↑</button><button type="button" aria-label="${escapeAttr(child.name)}下移" onclick="moveDomainChild(${Number(root.id)},${index},1)" ${index===children.length-1?'disabled':''}>↓</button><button type="button" class="domain-order-delete" aria-label="删除${escapeAttr(child.name)}" onclick="openDeleteDomainChildModal(${Number(child.id)})">删除</button></div></div>`).join('') : '<p class="domain-classification-help">暂无已确认子分类</p>'}</div>` : ''}</div>`;
  }).join('');
}

function setDomainOrderOpenRoot(id) {
  domainOrderOpenRootId = domainOrderOpenRootId === id ? -1 : id;
  renderDomainChildOrder();
}

async function moveDomainChild(parentId, index, direction) {
  const root = (_domainsEditorCache || []).find(item => item.id === parentId);
  if (!root?.children?.length) return;
  const ids = root.children.map(child => child.id);
  const target = index + direction;
  if (target < 0 || target >= ids.length) return;
  [ids[index], ids[target]] = [ids[target], ids[index]];
  try {
    await apiFetch('/api/domains/categories/reorder', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({parent_id:parentId,ids})});
    await loadDomains();
    renderDomainChildOrder();
  } catch (error) { showToast(error.message || '排序失败', 'error'); }
}

function openDeleteDomainChildModal(id) {
  const child = (_domainsEditorCache || []).flatMap(root => root.children || []).find(item => item.id === id);
  if (!child) return;
  _facetDeleteOp = {kind:'subcategory', id};
  $('facet-delete-title').textContent = '删除二级子分类';
  $('facet-delete-warning').textContent = `确定删除「${child.name}」？${Number(child.count) || 0} 篇文章将取消此分类，文章本身不会删除。删除后不会自动重新建议该分类。`;
  $('facet-delete-modal').style.display = 'flex';
}

async function deleteDomainChild(id) {
  try {
    await apiFetch(`/api/domains/categories/${id}`, {method:'DELETE'});
    const selected = state.subcategoryId === id;
    if (selected) {
      state.subcategoryId = null;
      state.page = 1;
      $('page-title').textContent = state.domain || '全部知识';
    }
    _domainsEditorCache = (_domainsEditorCache || []).map(root => ({...root, children: (root.children || []).filter(child => child.id !== id)}));
    writeNavDirectoryCache(DOMAINS_OFFLINE_CACHE_KEY, _domainsEditorCache);
    renderDomains(_domainsEditorCache);
    await loadDomains();
    renderDomainChildOrder();
    if (selected) loadArticles();
    showToast('子分类已删除，文章已保留');
  } catch (error) { showToast(error.message || '删除失败', 'error'); }
}

function renderDomainModalParents() {
  const roots = _domainsEditorCache || [];
  $('domain-classification-parents').innerHTML = `<button type="button" class="domain-parent-chip ${domainModalParentId===null?'active':''}" onclick="domainModalParentId=null;renderDomainModalParents()">一级领域</button>` +
    roots.map(root => `<button type="button" class="domain-parent-chip ${domainModalParentId===root.id?'active':''}" onclick="domainModalParentId=${Number(root.id)};renderDomainModalParents()">${escapeHtml(root.domain)}下的子分类</button>`).join('');
}

async function createDomainCategoryFromModal() {
  const name = $('domain-category-name').value.trim();
  const keywords = $('domain-category-keywords').value.split(/[,，、]/).map(x => x.trim()).filter(Boolean);
  try {
    const node = await apiFetch('/api/domains/categories', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name,parent_id:domainModalParentId,keywords})});
    cacheCreatedDomainNode(node);
    $('domain-category-name').value = '';
    $('domain-category-keywords').value = '';
    await loadDomains();
    renderDomainModalParents();
    renderDomainChildOrder();
    showToast('分类已新增');
  } catch (error) { showToast(error.message || '新增失败', 'error'); }
}

async function loadDomainSuggestions() {
  domainSuggestionRequestId++;
  const requestId = domainSuggestionRequestId;
  domainSuggestionOffset = 0;
  domainSuggestionTotal = 0;
  domainSuggestionLoading = false;
  const host = $('domain-classification-suggestions');
  host.innerHTML = '<div class="domain-review-empty">正在读取建议…</div>';
  $('domain-suggestions-more').hidden = true;
  await fetchDomainSuggestionPage(requestId, true);
}

function setDomainSuggestionFilter(filter) {
  domainSuggestionFilter = filter;
  document.querySelectorAll('.domain-review-filters button').forEach(button => button.classList.toggle('active', button.dataset.filter === filter));
  loadDomainSuggestions();
}

function scheduleDomainSuggestionSearch() {
  if (domainSuggestionSearchTimer) clearTimeout(domainSuggestionSearchTimer);
  domainSuggestionSearchTimer = setTimeout(() => loadDomainSuggestions(), 220);
}

async function loadMoreDomainSuggestions() {
  if (domainSuggestionLoading || domainSuggestionOffset >= domainSuggestionTotal) return;
  await fetchDomainSuggestionPage(domainSuggestionRequestId, false);
}

async function fetchDomainSuggestionPage(requestId, reset) {
  if (domainSuggestionLoading && !reset) return;
  domainSuggestionLoading = true;
  const host = $('domain-classification-suggestions');
  const query = new URLSearchParams({q:$('domain-suggestion-search').value.trim(),filter:domainSuggestionFilter,offset:String(domainSuggestionOffset),limit:'20'});
  try {
    const page = await apiFetch(`/api/domains/suggestions/page?${query}`);
    if (requestId !== domainSuggestionRequestId) return;
    domainSuggestionTotal = page.total;
    domainSuggestionOffset += page.items.length;
    const cards = page.items.map(row => `<article class="domain-suggestion-row"><div class="domain-suggestion-main"><div class="domain-suggestion-top"><strong>${escapeHtml(row.name)}</strong><span class="domain-support-badge">${Number(row.support_count)||1} 篇涉及</span></div><div class="domain-suggestion-parent">${escapeHtml(row.parent_name ? row.parent_name + ' / 二级分类' : '新专业领域')}</div><p>示例：${escapeHtml(row.article_title || '已入库文章')}</p></div><div class="domain-suggestion-actions"><button type="button" class="domain-accept" onclick="reviewDomainSuggestion(${Number(row.id)},'approve')">采纳</button><button type="button" class="btn-secondary" onclick="reviewDomainSuggestion(${Number(row.id)},'dismiss')">忽略</button></div></article>`).join('');
    if (reset) host.innerHTML = cards || '<div class="domain-review-empty">当前筛选下没有待确认建议</div>';
    else host.insertAdjacentHTML('beforeend', cards);
    $('domain-suggestion-result-count').textContent = `显示 ${domainSuggestionOffset} / ${page.total} 项建议`;
    $('domain-suggestions-more').hidden = !page.has_more;
  } catch (error) {
    if (requestId === domainSuggestionRequestId) host.innerHTML = '<div class="domain-review-empty">建议暂时无法加载，请稍后刷新</div>';
  } finally { if (requestId === domainSuggestionRequestId) domainSuggestionLoading = false; }
}

async function reviewDomainSuggestion(id, action) {
  try {
    const node = await apiFetch(`/api/domains/suggestions/${id}/${action}`, {method:'POST'});
    if (action === 'approve') cacheCreatedDomainNode(node);
    await Promise.all([loadDomains(),loadDomainSuggestions()]);
    renderDomainModalParents();
    renderDomainChildOrder();
    await loadDomainDiscoveryStatus();
  } catch (error) { showToast(error.message || '处理失败','error'); }
}

async function previewDomainReclassification(nextBatch = false) {
  if (domainReclassLoading) return;
  domainReclassLoading = true;
  $('domain-reclass-apply').disabled = true;
  $('domain-reclass-preview').innerHTML = '<p class="domain-classification-help">正在检查分类差异…</p>';
  try {
    const afterId = nextBatch && domainReclassPreview?.next_after_id ? domainReclassPreview.next_after_id : domainReclassAfterId;
    const data = await apiFetch(`/api/domains/reclassify/preview?after_id=${afterId}&limit=50`);
    domainReclassAfterId = afterId;
    domainReclassPreview = data;
    const changes = data.items.filter(item => item.has_changes);
    const applyButton = $('domain-reclass-apply');
    applyButton.disabled = !changes.length;
    applyButton.textContent = changes.length ? `确认更新 ${changes.length} 篇的分类` : '确认更新分类';
    $('domain-reclass-preview').innerHTML = data.items.length
      ? `<p class="domain-classification-help">本批检查 ${data.items.length} 篇，${changes.length} 篇分类有变化，${data.items.length - changes.length} 篇分类一致。</p>`
        + (changes.length ? changes.map(item => {
          const details = [
            item.add.length ? '新增领域：' + item.add.join('、') : '',
            item.remove.length ? '移除领域：' + item.remove.join('、') : '',
            item.subcategory_add.length ? '新增子分类：' + item.subcategory_add.join('、') : '',
            item.subcategory_remove.length ? '移除子分类：' + item.subcategory_remove.join('、') : '',
          ].filter(Boolean).map(escapeHtml).join(' · ');
          return `<div class="domain-reclass-row"><strong>${escapeHtml(item.title)}</strong><small>${details}${item.needs_ai ? ' · 应用后 AI 可能进一步调整' : ''}</small></div>`;
        }).join('') : '<div class="domain-review-empty">本批分类与当前规则结果一致，无需更新。可以继续检查下一批。</div>')
      : '<div class="domain-review-empty">已检查到最后一批，没有更多文章。</div>';
  } catch (error) {
    $('domain-reclass-preview').innerHTML = '<div class="domain-review-empty">分类差异暂时无法读取，请点击检查下一批重试。</div>';
    showToast(error.message || '预览失败','error');
  } finally { domainReclassLoading = false; }
}

async function applyDomainReclassification() {
  if (!domainReclassPreview?.items?.length) return;
  try {
    const data = await apiFetch('/api/domains/reclassify/apply', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({after_id:domainReclassAfterId,limit:50})});
    domainReclassAfterId = data.next_after_id || domainReclassAfterId;
    domainReclassPreview = null;
    $('domain-reclass-apply').disabled = true;
    await Promise.all([loadDomains(),loadArticles()]);
    showToast(`已更新 ${data.processed} 篇文章的分类`);
    await previewDomainReclassification();
  } catch (error) { showToast(error.message || '整理失败','error'); }
}

function renderAuthors(authors) {
    // 从localStorage读取自定义顺序
    const customOrder = _readFacetOrder('authorOrder');
    
    // 按自定义顺序排序
    let sortedAuthors = [...authors];
    if (customOrder.length > 0) {
      sortedAuthors.sort((a, b) => {
        const indexA = customOrder.indexOf(a.author);
        const indexB = customOrder.indexOf(b.author);
        if (indexA !== -1 && indexB !== -1) return indexA - indexB;
        if (indexA !== -1) return -1;
        if (indexB !== -1) return 1;
        return 0;
      });
    }
    
    const container = $('author-list');
    if (!container) return;
    if (sortedAuthors.length === 0) {
      container.innerHTML = '<div style="padding:8px 10px;font-size:12px;color:rgba(255,255,255,.3)">离线且暂无作者缓存</div>';
      return;
    }
    const authorAiSvg = `<svg width="12" height="12" viewBox="0 0 16 16" fill="none"><path d="M13 1H3a1 1 0 00-1 1v8a1 1 0 001 1h2v3l3-3h5a1 1 0 001-1V2a1 1 0 00-1-1z" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/><path d="M5 6h6M5 9h4" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/></svg>`;
    container.innerHTML = sortedAuthors.map(a => `
      <div class="domain-item ${state.author === a.author ? 'active' : ''}"
           data-author="${escapeHtml(a.author)}"
           onclick='selectAuthor(${JSON.stringify(a.author)})'>
        <span style="flex:1;overflow:hidden;text-overflow:ellipsis">${SIDEBAR_ICONS.user} ${escapeHtml(a.author)}</span>
        <span class="domain-count">${a.count}</span>
        <button class="domain-ask-btn" title="AI增强（${escapeHtml(a.author)}）"
                onclick="event.stopPropagation(); openAuthorAskPanel(this.closest('.domain-item').dataset.author)"
                >${authorAiSvg}</button>
      </div>
    `).join('');
}

let authorsDirectoryRequestVersion = 0;
async function loadAuthors(offlineOnly = false) {
  const version = ++authorsDirectoryRequestVersion;
  let authors = [];
  try {
    if (offlineOnly) throw new Error('offline');
    authors = await apiFetch('/api/authors');
    if (version !== authorsDirectoryRequestVersion) return;
    writeNavDirectoryCache(AUTHORS_OFFLINE_CACHE_KEY, authors);
  } catch (e) {
    if (version !== authorsDirectoryRequestVersion) return;
    authors = readNavDirectoryCache(AUTHORS_OFFLINE_CACHE_KEY);
  }
  _authorsEditorCache = authors;
  renderAuthors(authors);
}
