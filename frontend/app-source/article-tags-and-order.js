
/* ─────────────────────────────────────────────
   标签管理
───────────────────────────────────────────── */
let currentEditingTags = [];
let currentEditingDomains = [];
let currentEditingSubcategories = [];
let originalEditingDomains = [];
let originalEditingSubcategories = [];
let _articleTagsSnapshot = '';
let _articleTagsTargetId = null;
let _articleTagsSaving = false;
let _articleTagsReturnFocus = null;
let _originalEditingTags = [];  // 打开弹窗时的原始标签快照，用于计算新增标签

function openEditTagsModal() {
  // 优先使用 state.currentArticle，如果为空则尝试从 state.articles 查找
  const articleId = state.currentArticle ? state.currentArticle.id : currentArticleId;
  let article = state.currentArticle;
  if (!article && articleId) {
    article = state.articles.find(a => a.id === articleId);
  }
  if (!article || !articleId) {
    console.warn('openEditTagsModal: 无法获取文章信息，currentArticleId=', currentArticleId, 'state.currentArticle=', state.currentArticle);
    showToast('无法获取文章信息，请重试', 'error');
    return;
  }

  _articleTagsReturnFocus = document.activeElement;
  _articleTagsTargetId = articleId;
  _articleTagsSaving = false;
  for (const id of ['new-domain-input','new-tag-input','article-subcategory-search','article-common-tag-search']) $(id).value = '';
  $('article-tags-discard').hidden = true;
  $('article-tags-article-title').textContent = article.title || '知识库文章';
  hideTagSuggestions();
  currentEditingTags = [...(article.tags || [])];
  currentEditingDomains = [...(article.domains || [])];
  currentEditingSubcategories = [...(article.subcategory_ids || [])];
  originalEditingDomains = [...currentEditingDomains];
  originalEditingSubcategories = [...currentEditingSubcategories];
  _originalEditingTags = [...(article.tags || [])];  // 保存快照
  _articleTagsSnapshot = articleTagsFingerprint();
  renderCurrentDomains();
  renderArticleSubcategories();
  renderCommonDomains();
  renderCurrentTags();
  renderCommonTags();
  updateArticleTagsStatus();

  $('edit-tags-modal').classList.add('open');
  $('new-domain-input').focus();
  // The directory may still be loading when an article is opened.
  if (!_domainsEditorCache?.length) {
    loadDomains().then(() => {
      if ($('edit-tags-modal').classList.contains('open')) renderCommonDomains($('new-domain-input').value);
    });
  }
  if (!_tagGroupsCache.length) {
    loadTagGroups().then(() => {
      if ($('edit-tags-modal').classList.contains('open')) renderCommonTags();
    });
  }
}

function articleTagsFingerprint() {
  return JSON.stringify([ [...currentEditingDomains].sort(), [...currentEditingSubcategories].sort((a,b)=>a-b), [...currentEditingTags].sort() ]);
}

function updateArticleTagsStatus() {
  const dirty = articleTagsFingerprint() !== _articleTagsSnapshot || !!$('new-tag-input')?.value.trim();
  $('article-tags-status').textContent = _articleTagsSaving ? '正在保存…' : dirty ? '有未保存的更改' : '未作更改';
  $('article-tags-save').disabled = _articleTagsSaving || !dirty;
  $('article-tags-save').textContent = _articleTagsSaving ? '正在保存…' : '保存更改';
  $('article-domains-count').textContent = `已选 ${currentEditingDomains.length}`;
  $('article-subcategories-count').textContent = `已选 ${currentEditingSubcategories.length}`;
  $('article-custom-count').textContent = `已选 ${currentEditingTags.filter(t=>!t.startsWith('作者:')).length}`;
}

