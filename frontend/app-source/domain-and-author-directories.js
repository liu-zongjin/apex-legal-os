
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
  resumeSavedDomainView();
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
let domainMergeReview = null;
let domainReclassPreview = null;
let domainDiscoveryTimer = null;
let domainDiscoveryStatus = null;
let domainStatusRequestId = 0;
let domainSuggestionFilter = 'all';
let domainSuggestionOffset = 0;
let domainSuggestionSearchTimer = null;
let domainSuggestionRequestId = 0;
let domainArticlePreview = null;
let domainOrderOpenRootId = null;
let domainScan = null;

async function openDomainClassificationModal() {
  $('domain-classification-modal').classList.add('open');
  setDomainModalTab('suggestions');
  await loadDomains();
  renderDomainModalParents();
  renderDomainChildOrder();
}

function suspendDomainReview() {
  if (domainArticlePreview) closeDomainArticlePreview(false);
  if (domainMergeReview) {
    domainMergeReview = null;
    renderDomainRules(_domainsEditorCache || []);
  }
  clearTimeout(domainDiscoveryTimer);
  clearTimeout(domainSuggestionSearchTimer);
  domainSuggestionRequestId++;
  domainStatusRequestId++;
  domainScan = null;
  domainReclassPreview = null;
}

function closeDomainClassificationModal() {
  $('domain-classification-modal').classList.remove('open');
  suspendDomainReview();
  domainDiscoveryStatus = null;
}

function setDomainModalTab(tab, activate = true) {
  if (domainArticlePreview && !$('domain-pane-' + tab).hidden) return closeDomainArticlePreview();
  if (activate && !$('domain-pane-' + tab).hidden && (domainScan || domainReclassPreview)) return;
  suspendDomainReview();
  for (const name of ['suggestions', 'catalog', 'history']) {
    const selected = name === tab;
    $(`domain-tab-${name}`).setAttribute('aria-selected', String(selected));
    $(`domain-tab-${name}`).tabIndex = selected ? 0 : -1;
    $(`domain-pane-${name}`).hidden = !selected;
  }
  $('directory-manager-domain').scrollTop = 0;
  if (!activate) return;
  if (tab === 'suggestions') {
    resetDomainSuggestionFilters();
    refreshDomainSuggestions();
  } else {
    if (tab === 'history') renderDomainReclassStart();
    loadDomainDiscoveryStatus();
  }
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

function domainManagerVisible() {
  return $('domain-classification-modal').classList.contains('open') && !$('directory-manager-domain').hidden && !document.hidden;
}

function setDomainSuggestionCount(count) {
  const badge = $('domain-suggestion-badge');
  badge.hidden = !count;
  badge.textContent = count > 99 ? '99+' : String(count || '');
}

async function loadDomainDiscoveryStatus(poll = false) {
  clearTimeout(domainDiscoveryTimer);
  const generation = ++domainStatusRequestId;
  try {
    const status = await apiFetch('/api/domains/discovery-status');
    if (generation !== domainStatusRequestId) return;
    const previous = domainDiscoveryStatus;
    domainDiscoveryStatus = status;
    $('domain-discovery-status').textContent = status.queued
      ? `正在自动归类 · 还剩 ${status.queued} 篇` : `${status.total} 篇文章`;
    setDomainSuggestionCount(status.pending_suggestions);
    if (!domainManagerVisible()) return;
    if (!domainScan && !$('domain-pane-history').hidden && $('domain-reclass-start-view') &&
        (!status.total || Boolean(previous?.queued) !== Boolean(status.queued))) {
      renderDomainReclassStart();
    }
    if (status.queued) {
      domainDiscoveryTimer = setTimeout(() => {
        if (domainManagerVisible()) loadDomainDiscoveryStatus(true);
      }, 3000);
    }
    if (previous?.queued && !status.queued) {
      await loadDomains();
      if (generation !== domainStatusRequestId) return;
      renderDomainChildOrder();
    }
    if (poll && !domainScan && !domainArticlePreview && !document.querySelector('.domain-support-badge[aria-expanded="true"]') &&
        !$('domain-pane-suggestions').hidden && !$('domain-suggestion-search').value &&
        !domainSuggestionOffset && (previous.pending_suggestions !== status.pending_suggestions || !status.queued)) {
      loadDomainSuggestions(domainSuggestionOffset);
    }
  } catch (error) {
    if (generation !== domainStatusRequestId) return;
    domainDiscoveryStatus = null;
    $('domain-discovery-status').textContent = '暂时无法读取分析进度';
    setDomainSuggestionCount(0);
  }
}

async function restartDomainDiscovery() {
  const confirmed = await confirmArticleTrashAction('自动归类全部文章？',
    '这会重算有正文的文章，未重新匹配的自动分类可能被移除。手动选择和排除的分类会保留。调用 AI 可能产生费用。', '开始自动归类');
  if (!confirmed) return;
  try {
    const result = await apiFetch('/api/domains/discover', {method:'POST'});
    showToast(result.queued ? `已安排 ${result.queued} 篇文章自动归类` : '暂无可自动归类的文章');
    await loadDomainDiscoveryStatus();
  } catch (error) { showToast(error.message || '启动自动归类失败', 'error'); }
}

function openLegacyTagOrderEditor() {
  closeDomainClassificationModal();
  _tagEditorTab = 'customLib';
  openTagListEditorModal();
}


function renderDomainRules(roots) {
  const rules = $('domain-rule-groups');
  const duplicates = $('domain-duplicates');
  if (!rules || !duplicates) return;
  const opened = new Set(Array.from(rules.querySelectorAll('details[open]'), node => node.dataset.id));
  const words = terms => escapeHtml(terms?.join('、') || '暂无识别词');
  rules.innerHTML = roots.map(root => `<details data-id="${Number(root.id)}"${opened.has(String(root.id)) ? ' open' : ''}>
    <summary>${escapeHtml(root.domain)}</summary>
    <dl><dt>领域识别词</dt><dd>${words(root.rule_terms)}</dd>
      ${(root.children || []).map(child => `<dt>${escapeHtml(child.name)}</dt><dd>${child.merge_target
        ? `自动归入「${escapeHtml(child.merge_target.domain)} › ${escapeHtml(child.merge_target.name)}」`
        : words(child.rule_terms)}</dd>`).join('')}</dl>
  </details>`).join('');
  // Directory and classification status requests can finish in the middle of a review.
  if (domainMergeReview) return;
  duplicates.innerHTML = roots.flatMap(root => (root.children || []).filter(child => child.merge_target)
    .map(child => `<div class="domain-review-option">
      <div><strong>重复分类 · ${escapeHtml(child.name)}</strong>
        <p>建议将「${escapeHtml(root.domain)}」下的 ${Number(child.count)} 篇合并到「${escapeHtml(child.merge_target.domain)} › ${escapeHtml(child.merge_target.name)}」。</p>
      </div><button type="button" class="directory-tool" data-source="${Number(child.id)}">核对合并</button>
    </div>`)).join('');
  duplicates.hidden = !duplicates.children.length;
  for (const button of duplicates.querySelectorAll('[data-source]')) {
    button.onclick = () => previewDomainMerge(button, Number(button.dataset.source));
  }
}

async function previewDomainMerge(button, sourceId, offset = 0, expectedKey = null) {
  const host = $('domain-duplicates');
  const review = domainMergeReview = {sourceId};
  button.disabled = true;
  try {
    const plan = await apiFetch(`/api/domains/categories/merge-preview?source_id=${sourceId}&offset=${offset}&limit=20`);
    if (domainMergeReview !== review || !button.isConnected || !domainManagerVisible() || $('domain-pane-catalog').hidden) return;
    if (expectedKey && expectedKey !== plan.review_key) {
      throw new Error('目录或文章归属已变化，请从第一页重新核对。');
    }
    const path = `${plan.target_domain} › ${plan.target_name}`;
    const more = offset || plan.has_more;
    host.innerHTML = `<section class="domain-merge">
      <div class="domain-review-heading"><div>
        <strong tabindex="-1">合并「${escapeHtml(plan.source_name)}」</strong>
        <p>从「${escapeHtml(plan.source_domain)}」转入「${escapeHtml(path)}」</p>
      </div><button type="button" class="directory-tool" data-cancel>取消</button></div>
      <div class="domain-merge-summary">${plan.conflicts
        ? `${plan.conflicts} 篇归属冲突，请先检查这些文章的分类或排除记录。`
        : `合并后共 ${plan.total} 篇 · ${plan.incoming} 篇转入 · ${plan.overlap} 篇重合`}</div>
      ${plan.original_count ? `<div class="domain-evidence-head">其中 ${plan.original_count} 篇来自「${escapeHtml(plan.source_domain)}」下的原建议。</div>` : ''}
      <ol class="domain-evidence-list" start="${offset + 1}">${plan.items.map(item =>
        `<li><div>${domainArticleLink(item)}<small>${item.original ? '原建议 · ' : ''}${escapeHtml(item.status)}</small></div></li>`).join('')}</ol>
      ${more ? `<div class="domain-evidence-pages">
        <button type="button" class="directory-tool" data-prev ${offset ? '' : 'disabled'}>上一页</button>
        <span>${offset + 1}–${offset + plan.items.length} / ${plan.total}</span>
        <button type="button" class="directory-tool" data-next ${plan.has_more ? '' : 'disabled'}>下一页</button></div>` : ''}
      <div class="domain-merge-footer"><span>保留原领域和手动选择。仅移除重复的目录入口。</span>
        <button type="button" class="btn-primary" data-merge ${plan.conflicts ? 'disabled' : ''}>确认合并…</button></div>
    </section>`;
    host.querySelector('[data-cancel]').onclick = () => {
      domainMergeReview = null;
      renderDomainRules(_domainsEditorCache);
      host.querySelector(`[data-source="${sourceId}"]`)?.focus();
    };
    if (more) {
      host.querySelector('[data-prev]').onclick = event => previewDomainMerge(event.currentTarget, sourceId, offset - 20, plan.review_key);
      host.querySelector('[data-next]').onclick = event => previewDomainMerge(event.currentTarget, sourceId, offset + 20, plan.review_key);
    }
    const merge = host.querySelector('[data-merge]');
    merge.onclick = () => confirmDomainMerge(merge, plan, path);
    $('directory-manager-domain').scrollTop = 0;
    host.querySelector('strong').focus({preventScroll:true});
  } catch (error) {
    if (domainMergeReview !== review) return;
    domainMergeReview = null;
    renderDomainRules(_domainsEditorCache || []);
    showToast(error.message || '暂时无法核对分类，请重试', 'error');
  } finally {
    button.disabled = false;
  }
}

async function confirmDomainMerge(button, plan, path) {
  const confirmed = await confirmArticleTrashAction(`合并到「${path}」？`,
    `将移除「${plan.source_domain} › ${plan.source_name}」入口，合并后共 ${plan.total} 篇。文章和原有领域都会保留。`, '确认合并');
  if (!confirmed || !button.isConnected || !domainManagerVisible() || $('domain-pane-catalog').hidden) return;
  return applyDomainMerge(button, plan, path);
}

async function applyDomainMerge(button, plan, path) {
  const {source_id, target_id, review_key} = plan;
  const review = domainMergeReview;
  button.disabled = true;
  try {
    const result = await apiFetch('/api/domains/categories/merge', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({source_id, target_id, review_key})
    });
    if (domainMergeReview === review) domainMergeReview = null;
    cacheMergedDomainNode(plan, result);
    if (state.subcategoryId === source_id) {
      state.domain = result.domain;
      state.subcategoryId = result.id;
      state.page = 1;
      $('page-title').textContent = `${result.domain} · ${result.name}`;
    }
    showToast(`已合并到「${path}」，共 ${result.count} 篇`);
  } catch (error) {
    if (domainMergeReview === review) domainMergeReview = null;
    showToast(error.message || '合并失败，请重新核对', 'error');
    await loadDomains();
    renderDomainChildOrder();
    return;
  }
  await loadDomains();
  renderDomainChildOrder();
  await Promise.allSettled([loadArticles(), domainManagerVisible() && loadDomainDiscoveryStatus()]);
}