function handleArticleTagsKeydown(event) {
  if (event.key === 'Escape') {
    event.preventDefault(); event.stopPropagation();
    if ($('tag-suggestions-dropdown').style.display !== 'none') hideTagSuggestions();
    else closeEditTagsModal();
  }
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
    event.preventDefault(); event.stopPropagation();
    if (!$('article-tags-save').disabled) saveTags();
  }
  if (event.key === 'Tab') {
    const items = [...$('edit-tags-modal').querySelectorAll('button:not(:disabled),input:not(:disabled),[tabindex="0"]')].filter(el=>el.getClientRects().length);
    const index = items.indexOf(document.activeElement);
    if ((event.shiftKey && index <= 0) || (!event.shiftKey && index === items.length-1)) {
      event.preventDefault(); items[event.shiftKey ? items.length-1 : 0]?.focus();
    }
  }
}

function closeEditTagsModal(discard = false) {
  if (_articleTagsSaving) return;
  if (!discard && (articleTagsFingerprint() !== _articleTagsSnapshot || $('new-tag-input').value.trim())) {
    $('article-tags-discard').hidden = false;
    $('article-tags-discard').querySelector('button').focus();
    return;
  }
  clearTimeout(_tagSuggestTimer);
  hideTagSuggestions();
  _articleTagsReturnFocus?.isConnected && _articleTagsReturnFocus.focus();
  $('edit-tags-modal').classList.remove('open');
  currentEditingTags = [];
  currentEditingDomains = [];
  currentEditingSubcategories = [];
  originalEditingDomains = [];
  originalEditingSubcategories = [];
  _originalEditingTags = [];
}

function renderCurrentDomains() {
  const container = $('current-domains-list');
  if (currentEditingDomains.length === 0) {
    container.innerHTML = '<div class="tags-empty">暂无专业领域</div>';
    return;
  }
  container.innerHTML = currentEditingDomains.map(d => {
    return `
      <span class="tag-item domain">
        <span class="domain-dot"></span> ${escapeHtml(d)}
        <button type="button" aria-label="移除领域 ${escapeHtml(d)}" class="tag-remove" onclick="removeDomain(${escapeHtml(JSON.stringify(d))})"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>
      </span>
    `;
  }).join('');
}

function renderArticleSubcategories() {
  const host = $('edit-article-subcategories');
  if (!host) return;
  const q = $('article-subcategory-search').value.trim().toLowerCase();
  const relevant = (_domainsEditorCache || []).filter(root => currentEditingDomains.includes(root.domain));
  host.innerHTML = relevant.map(root => {
    const children = (root.children || []).filter(child=> !q || child.name.toLowerCase().includes(q) || root.domain.toLowerCase().includes(q));
    if (!children.length) return '';
    return `<div class="domain-subcategory-group"><div class="article-tags-group-heading"><strong>${escapeHtml(root.domain)}</strong><span>${(root.children || []).filter(c=>currentEditingSubcategories.includes(c.id)).length} / ${root.children.length}</span></div>${children.map(child=>`<label class="domain-subcategory-option"><input type="checkbox" value="${Number(child.id)}" ${currentEditingSubcategories.includes(child.id)?'checked':''} onchange="toggleArticleSubcategory(${Number(child.id)},this.checked)"><span class="article-tags-check" aria-hidden="true">✓</span><span>${escapeHtml(child.name)}</span></label>`).join('')}</div>`;
  }).join('') || `<span class="tags-empty">${q ? '没有匹配的分类，试试其他关键词' : currentEditingDomains.length ? '已选领域暂无二级分类' : '选择专业领域后，在此细化主题'}</span>`;
  updateArticleTagsStatus();
}

function toggleArticleSubcategory(id, checked) {
  currentEditingSubcategories = checked ? [...new Set([...currentEditingSubcategories,id])] : currentEditingSubcategories.filter(value => value!==id);
  // Keep the active checkbox in place for uninterrupted keyboard selection.
  document.querySelectorAll('#edit-article-subcategories .domain-subcategory-group').forEach(group=>{
    const root = (_domainsEditorCache || []).find(root=>root.domain === group.querySelector('strong').textContent);
    if (root) group.querySelector('.article-tags-group-heading span').textContent = `${root.children.filter(c=>currentEditingSubcategories.includes(c.id)).length} / ${root.children.length}`;
  });
  updateArticleTagsStatus();
}