function renderDomainChildOrder() {
  const host = $('domain-child-order');
  if (!host) return;
  const roots = _domainsEditorCache || [];
  renderDomainRules(roots);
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
    await loadDomainDiscoveryStatus();
    showToast('分类已新增，可在「重新分类」中为旧文章补充分类');
  } catch (error) { showToast(error.message || '新增失败', 'error'); }
}

// Both review screens share one local, cancellable pass over the library.
// Leaving a screen stops before the next batch. A late response never replaces a newer view.
function domainReviewIntro(icon, heading, detail, actions = '', note = '') {
  const paths = {
    suggestions: '<path d="M21 13V9a2 2 0 0 0-2-2h-7L9.5 4.5H5a2 2 0 0 0-2 2v11a2 2 0 0 0 2 2h8M3 10h18"/><path d="M18.5 14v7M15 17.5h7"/>',
    history: '<path d="M4 8h16l-4-4m4 12H4l4 4"/>',
    done: '<path d="m5 12 4.5 4.5L19 7"/>',
    search: '<circle cx="10.5" cy="10.5" r="6"/><path d="m15 15 5 5"/>',
    retry: '<path d="M5 11a7 7 0 1 1 1 5M5 5v6h6"/>',
    empty: '<path d="M12 5v14M5 12h14"/>'
  };
  return `<div class="domain-review-intro">
    <div class="domain-review-symbol" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round">${paths[icon]}</svg>
    </div>
    <h3 tabindex="-1">${escapeHtml(heading)}</h3><p>${escapeHtml(detail)}</p>
    ${actions ? `<div class="domain-intro-actions">${actions}</div>` : ''}
    ${note ? `<small>${escapeHtml(note)}</small>` : ''}
  </div>`;
}

async function openDomainManualCategory(button) {
  const name = $('domain-category-name');
  const keywords = $('domain-category-keywords');
  if (button) {
    const topic = button.dataset.topic;
    if ((name.value || keywords.value) && !await confirmArticleTrashAction('替换未保存的分类？',
        `将用「${topic}」替换当前填写的名称和识别词。你可以继续编辑，点击新增后才会保存。`, '替换')) return;
    domainModalParentId = Number(button.dataset.parent) || null;
    name.value = topic;
    keywords.value = topic;
    renderDomainModalParents();
  }
  setDomainModalTab('catalog');
  $('domain-pane-catalog').querySelector('.domain-manual-category').open = true;
  $('domain-classification-parents').querySelector('.active')?.scrollIntoView({block:'nearest'});
  name.focus();
}

function domainLibraryEmpty() {
  return domainReviewIntro('empty', '知识库还没有文章', '先导入网页或文档，Stella 会根据文章内容识别主题。',
    '<button type="button" class="btn-primary" onclick="closeDomainClassificationModal();openSubmitModal()">添加知识</button>');
}

function domainSuggestionEmpty(scanned) {
  if (domainSuggestionFilter === 'single') {
    return $('domain-suggestion-search').value.trim()
      ? domainReviewIntro('search', '没有匹配的单篇主题', '换个关键词，或清除搜索条件。',
          '<button type="button" class="directory-tool" onclick="clearDomainTopicSearch()">清除搜索</button>')
      : domainReviewIntro('done', '暂无单篇主题', '新文章入库后，会自动分析文章主题。');
  }
  if (domainSuggestionFilter !== 'all' || $('domain-suggestion-search').value.trim()) {
    return domainReviewIntro('search', '没有符合条件的建议', '换个关键词，或清除搜索和筛选条件。',
      '<button type="button" class="directory-tool" id="domain-review-reset" onclick="resetDomainSuggestionFilters();loadDomainSuggestions()">清除筛选</button>');
  }
  const status = domainDiscoveryStatus;
  if (status?.total === 0) return domainLibraryEmpty();
  const singles = status?.single_suggestions;
  const reason = '至少 2 篇文章涉及同一个新主题时，Stella 会建议新增领域或子分类。';
  const title = scanned ? `已检查 ${scanned} 篇，暂未发现新建议`
    : status?.queued ? '正在分析文章' : '暂无待确认的建议';
  return domainReviewIntro('suggestions', title, reason,
    `<button type="button" class="btn-primary" id="domain-find-suggestions" onclick="findDomainSuggestions()">${scanned ? '再次查找' : '查找新建议'}</button>
     <button type="button" class="directory-tool" onclick="openDomainManualCategory()">手动新建分类</button>`,
    '在本机比对文章主题，不会更改已有分类。') + (singles ? `
    <div class="domain-review-option">
      <div><strong>${Number(singles)} 个单篇主题</strong><p>每个主题仅有 1 篇文章支持，可以先查看，再手动新建分类。</p></div>
      <button type="button" class="directory-tool" onclick="toggleSingleDomainTopics()">查看单篇主题</button>
    </div>` : '');
}

function domainArticleLink(article) {
  const title = article.title || '无标题文章';
  return `<button type="button" class="domain-article-link" title="${escapeAttr(title)}"
    onclick="previewDomainArticle(this,${Number(article.id)})">${escapeHtml(title)}</button>`;
}

async function previewDomainArticle(button, id) {
  const host = $('domain-article-preview');
  const panel = $('directory-manager-domain');
  const preview = {button, scroll:panel.scrollTop};
  domainArticlePreview = preview;
  host.hidden = false;
  host.innerHTML = `<div class="domain-preview-nav"><button type="button" class="directory-tool"
    onclick="closeDomainArticlePreview()">‹ 返回列表</button><span>文章预览</span></div>
    <div class="domain-preview-content" role="status">正在读取文章…</div>`;
  panel.scrollTop = 0;
  host.querySelector('button').focus({preventScroll:true});
  const content = host.querySelector('.domain-preview-content');
  try {
    const article = await apiFetch('/api/articles/' + id);
    if (domainArticlePreview !== preview) return;
    content.innerHTML = `<h3>${escapeHtml(article.title || '无标题文章')}</h3><div class="tab-article-body-text"></div>`;
    content.removeAttribute('role');
    content.lastElementChild.append(renderStoredArticleBody(article).fragment);
  } catch (error) {
    if (domainArticlePreview !== preview) return;
    content.textContent = error.status === 404 ? '文章已不存在，请返回列表刷新。' : '暂时无法读取文章，请返回后重试。';
  }
}

function closeDomainArticlePreview(restore = true) {
  const preview = domainArticlePreview;
  domainArticlePreview = null;
  const host = $('domain-article-preview');
  host.hidden = true;
  host.replaceChildren();
  if (!preview || !restore) return;
  $('directory-manager-domain').scrollTop = preview.scroll;
  preview.button.focus({preventScroll:true});
}

async function showDomainEvidence(button, id, offset = 0) {
  const card = button.closest('.domain-suggestion-row');
  const toggle = card.querySelector('.domain-support-badge');
  const host = card.querySelector('.domain-evidence');
  const requestId = domainSuggestionRequestId;
  const collapse = button === toggle && !host.hidden;
  toggle.setAttribute('aria-expanded', String(!collapse));
  toggle.textContent = collapse ? toggle.dataset.caption : '收起列表';
  host.hidden = collapse;
  host.replaceChildren();
  if (collapse) return;
  const loading = document.createElement('span');
  loading.setAttribute('role', 'status');
  loading.textContent = '正在读取相关文章…';
  host.append(loading);
  if (button !== toggle) toggle.focus({preventScroll:true});
  try {
    const page = await apiFetch(`/api/domains/suggestions/${id}/articles?offset=${offset}&limit=20`);
    if (!loading.isConnected || requestId !== domainSuggestionRequestId) return;
    if (card.dataset.reviewKey && page.review_key !== card.dataset.reviewKey) {
      showToast('相关文章已变化，建议列表已刷新，请重新核对。', 'warning');
      return loadDomainSuggestions(domainSuggestionOffset, true);
    }
    if (offset && !page.items.length) return showDomainEvidence(loading, id);
    const total = Number(page.total);
    toggle.dataset.caption = domainEvidenceCaption(total);
    const commonPath = page.items[0]?.existing_paths?.join('、');
    const shared = total === page.items.length && commonPath && page.items.every(row => row.existing_paths?.join('、') === commonPath);
    const rows = page.items.map(article => {
      const path = !shared && article.existing_paths?.length ? '已归入 ' + article.existing_paths.join('、') : '';
      return `<li><div>${domainArticleLink(article)}<small>${escapeHtml(article.match_source)}</small></div>
        ${path ? `<small>${escapeHtml(path)}</small>` : ''}</li>`;
    }).join('');
    host.innerHTML = `<div class="domain-evidence-head" tabindex="-1">${shared ? `这 ${total} 篇均已归入 ${escapeHtml(commonPath)}` : `共 ${total} 篇相关文章`} · 点击标题预览</div>
      <ol class="domain-evidence-list" start="${offset + 1}">${rows}</ol>
      ${offset || page.has_more ? `<div class="domain-evidence-pages">
        <button type="button" class="directory-tool" onclick="showDomainEvidence(this,${id},${offset-20})" ${offset ? '' : 'disabled'}>上一页</button>
        <span>${offset+1}–${offset+page.items.length} / ${total}</span>
        <button type="button" class="directory-tool" onclick="showDomainEvidence(this,${id},${offset+20})" ${page.has_more ? '' : 'disabled'}>下一页</button></div>` : ''}`;
    if (button !== toggle) host.firstElementChild.focus({preventScroll:true});
    const panel = $('directory-manager-domain');
    const bounds = panel.getBoundingClientRect();
    const rect = card.getBoundingClientRect();
    if (rect.bottom > bounds.bottom || rect.top < bounds.top) panel.scrollTop += rect.top - bounds.top - 4;
  } catch (error) {
    if (!loading.isConnected || requestId !== domainSuggestionRequestId) return;
    loading.textContent = error.status === 404 ? '建议已变化，请刷新建议。' : '暂时无法读取相关文章。';
    const retry = document.createElement('button');
    retry.className = 'directory-tool';
    retry.textContent = '重试';
    retry.onclick = () => showDomainEvidence(retry, id, offset);
    host.append(retry);
  }
}