function renderCommonDomains(filterVal) {
  // 优先使用当前目录，避免列出已经重命名或删除的预设领域。
  const allCandidates = _domainsEditorCache?.length
    ? _domainsEditorCache.map(root=>root.domain)
    : [...new Set([...originalEditingDomains, ...state.articles.flatMap(a=>a.domains || [])])];

  // 过滤掉已选中的
  const q = (filterVal || '').trim().toLowerCase();
  let candidates = allCandidates.filter(d => d && d !== '综合法律' && !currentEditingDomains.includes(d));

  // 若有输入关键词则过滤
  if (q) {
    candidates = candidates.filter(d => d.toLowerCase().includes(q));
  }

  const container = $('common-domains');
  if (candidates.length === 0) {
    container.innerHTML = q
      ? `<div class="tags-empty">无匹配领域，回车可直接添加"${escapeHtml(q)}"</div>`
      : '<div class="tags-empty">暂无候选领域</div>';
    return;
  }
  container.innerHTML = candidates
    .map(d => `
      <button type="button" class="tag-item common" onclick="addCommonDomain(${escapeHtml(JSON.stringify(d))})">
        <span aria-hidden="true">＋</span> ${escapeHtml(d)}
      </button>
    `)
    .join('');
}

function filterDomainSuggestions(val) {
  renderCommonDomains(val);
  updateArticleTagsStatus();
}

function renderCurrentTags() {
  const customTags = currentEditingTags.filter(t=>!t.startsWith('作者:'));
  $('current-tags-list').innerHTML = customTags.map(t=>`<span class="tag-item custom">${escapeHtml(t)}<button type="button" class="tag-remove" aria-label="移除标签 ${escapeHtml(t)}" onclick="removeTag(${escapeHtml(JSON.stringify(t))})"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></span>`).join('') || '<div class="tags-empty">还没有标签，从下方添加</div>';
  $('article-tags-author-list').innerHTML = currentEditingTags.filter(t=>t.startsWith('作者:')).map(t=>`<span class="tag-item author">${escapeHtml(t.slice(3))}</span>`).join('') || '<span class="tags-empty">未识别作者</span>';
  renderCommonTags();
  updateArticleTagsStatus();
}

function renderCommonTags() {
  const counts = new Map();
  (_tagGroupsCache || []).forEach(tag => {
    const name = String(tag.name || '').trim();
    if (name && !name.startsWith('作者:')) counts.set(name, Number(tag.count) || 0);
  });
  state.articles.forEach(a=>(a.tags || []).forEach(t=>{if (!t.startsWith('作者:') && !counts.has(t)) counts.set(t,0);}));
  const q = $('article-common-tag-search').value.trim().toLowerCase();
  const candidates = [...counts.keys()].filter(t=>!currentEditingTags.includes(t) && (!q || t.toLowerCase().includes(q))).sort((a,b)=>counts.get(b)-counts.get(a) || a.localeCompare(b,'zh-CN'));
  $('common-tags').innerHTML = candidates.slice(0,80).map(t=>`<button type="button" class="tag-item common" onclick="addCommonTag(${escapeHtml(JSON.stringify(t))})"><span aria-hidden="true">＋</span>${escapeHtml(t)}</button>`).join('') || `<div class="tags-empty">${q?'没有匹配的标签，可直接新建':'暂无可添加的标签'}</div>`;
}

function addDomain() {
  const input = $('new-domain-input');
  const domainName = input.value.trim();

  if (!domainName) return;
  if (currentEditingDomains.includes(domainName)) {
    showToast('该领域已存在', 'warning');
    return;
  }

  currentEditingDomains.push(domainName);
  input.value = '';
  renderCurrentDomains();
  renderArticleSubcategories();
  renderCommonDomains();
}

function addCommonDomain(domainName) {
  if (currentEditingDomains.includes(domainName)) {
    showToast('该领域已存在', 'warning');
    return;
  }

  currentEditingDomains.push(domainName);
  // 清空输入框，刷新候选列表（排除刚加入的）
  const input = $('new-domain-input');
  if (input) input.value = '';
  renderCurrentDomains();
  renderArticleSubcategories();
  renderCommonDomains();
}

function removeDomain(domainName) {
  currentEditingDomains = currentEditingDomains.filter(d => d !== domainName);
  const removedIds = (_domainsEditorCache || []).filter(root=>root.domain===domainName).flatMap(root=>(root.children || []).map(child=>child.id));
  currentEditingSubcategories = currentEditingSubcategories.filter(id=>!removedIds.includes(id));
  renderCurrentDomains();
  renderArticleSubcategories();
  // 刷新候选，让刚移除的领域重新出现
  const input = $('new-domain-input');
  renderCommonDomains(input ? input.value : '');
}

let _tagSuggestTimer = null;
let _tagSuggestIndex = -1;  // 当前键盘选中项

function onTagInputChange(val) {
  clearTimeout(_tagSuggestTimer);
  const q = val.trim();
  if (!q) {
    hideTagSuggestions();
    return;
  }
  _tagSuggestTimer = setTimeout(() => fetchTagSuggestions(q), 120);
}

async function fetchTagSuggestions(q) {
  try {
    const res = await fetch(`${API_BASE}/api/tag-groups/suggestions?q=${encodeURIComponent(q)}`);
    const data = await res.json();
    if ($('edit-tags-modal').classList.contains('open') && $('new-tag-input').value.trim() === q) renderTagSuggestions(data.suggestions || []);
  } catch (e) {
    hideTagSuggestions();
  }
}

function renderTagSuggestions(suggestions) {
  const dropdown = $('tag-suggestions-dropdown');
  if (!dropdown) return;
  // 过滤掉已在 currentEditingTags 中的
  const filtered = suggestions.filter(s => !currentEditingTags.includes(s));
  if (filtered.length === 0) {
    hideTagSuggestions();
    return;
  }
  _tagSuggestIndex = -1;
  dropdown.innerHTML = filtered.map((s, i) =>
    `<div class="tag-suggest-item" data-idx="${i}" data-name="${escapeHtml(s)}"
          onmousedown="selectTagSuggestion(${escapeHtml(JSON.stringify(s))})"
          onmouseover="_tagSuggestIndex=${i};updateTagSuggestHighlight()">
       ${SIDEBAR_ICONS.tag} ${escapeHtml(s)}
     </div>`
  ).join('');
  dropdown.style.display = 'block';
}

function hideTagSuggestions() {
  const dropdown = $('tag-suggestions-dropdown');
  if (dropdown) dropdown.style.display = 'none';
  _tagSuggestIndex = -1;
}

function selectTagSuggestion(name) {
  const input = $('new-tag-input');
  if (input) input.value = name;
  hideTagSuggestions();
  addTag();
}

function updateTagSuggestHighlight() {
  const items = document.querySelectorAll('#tag-suggestions-dropdown .tag-suggest-item');
  items.forEach((el, i) => {
    el.classList.toggle('highlighted', i === _tagSuggestIndex);
  });
}