function domainEvidenceCaption(count) {
  return count > 20 ? `查看 ${count} 篇文章` : `查看全部 ${count} 篇`;
}

function renderDomainSuggestion(row) {
  const titles = row.example_titles?.length ? row.example_titles : [row.article_title].filter(Boolean);
  const id = Number(row.id);
  const single = domainSuggestionFilter === 'single';
  const caption = domainEvidenceCaption(Number(row.support_count));
  const duplicate = row.other_parents?.length ? `「${row.other_parents.join('」「')}」下已有同名子分类` : '';
  const examples = row.example_articles?.length ? row.example_articles.map(domainArticleLink).join('')
    : titles.map(title => `<p title="${escapeAttr(title)}">${escapeHtml(title)}</p>`).join('');
  return `<article class="domain-suggestion-row" data-review-key="${escapeAttr(row.review_key || '')}">
    <div class="domain-suggestion-main">
      <div class="domain-suggestion-parent">${row.parent_name ? escapeHtml(row.parent_name) + ' · 新子分类' : '新领域'}</div>
      <div class="domain-suggestion-top"><strong>${escapeHtml(row.name)}</strong>${single ? '' : `<button type="button" class="domain-support-badge"
        data-caption="${caption}" aria-controls="domain-evidence-${id}" aria-expanded="false"
        onclick="showDomainEvidence(this,${id})">${caption}</button>`}</div>
      ${duplicate ? `<div class="domain-duplicate">${escapeHtml(duplicate)}</div>` : ''}
      <div class="domain-examples">${examples}</div>
    </div>
    <div class="domain-suggestion-actions">
      ${duplicate ? `<button type="button" class="directory-tool" onclick="setDomainModalTab('catalog')">查看目录</button>`
        : single ? `<button type="button" class="directory-tool" data-topic="${escapeAttr(row.name)}" data-parent="${Number(row.parent_id)}"
          onclick="openDomainManualCategory(this)">手动新建…</button>` : `
        <button type="button" class="directory-tool domain-accept" aria-label="采纳${escapeAttr(row.name)}"
          data-path="${escapeAttr([row.parent_name,row.name].filter(Boolean).join(' › '))}"
          onclick="reviewDomainSuggestion(${id},'approve',this)">采纳</button>
        <button type="button" class="directory-tool domain-ignore" aria-label="忽略${escapeAttr(row.name)}" onclick="reviewDomainSuggestion(${id},'dismiss')">忽略</button>`}
    </div>
    <div class="domain-evidence" id="domain-evidence-${id}" hidden></div>
  </article>`;
}

function clearDomainTopicSearch() {
  $('domain-suggestion-search').value = '';
  loadDomainSuggestions();
}

function toggleSingleDomainTopics() {
  $('domain-suggestion-search').value = '';
  setDomainSuggestionFilter(domainSuggestionFilter === 'single' ? 'all' : 'single');
}

function setDomainSuggestionFilter(filter, reload = true) {
  domainSuggestionFilter = filter;
  document.querySelectorAll('.domain-review-filters button').forEach(button =>
    button.setAttribute('aria-pressed', String(button.dataset.filter === filter)));
  if (reload) loadDomainSuggestions();
}

function resetDomainSuggestionFilters() {
  clearTimeout(domainSuggestionSearchTimer);
  $('domain-suggestion-search').value = '';
  setDomainSuggestionFilter('all', false);
}

function scheduleDomainSuggestionSearch() {
  clearTimeout(domainSuggestionSearchTimer);
  domainSuggestionRequestId++;
  domainSuggestionSearchTimer = setTimeout(() => loadDomainSuggestions(), 220);
}

function refreshDomainSuggestions(scanned = 0) {
  return loadDomainSuggestions(0, true, scanned);
}

async function loadDomainSuggestions(offset = 0, refresh = false, scanned = 0) {
  clearTimeout(domainSuggestionSearchTimer);
  const requestId = ++domainSuggestionRequestId;
  const host = $('domain-classification-suggestions');
  const toolbar = $('domain-suggestion-toolbar');
  const pages = $('domain-suggestion-pages');
  const q = $('domain-suggestion-search').value.trim();
  const single = domainSuggestionFilter === 'single';
  const filtered = q || domainSuggestionFilter !== 'all';
  const query = new URLSearchParams({q, filter:domainSuggestionFilter, offset:String(offset), limit:'20'});
  const restoreFocus = host.contains(document.activeElement) || pages.contains(document.activeElement);
  pages.hidden = true;
  host.innerHTML = '<p class="domain-review-loading" role="status">正在读取建议…</p>';
  try {
    const [page] = await Promise.all([apiFetch(`/api/domains/suggestions/page?${query}`), refresh && loadDomainDiscoveryStatus()]);
    if (requestId !== domainSuggestionRequestId) return;
    if (offset > 0 && !page.items.length) return loadDomainSuggestions(0);
    domainSuggestionOffset = offset;
    if (!filtered) setDomainSuggestionCount(page.total);
    toolbar.hidden = !page.total && !filtered;
    toolbar.querySelector('.domain-refresh').innerHTML = SIDEBAR_ICONS.refresh;
    toolbar.querySelector('.domain-review-filters').hidden = single;
    $('domain-suggestion-search').placeholder = single ? '搜索主题或所属领域' : '搜索建议或所属领域';
    $('domain-single-toggle').hidden = !single && !domainDiscoveryStatus?.single_suggestions;
    $('domain-single-toggle').textContent = single ? '返回建议' : '单篇主题';
    $('domain-suggestion-result-count').textContent = single ? `${page.total} 个单篇主题`
      : filtered ? `找到 ${page.total} 项建议` : `${page.total} 项新分类建议`;
    $('domain-suggestion-guide').textContent = single ? '仅有 1 篇文章支持，可编辑后手动新建。' : '采纳后只给所列文章添加新分类。';
    host.innerHTML = page.items.map(renderDomainSuggestion).join('') || domainSuggestionEmpty(scanned);
    pages.hidden = !offset && !page.has_more;
    $('domain-suggestions-prev').disabled = !offset;
    $('domain-suggestions-more').disabled = !page.has_more;
    $('domain-suggestion-range').textContent = `${offset + 1}–${offset + page.items.length} / ${page.total}`;
    $('directory-manager-domain').scrollTop = 0;
    if (restoreFocus) host.querySelector('button')?.focus({preventScroll:true});
  } catch (error) {
    if (requestId !== domainSuggestionRequestId) return;
    toolbar.hidden = !filtered;
    $('domain-suggestion-result-count').textContent = '读取失败';
    host.innerHTML = domainReviewIntro('retry', '暂时无法读取建议', '请检查连接后重试，已有分类不会受到影响。',
      '<button class="directory-tool" type="button" onclick="refreshDomainSuggestions()">重新加载</button>');
  }
}