function onTagInputKeydown(e) {
  if (e.isComposing) return;
  const dropdown = $('tag-suggestions-dropdown');
  if (!dropdown || dropdown.style.display === 'none') {
    if (e.key === 'Enter') { e.preventDefault(); addTag(); }
    return;
  }
  const items = dropdown.querySelectorAll('.tag-suggest-item');
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    _tagSuggestIndex = Math.min(_tagSuggestIndex + 1, items.length - 1);
    updateTagSuggestHighlight();
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    _tagSuggestIndex = Math.max(_tagSuggestIndex - 1, -1);
    updateTagSuggestHighlight();
  } else if (e.key === 'Enter') {
    e.preventDefault();
    if (_tagSuggestIndex >= 0 && items[_tagSuggestIndex]) {
      selectTagSuggestion(items[_tagSuggestIndex].dataset.name);
    } else {
      hideTagSuggestions();
      addTag();
    }
  } else if (e.key === 'Escape') {
    e.preventDefault(); e.stopPropagation();
    hideTagSuggestions();
  }
}

function addTag() {
  const input = $('new-tag-input');
  const names = [...new Set(input.value.split(/[,，;；\n]/).map(t=>t.trim()).filter(Boolean))];
  if (!names.length) return;
  if (names.some(t=>t.startsWith('作者:'))) { showToast('作者标签由文章自动识别', 'warning'); return; }
  const added = names.filter(t=>!currentEditingTags.includes(t));
  currentEditingTags.push(...added);
  input.value = '';
  clearTimeout(_tagSuggestTimer);
  hideTagSuggestions();
  renderCurrentTags();
  if (!added.length) showToast('这些标签已添加', 'warning');
}

function addCommonTag(tagName) {
  if (currentEditingTags.includes(tagName)) {
    showToast('该标签已添加', 'warning');
    return;
  }

  currentEditingTags.push(tagName);
  renderCurrentTags();
}

function removeTag(tagName) {
  currentEditingTags = currentEditingTags.filter(t => t !== tagName);
  renderCurrentTags();
}

async function saveTags() {
  const articleId = _articleTagsTargetId;
  if (!articleId || _articleTagsSaving) return;
  if ($('new-tag-input').value.trim()) {
    addTag();
    if ($('new-tag-input').value.trim()) return;
  }
  _articleTagsSaving = true;
  updateArticleTagsStatus();
  const controls = [...$('edit-tags-modal').querySelectorAll('input,button')];
  controls.forEach(el=>el.disabled=true);
  const dialog = $('edit-tags-modal').querySelector('[role="dialog"]');
  dialog.setAttribute('aria-busy', 'true');
  dialog.focus();

  try {
    // 计算本次新增的自定义标签（不在原始快照里、也不是作者标签）
    const newlyAdded = currentEditingTags.filter(
      t => !t.startsWith('作者:') && !_originalEditingTags.includes(t)
    );

    const formData = new FormData();
    formData.append('tags', JSON.stringify(currentEditingTags));
    formData.append('original_tags', JSON.stringify(_originalEditingTags));
    // 仅改标签时不提交分类。分类有变时在同一事务内校验快照、保存父子选择。
    const changed = (values, original) => values.length !== original.length || values.some(value=>!original.includes(value));
    const changedChildren = changed(currentEditingSubcategories, originalEditingSubcategories);
    if (changedChildren || changed(currentEditingDomains, originalEditingDomains)) {
      formData.append('original_domains', JSON.stringify(originalEditingDomains));
      formData.append('original_subcategory_ids', JSON.stringify(originalEditingSubcategories));
      formData.append('domains', JSON.stringify(currentEditingDomains));
      if (changedChildren) formData.append('subcategory_ids', JSON.stringify(currentEditingSubcategories));
    }
    if (newlyAdded.length > 0) {
      formData.append('new_tags', JSON.stringify(newlyAdded));
    }

    const response = await fetch(`${API_BASE}/api/articles/${articleId}/tags`, {
      method: 'PUT',
      body: formData
    });

    const result = await response.json();

    if (response.ok && result.success) {
      for (const article of [state.currentArticle, state.articles.find(a => a.id === articleId)]) {
        if (article?.id !== articleId) continue;
        article.tags = result.tags || currentEditingTags;
        article.domains = result.domains || currentEditingDomains;
        article.subcategory_ids = result.subcategory_ids || currentEditingSubcategories;
        delete article.subcategories;
      }
      // 原地刷新当前文章标签页，避免打开旧版无导航阅读弹窗
      await refreshCurrentArticleView(articleId);

      // 重新加载自定义标签列表和领域列表
      await loadCustomTags();
      await loadDomains();
      _articleTagsSaving = false;
      closeEditTagsModal(true);
      showToast('标签已保存');
    } else {
      showToast(result.detail || result.message || '保存失败', 'error');
    }
  } catch (error) {
    console.error('Save tags error:', error);
    showToast('保存未完成，请重试；已填写内容已保留', 'error');
  } finally {
    _articleTagsSaving = false;
    controls.forEach(el=>el.disabled=false);
    dialog.removeAttribute('aria-busy');
    if ($('edit-tags-modal').classList.contains('open')) {
      updateArticleTagsStatus();
      $('article-tags-save').focus();
    }
  }
}