async function reviewDomainSuggestion(id, action, button) {
  const options = {method:'POST'};
  if (action === 'approve') {
    const key = button.closest('.domain-suggestion-row').dataset.reviewKey;
    const detail = '只给列表中的文章添加这个分类。原有分类会保留，已排除该领域的文章会跳过。';
    if (!await confirmArticleTrashAction(`新增「${button.dataset.path}」？`, detail, '采纳并归类')) return;
    if (!button.isConnected || !domainManagerVisible() || $('domain-pane-suggestions').hidden) return;
    options.headers = {'Content-Type':'application/json'};
    options.body = JSON.stringify({review_key:key});
  }
  if (action === 'dismiss' && !await confirmArticleTrashAction('忽略这项建议？',
      '以后不会再自动推荐这个分类。你仍可以在分类目录中手动新建。', '确认忽略')) return;
  try {
    const node = await apiFetch(`/api/domains/suggestions/${id}/${action}`, options);
    if (action === 'approve') {
      cacheCreatedDomainNode(node);
      await loadDomains();
      renderDomainModalParents();
      renderDomainChildOrder();
      showToast(`已新增「${node.name}」，已归入 ${node.linked} 篇`);
      await loadArticles();
    } else showToast('已忽略这项建议');
    if (domainManagerVisible() && !$('domain-pane-suggestions').hidden) await loadDomainSuggestions(domainSuggestionOffset, true);
    else if (domainManagerVisible()) await loadDomainDiscoveryStatus();
  } catch (error) {
    showToast(error.message || '处理失败','error');
    if ([404, 409].includes(error.status) && domainManagerVisible() && !$('domain-pane-suggestions').hidden) {
      await loadDomainSuggestions(domainSuggestionOffset, true);
    }
  }
}

function renderDomainReclassStart() {
  $('domain-reclass-actions').hidden = true;
  const host = $('domain-reclass-preview');
  const status = domainDiscoveryStatus;
  if (status?.total === 0) {
    host.innerHTML = domainLibraryEmpty();
    return;
  }
  host.innerHTML = `<div id="domain-reclass-start-view">
    ${domainReviewIntro('history', '补充文章分类',
      '查找文章还可以归入哪些领域和子分类。\n勾选文章并确认后，只新增分类，已有分类全部保留。',
      '<button type="button" class="btn-primary" id="domain-reclass-start" onclick="previewDomainReclassification()">开始检查</button>',
      '仅按本地规则检查，不调用 AI。')}
    <div class="domain-review-option">
      <div><strong>哪些原分类这次没匹配上？</strong><p>查看原因和原文。默认保留，可逐项勾选移除。</p></div>
      <button type="button" class="directory-tool" onclick="previewDomainReclassification('review')">复核原分类</button>
    </div>
    <div class="domain-review-option domain-automatic">
      <div><strong>全库自动归类</strong><p>直接重算，可能移除旧的自动分类并调用 AI。</p></div>
      ${status?.queued ? '<span>正在归类</span>' : '<button type="button" class="directory-tool" onclick="restartDomainDiscovery()">自动归类…</button>'}
    </div>
  </div>`;
}

function findDomainSuggestions() {
  if (!navigator.onLine) return showToast('联网后才能查找新建议', 'error');
  resetDomainSuggestionFilters();
  domainSuggestionRequestId++;
  $('domain-suggestion-toolbar').hidden = true;
  $('domain-suggestion-pages').hidden = true;
  return runDomainScan({suggestions:true, afterId:0, checked:0});
}

function previewDomainReclassification(mode = 'supplement') {
  domainReclassPreview = null;
  return runDomainScan({mode, afterId:0, checked:0, updated:0, skipped:0});
}

function stopDomainScan() {
  const scan = domainScan;
  domainScan = null;
  if (scan?.suggestions) refreshDomainSuggestions();
  else renderDomainReclassStart();
}