/* ─────────────────────────────────────────────
   文章拖拽排序
───────────────────────────────────────────── */

// 文章拖拽相关的全局变量
let articleDraggedItem = null;
let articleIsDragging = false;

// 文章拖拽开始
function handleArticleDragStart(event, articleId) {
  event.stopPropagation();
  
  articleDraggedItem = event.target.closest('.article-card');
  if (!articleDraggedItem) return;
  
  articleIsDragging = true;
  
  // 设置拖拽样式
  articleDraggedItem.classList.add('dragging');
  
  // 设置拖拽数据
  event.dataTransfer.effectAllowed = 'move';
  event.dataTransfer.setData('text/plain', articleId);
  window._articleDragId = articleId; // 供标签组拖入使用
  
  // 注意：dragover/dragleave/drop 事件已在 renderArticles 中为每个卡片绑定，
  // 此处不再重复添加，避免事件监听器堆积导致 handleArticleDrop 被多次触发。
}

// 文章拖拽结束
function handleArticleDragEnd(event) {
  event.stopPropagation();
  
  if (!articleDraggedItem) return;
  
  // 移除拖拽样式
  articleDraggedItem.classList.remove('dragging');
  
  // 移除所有卡片的 drop-target 样式
  const grid = document.getElementById('article-grid');
  if (grid) {
    grid.querySelectorAll('.article-card').forEach(card => {
      card.classList.remove('drop-target');
    });
  }
  
  articleDraggedItem = null;
  articleIsDragging = false;
  window._articleDragId = null; // 清除供标签组使用的全局拖拽 ID
}

// 文章拖拽经过
function handleArticleDragOver(event) {
  event.preventDefault();
  event.stopPropagation();
  
  if (!articleDraggedItem || articleDraggedItem === event.currentTarget) return;
  
  // 移除所有卡片的drop-target样式
  const grid = document.getElementById('article-grid');
  if (grid) {
    const allCards = grid.querySelectorAll('.article-card');
    allCards.forEach(card => card.classList.remove('drop-target'));
  }
  
  // 添加drop-target样式到当前卡片
  event.currentTarget.classList.add('drop-target');
  
  // 设置拖拽效果
  event.dataTransfer.dropEffect = 'move';
}

// 文章拖拽离开
function handleArticleDragLeave(event) {
  event.preventDefault();
  event.stopPropagation();
  
  // 移除drop-target样式
  event.currentTarget.classList.remove('drop-target');
}

// 文章放置
function handleArticleDrop(event) {
  event.preventDefault();
  event.stopPropagation();
  
  if (!articleDraggedItem || articleDraggedItem === event.currentTarget) {
    return;
  }
  
  const dropTarget = event.currentTarget;
  const grid = document.getElementById('article-grid');
  
  if (!grid || !dropTarget) return;
  
  // 移除所有卡片的drop-target样式
  const allCards = grid.querySelectorAll('.article-card');
  allCards.forEach(card => card.classList.remove('drop-target'));
  
  // 获取所有文章卡片
  const articles = Array.from(grid.querySelectorAll('.article-card'));
  const draggedIndex = articles.indexOf(articleDraggedItem);
  const dropIndex = articles.indexOf(dropTarget);
  
  if (draggedIndex === -1 || dropIndex === -1) return;
  
  // 移动元素
  const beforeRects = captureApexReorderRects(grid, ':scope > .article-card');
  if (draggedIndex < dropIndex) {
    grid.insertBefore(articleDraggedItem, dropTarget.nextSibling);
  } else {
    grid.insertBefore(articleDraggedItem, dropTarget);
  }
  animateApexReorder(grid, beforeRects, { skip: articleDraggedItem });
  
  // 获取新顺序并去重
  const newOrder = Array.from(grid.querySelectorAll('.article-card')).map(card => {
    return card.getAttribute('data-article-id');
  }).filter(id => id !== null);
  
  // 调试信息
  console.log('handleArticleDrop: 获取到的顺序', {
    newOrder: newOrder,
    hasDuplicates: newOrder.length !== new Set(newOrder).size,
    duplicateIds: newOrder.filter((id, index) => newOrder.indexOf(id) !== index)
  });
  
  // 去重：确保没有重复的ID
  const uniqueOrder = [...new Set(newOrder)];
  
  console.log('handleArticleDrop: 去重后的顺序', {
    uniqueOrder: uniqueOrder,
    length: uniqueOrder.length
  });
  
  // 保存自定义排序到localStorage
  saveArticleOrder(uniqueOrder);
  
  // 拖拽完成后确保处于自定义排序模式
  if (state.sortMode !== 'custom') {
    state.sortMode = 'custom';
    saveSortModePreference('custom');
    renderSortModeToggle();
  }
  
  // 重置拖拽状态
  articleDraggedItem.classList.remove('dragging');
  markApexReorderCommitted(articleDraggedItem);
  articleDraggedItem = null;
  articleIsDragging = false;
}

// 保存文章排序顺序
function saveArticleOrder(order) {
  if (!order || order.length === 0) return;
  
  // 生成排序键，包含视图和筛选条件
  const localStorageKey = generateArticleOrderKey();
  
  // 如果当前有搜索词，不保存排序（因为搜索结果是临时的）
  if (state.q) {
    console.log('搜索状态下不保存自定义排序');
    return;
  }
  
  try {
    localStorage.setItem(localStorageKey, JSON.stringify(order));
    console.log(`保存排序顺序到键 ${localStorageKey}:`, order);
  } catch (e) {
    console.error('保存文章排序失败:', e);
  }
}

// 生成文章排序键，包含视图和筛选条件
function generateArticleOrderKey() {
  const currentView = state.view || 'all';
  const filters = [];
  
  // 添加筛选条件到键中
  if (state.view === 'laws') filters.push(`law=${state.lawBranch || 'all'}`);
  if (state.domain) filters.push(`domain=${state.domain}`);
  if (state.subcategoryId) filters.push(`subcategory=${state.subcategoryId}`);
  if (state.currentTagGroupId) filters.push(`group=${state.currentTagGroupId}`);
  if (state.author) filters.push(`author=${state.author}`);
  if (state.customTag) filters.push(`tag=${state.customTag}`);
  if (state.customCategory) filters.push(`cat=${state.customCategory}`);
  
  if (filters.length === 0) {
    return `articleOrder_${currentView}`;
  } else {
    return `articleOrder_${currentView}_${filters.join('_')}`;
  }
}