async function runDomainScan(scan) {
  if (domainScan) return;
  domainScan = scan;
  const host = $(scan.suggestions ? 'domain-classification-suggestions' : 'domain-reclass-preview');
  $('domain-reclass-actions').hidden = true;
  $('directory-manager-domain').scrollTop = 0;
  host.innerHTML = domainReviewIntro('search', scan.suggestions ? '正在查找新建议' : '正在检查文章分类',
    scan.suggestions ? '仅查找相关主题，不会修改已有分类。' : '检查不会更改文章或分类。',
    '<button type="button" class="directory-tool" onclick="stopDomainScan()">停止检查</button>');
  const progress = document.createElement('p');
  progress.setAttribute('role', 'status');
  host.querySelector('.domain-intro-actions').before(progress);
  const track = document.createElement('div');
  track.className = 'domain-progress-track';
  track.setAttribute('aria-hidden', 'true');
  progress.before(track);
  host.querySelector('button').focus({preventScroll:true});
  try {
    while (domainScan === scan) {
      const total = domainDiscoveryStatus?.total;
      track.hidden = !total;
      if (total) track.style.setProperty('--checked', Math.min(100, scan.checked / total * 100) + '%');
      progress.textContent = `已检查 ${scan.checked}${total ? ' / ' + total : ''} 篇`;
      const data = scan.suggestions
        ? await apiFetch(`/api/domains/suggestions/scan?after_id=${scan.afterId}&limit=100`, {method:'POST'})
        : await apiFetch(`/api/domains/reclassify/preview?after_id=${scan.afterId}&limit=50&mode=${scan.mode}`);
      if (domainScan !== scan) return;
      if (typeof data.has_more !== 'boolean') throw new Error('请更新本地服务后再检查');
      if (data.has_more && !(data.next_after_id > scan.afterId)) throw new Error('检查进度异常，请重试');
      scan.checked += scan.suggestions ? data.scanned : data.items.length;
      if (!scan.suggestions) {
        if (data.mode !== scan.mode) throw new Error('请更新本地服务后再检查');
        const changes = data.items.filter(item => item.has_changes);
        if (changes.length) {
          if (changes.some(item => !item.review_key || (scan.mode === 'review' ? !item.unmatched?.length :
              item.remove?.length || item.subcategory_remove?.length))) throw new Error('请更新本地服务后再检查');
          domainReclassPreview = {...scan, changes, nextId:data.next_after_id, more:data.has_more};
          renderDomainReclassification();
          return;
        }
      }
      if (!data.has_more) {
        if (scan.suggestions) {
          domainScan = null;
          await refreshDomainSuggestions(scan.checked);
        } else finishDomainReclassification(scan);
        return;
      }
      scan.afterId = data.next_after_id;
    }
  } catch (error) {
    if (domainScan !== scan) return;
    const retry = scan.suggestions ? 'findDomainSuggestions()' : `previewDomainReclassification('${scan.mode}')`;
    host.innerHTML = domainReviewIntro('retry', '检查中断', error.message || '请检查网络连接后重试。',
      `<button type="button" class="directory-tool" onclick="${retry}">重新检查</button>`);
  } finally {
    if (domainScan === scan) domainScan = null;
  }
}

function finishDomainReclassification(scan) {
  domainReclassPreview = null;
  $('domain-reclass-actions').hidden = true;
  const summary = scan.updated || scan.skipped
    ? `共检查 ${scan.checked} 篇，已更新 ${scan.updated} 篇，跳过 ${scan.skipped} 篇。未勾选的文章保留原分类。`
    : `已检查 ${scan.checked} 篇文章，${scan.mode === 'review' ? '未发现需要复核的原分类' : '没有可补充的分类'}，无需更新。`;
  const host = $('domain-reclass-preview');
  host.innerHTML = scan.checked ? domainReviewIntro('done', '检查完成', summary,
    '<button type="button" class="directory-tool" onclick="renderDomainReclassStart()">返回重新分类</button>') : domainLibraryEmpty();
  host.querySelector('h3').focus();
}

function renderDomainReclassRow(item) {
  const labels = [
    ['新增领域', item.add], ['新增子分类', item.added_paths || item.subcategory_add]
  ].filter(([, names]) => names.length).map(([label, names]) =>
    `<span class="domain-change"><span>${label}</span><b>${escapeHtml(names.join('、'))}</b></span>`
  ).join('');
  return `<label class="domain-reclass-row">
    <input type="checkbox" value="${Number(item.id)}" onchange="syncDomainReclassSelection()">
    <span><strong>${escapeHtml(item.title || '无标题文章')}</strong>${labels}
      ${(item.evidence || []).map(text => `<small class="domain-match-reason">${escapeHtml(text)}</small>`).join('')}</span>
  </label>`;
}

function renderDomainReviewRow(item) {
  const rows = item.unmatched.map(entry => `<label class="domain-unmatched">
    <input type="checkbox" value="${escapeAttr(entry.key)}" onchange="syncDomainReclassSelection()" aria-label="移除${escapeAttr(entry.label)}"
      ${entry.requires?.length ? 'disabled' : ''}>
    <span><b>${escapeHtml(entry.label)}</b><small>${escapeHtml(entry.reason)}</small>
      ${entry.requires?.length ? '<small class="domain-review-requires">保留下属分类时，所属领域也会保留。</small>' : ''}
    </span></label>`);
  return `<article class="domain-review-card" data-article="${Number(item.id)}">
    ${domainArticleLink(item)}
    ${rows.slice(0, 2).join('')}
    ${rows.length > 2 ? `<details><summary><span>另有 ${rows.length - 2} 项，展开查看</span><span>收起其余分类</span></summary>${rows.slice(2).join('')}</details>` : ''}
  </article>`;
}