// 加载文章排序顺序
function loadArticleOrder() {
  // 生成排序键，包含视图和筛选条件
  const localStorageKey = generateArticleOrderKey();
  
  try {
    const order = localStorage.getItem(localStorageKey);
    if (!order) return null;
    
    const parsedOrder = JSON.parse(order);
    if (!Array.isArray(parsedOrder)) return null;
    
    // 去重：确保没有重复的ID
    const uniqueOrder = [...new Set(parsedOrder)];
    
    // 如果去重后数量减少，说明原数据有重复，修复它
    if (uniqueOrder.length !== parsedOrder.length) {
      console.warn(`发现重复的排序数据，已自动修复: ${localStorageKey}`, {
        originalLength: parsedOrder.length,
        uniqueLength: uniqueOrder.length,
        duplicates: parsedOrder.filter((id, index) => parsedOrder.indexOf(id) !== index)
      });
      
      // 保存修复后的数据回localStorage
      try {
        localStorage.setItem(localStorageKey, JSON.stringify(uniqueOrder));
      } catch (e) {
        console.error('保存修复后的排序数据失败:', e);
      }
    }
    
    return uniqueOrder;
  } catch (e) {
    console.error('加载文章排序失败:', e);
    return null;
  }
}

// 应用自定义排序到文章列表
function applyArticleOrder(articles) {
  const customOrder = loadArticleOrder();
  
  if (!customOrder || customOrder.length === 0) {
    console.log('applyArticleOrder: 无自定义排序，直接返回原文章列表');
    return articles;
  }
  
  // 如果当前有搜索词，不应用自定义排序
  if (state.q) {
    console.log('applyArticleOrder: 搜索状态下不应用自定义排序');
    return articles;
  }
  
  // 首先检查并去除articles中的重复（防御性编程）
  const uniqueArticles = [];
  const seenArticleIds = new Set();
  articles.forEach(article => {
    if (!seenArticleIds.has(article.id)) {
      seenArticleIds.add(article.id);
      uniqueArticles.push(article);
    } else {
      console.warn(`applyArticleOrder: 发现重复的文章ID ${article.id}，已跳过`);
    }
  });
  
  // 如果发现重复，使用去重后的文章列表
  if (uniqueArticles.length !== articles.length) {
    console.warn(`applyArticleOrder: 输入文章列表中有重复，已自动去重`, {
      originalCount: articles.length,
      uniqueCount: uniqueArticles.length
    });
    articles = uniqueArticles;
  }
  
  // 调试信息
  console.log('applyArticleOrder:', {
    inputCount: articles.length,
    customOrderLength: customOrder.length,
    customOrder: customOrder,
    hasDuplicatesInCustomOrder: customOrder.length !== new Set(customOrder).size
  });
  
  // 创建id到文章的映射（统一用字符串key，避免数字/字符串类型不一致）
  const articleMap = {};
  articles.forEach(article => {
    articleMap[String(article.id)] = article;
  });
  
  // 按照自定义顺序重新排序
  const orderedArticles = [];
  const remainingArticles = [...articles];
  
  // 首先添加自定义顺序中存在的文章，同时去重
  const seenIds = new Set();
  customOrder.forEach(id => {
    // 统一转换为字符串，避免数字/字符串类型不一致导致的比较问题
    const strId = String(id);
    
    // 如果已经处理过这个ID，跳过（避免重复）
    if (seenIds.has(strId)) {
      console.log(`applyArticleOrder: 跳过重复ID ${strId}`);
      return;
    }
    
    if (articleMap[strId]) {
      orderedArticles.push(articleMap[strId]);
      seenIds.add(strId);
      // 从剩余列表中移除所有匹配的文章（使用字符串比较，防止类型不一致）
      let index;
      while ((index = remainingArticles.findIndex(a => String(a.id) === strId)) !== -1) {
        remainingArticles.splice(index, 1);
      }
    } else {
      console.log(`applyArticleOrder: ID ${strId} 不在当前文章列表中`);
    }
  });
  
  const result = [...orderedArticles, ...remainingArticles];
  console.log('applyArticleOrder: 结果', {
    orderedCount: orderedArticles.length,
    remainingCount: remainingArticles.length,
    resultCount: result.length,
    resultIds: result.map(a => a.id)
  });
  
  // 然后添加剩余的文章（新添加的文章）
  return result;
}