function renderDomainReclassification() {
  const batch = domainReclassPreview;
  const review = batch.mode === 'review';
  const host = $('domain-reclass-preview');
  const total = domainDiscoveryStatus?.total;
  $('directory-manager-domain').scrollTop = 0;
  host.innerHTML = `<div class="domain-review-heading">
    <h3 tabindex="-1">${batch.changes.length} 篇文章${review ? '有原分类未匹配' : '可补充分类'}</h3>
    <span class="domain-review-progress">已检查 ${batch.checked}${total ? ' / ' + total : ''} 篇</span>
    <p>${review ? '本地规则可能漏掉正文中的主题。点标题查看原文，只勾选你确认要移除的分类。' : '只为勾选的文章新增以下分类，原分类全部保留。'}</p>
  </div>
  ${review ? '' : '<label class="domain-select-all"><input type="checkbox" id="domain-reclass-all" onchange="syncDomainReclassSelection(this.checked)">全选本批</label>'}
  <div class="domain-reclass-list">${batch.changes.map(review ? renderDomainReviewRow : renderDomainReclassRow).join('')}</div>`;
  $('domain-reclass-actions').hidden = false;
  syncDomainReclassSelection();
  host.querySelector('h3').focus({preventScroll:true});
}

function syncDomainReclassSelection(checked) {
  const batch = domainReclassPreview;
  const review = batch.mode === 'review';
  const inputs = document.querySelectorAll(review ? '.domain-unmatched input' : '.domain-reclass-row input');
  if (checked === false || (!review && checked === true)) inputs.forEach(input => { input.checked = checked; });
  if (review) {
    for (const item of batch.changes) {
      const card = document.querySelector(`.domain-review-card[data-article="${item.id}"]`);
      const boxes = card.querySelectorAll('input');
      const keys = new Set([...boxes].filter(box => box.checked).map(box => box.value));
      item.unmatched.forEach((entry, i) => {
        if (!entry.requires?.length) return;
        boxes[i].disabled = !entry.requires.every(key => keys.has(key));
        if (boxes[i].disabled) boxes[i].checked = false;
      });
      const more = card.querySelector('details');
      if (more) {
        const count = more.querySelectorAll('input:checked').length;
        more.querySelector('summary').dataset.count = count ? `已选 ${count} 项` : '';
      }
    }
  }
  const selected = [...inputs].filter(input => input.checked).length;
  if (!review) {
    const all = $('domain-reclass-all');
    all.checked = selected === inputs.length;
    all.indeterminate = selected > 0 && selected < inputs.length;
  }
  $('domain-reclass-count').textContent = review ? (selected ? `已选 ${selected} 项` : '全部保留') : `已选 ${selected} 篇`;
  $('domain-reclass-apply').disabled = !selected;
  $('domain-reclass-apply').textContent = review ? (selected ? `移除 ${selected} 项` : '移除所选') : (selected ? `更新 ${selected} 篇` : '更新所选');
  $('domain-reclass-skip').textContent = selected ? '取消选择' : batch.more ? '跳过本批' : '跳过并结束';
}

function skipDomainBatch() {
  if (document.querySelector('.domain-reclass-row input:checked, .domain-unmatched input:checked')) return syncDomainReclassSelection(false);
  continueDomainReclassification();
}

function continueDomainReclassification() {
  const batch = domainReclassPreview;
  if (!batch) return;
  batch.skipped += batch.changes.length;
  domainReclassPreview = null;
  if (!batch.more) return finishDomainReclassification(batch);
  return runDomainScan({mode:batch.mode, afterId:batch.nextId, checked:batch.checked, updated:batch.updated, skipped:batch.skipped});
}

async function applyDomainReclassification() {
  const batch = domainReclassPreview;
  if (!batch) return;
  const review = batch.mode === 'review';
  const selected = [];
  let count = 0;
  for (const {id, review_key} of batch.changes) {
    if (review) {
      const boxes = document.querySelectorAll(`.domain-review-card[data-article="${id}"] input:checked`);
      if (boxes.length) selected.push({id, review_key, remove_keys:[...boxes].map(el => el.value)});
      count += boxes.length;
    } else if (document.querySelector(`.domain-reclass-row input[value="${id}"]:checked`)) selected.push({id, review_key});
  }
  if (!selected.length) return;
  const confirmed = review
    ? await confirmArticleTrashAction(`从 ${selected.length} 篇文章移除 ${count} 项分类？`,
        '只移除勾选的关联，不删除文章或目录。以后自动归类会跳过这些关联。未选的分类全部保留。', '确认移除')
    : await confirmArticleTrashAction(`为这 ${selected.length} 篇文章补充分类？`,
        '仅新增预览中的分类，其他分类不变。本批未选的文章将跳过。', '确认更新');
  if (!confirmed || batch !== domainReclassPreview) return;
  try {
    const ids = new Set(selected.map(item => item.id));
    const data = await apiFetch('/api/domains/reclassify/apply', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({after_id:batch.afterId, limit:50, mode:batch.mode, selected})
    });
    showToast(`已更新 ${data.processed} 篇文章的分类`);
    await Promise.allSettled([loadDomains(), loadArticles(), domainManagerVisible() && loadDomainDiscoveryStatus()]);
    if (batch !== domainReclassPreview) return;
    batch.updated += data.processed;
    batch.changes = batch.changes.filter(item => !ids.has(item.id));
    continueDomainReclassification();
  } catch (error) {
    if (error.status === 409 && batch === domainReclassPreview) {
      domainReclassPreview = null;
      $('domain-reclass-actions').hidden = true;
      $('domain-reclass-preview').innerHTML = domainReviewIntro('retry', '分类已发生变化', '本次没有更新文章，请重新检查后再确认。',
        `<button type="button" class="btn-primary" onclick="previewDomainReclassification('${batch.mode}')">重新检查</button>`);
    } else showToast(error.message || '更新失败，请重试','error');
  }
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
           onclick="selectAuthor(this.dataset.author)">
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
