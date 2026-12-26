
/* ─────────────────────────────────────────────
   添加知识 Modal
───────────────────────────────────────────── */
let currentTab = 'url';
let urlImportInProgress = false;
let submitResultTabId = null;
let submitReturnFocus = null;

function openSubmitModal() {
  if (window.StellaOfflineView) return window.StellaOfflineView.open('collect');
  if (!$('submit-modal').classList.contains('open')) submitReturnFocus = document.activeElement;
  $('submit-modal').classList.add('open');
  if (urlImportInProgress) {
    const target = $('submit-progress').hidden ? $('tab-url') : $('submit-progress').querySelector('button');
    target.focus({ preventScroll: true });
    return;
  }
  const resumeResult = submitResultTabId && submitResultTabId === tabState.activeTabId;
  submitResultTabId = null;
  if (resumeResult) {
    if (nationalLawScanVisible()) resumeNationalLawScan();
    $(`tab-${currentTab}`).focus({ preventScroll: true });
    return;
  }
  $('submit-modal-card').querySelectorAll('.submit-result').forEach(result => { result.hidden = true; });
  $('url-input').value = '';
  $('file-input').value = '';
  $('file-selected').hidden = true;
  $('localpath-input').value = '';
  if ($('blank-article-title')) $('blank-article-title').value = '';
  // 切换到添加知识弹窗内的 URL tab
  switchSubmitModalTab('url');
  renderPendingKnowledgeQueue();
}

function closeSubmitModal() {
  $('submit-modal').classList.remove('open');
  if (currentTab === 'national-law') pauseNationalLawScan();
  submitReturnFocus?.focus({ preventScroll: true });
  submitReturnFocus = null;
}

function handleOverlayClick(e) {
  if (e.target === $('submit-modal')) closeSubmitModal();
  if (e.target === $('tag-group-name-modal')) closeTagGroupNameModal();
  if (e.target === $('tag-list-editor-modal')) closeTagListEditorModal();
  if (e.target === $('delete-tag-group-modal')) closeDeleteTagGroupModal();
  if (e.target === $('facet-delete-modal')) closeFacetDeleteModal();
  if (e.target === $('bulk-tags-modal')) closeBulkTagsModal();
}

document.addEventListener('keydown', event => {
  if (event.key === 'Tab' && event.target.closest?.('#submit-modal-card')) {
    const controls = [...$('submit-modal-card').querySelectorAll('button:enabled, input:enabled, a[href], summary')]
      .filter(el => el.tabIndex >= 0 && el.getClientRects().length);
    const first = controls[0], last = controls[controls.length - 1];
    if (event.target === (event.shiftKey ? first : last)) {
      event.preventDefault();
      (event.shiftKey ? last : first).focus();
    }
    return;
  }
  const source = event.target.closest?.('.submit-source-tabs .tab');
  if (source && ['ArrowRight', 'ArrowLeft', 'ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
    event.preventDefault();
    if (urlImportInProgress) return;
    const tabs = [...source.parentElement.querySelectorAll('.tab')].filter(button => button.getClientRects().length);
    const offset = event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1 : -1;
    const index = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
      : (tabs.indexOf(source) + offset + tabs.length) % tabs.length;
    tabs[index].click();
    tabs[index].focus();
    return;
  }
  const tab = event.target.closest?.('.tle-tab');
  if (tab && (event.key === 'ArrowRight' || event.key === 'ArrowDown' || event.key === 'ArrowLeft' || event.key === 'ArrowUp')) {
    const tabs = Array.from(tab.closest('.tle-tabs')?.querySelectorAll('.tle-tab') || []);
    const offset = event.key === 'ArrowRight' || event.key === 'ArrowDown' ? 1 : -1;
    const next = tabs[(tabs.indexOf(tab) + offset + tabs.length) % tabs.length];
    if (next) {
      event.preventDefault();
      setTagEditorTab(next.dataset.tleTab);
      next.focus();
    }
    return;
  }
  if (event.key !== 'Escape') return;
  const tagNameModal = $('tag-group-name-modal');
  const deleteModal = $('delete-tag-group-modal');
  const facetDeleteModal = $('facet-delete-modal');
  const editor = $('tag-list-editor-modal');
  if (tagNameModal?.style.display === 'flex') closeTagGroupNameModal();
  else if (deleteModal?.style.display === 'flex') closeDeleteTagGroupModal();
  else if (facetDeleteModal?.style.display === 'flex') closeFacetDeleteModal();
  else if (editor?.style.display === 'flex') closeTagListEditorModal();
});

function switchSubmitModalTab(tab, options = {}) {
  if (urlImportInProgress && tab !== 'url') return;
  if (currentTab === 'national-law' && tab !== currentTab) pauseNationalLawScan();
  currentTab = tab;
  ['url', 'file', 'localpath', 'blank', 'national-law', 'recording'].forEach(t => {
    const active = t === tab;
    $(`tab-${t}`).setAttribute('role', 'tab');
    $(`tab-${t}`).setAttribute('aria-controls', `panel-${t}`);
    $(`panel-${t}`).setAttribute('role', 'tabpanel');
    $(`panel-${t}`).setAttribute('aria-labelledby', `tab-${t}`);
    $(`tab-${t}`).classList.toggle('active', active);
    $(`tab-${t}`).setAttribute('aria-selected', String(active));
    $(`tab-${t}`).tabIndex = active ? 0 : -1;
    $(`panel-${t}`).classList.toggle('active', active);
  });
  if (tab === 'national-law') {
    loadNationalLawStatus();
    setNationalLawMode(options.skipResume ? 'check' : 'search', options.skipResume);
    loadNationalLawLibrary();
    return;
  }
  const body = $(`panel-${tab}`).querySelector('.submit-body');
  body.scrollTop = 0;
  const feedback = body.querySelector('.submit-progress:not([hidden]), .submit-result:not([hidden])');
  feedback?.scrollIntoView({ block: 'nearest' });
  const focusTarget = {
    url: 'url-input', localpath: 'localpath-input', blank: 'blank-article-title'
  }[tab];
  $(!feedback && focusTarget ? focusTarget : `tab-${tab}`).focus({ preventScroll: true });
}

function collectedArticleButton(articleId) {
  const id = Number(articleId);
  if (!Number.isSafeInteger(id) || id <= 0) return '';
  return `<button type="button" class="btn-secondary collected-article-open" data-collected-id="${id}" onclick="openCollectedArticle(this)">
    <svg class="reader-icon" width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6C9 4 5.5 4 2 5v14c3.5-1 7-1 10 1 3-2 6.5-2 10-1V5c-3.5-1-7-1-10 1v14"/></svg>打开正文</button>`;
}

function openCollectedArticle(button) {
  const fromSubmit = $('submit-modal').contains(button);
  if (fromSubmit) closeSubmitModal();
  openArticleInTab(Number(button.dataset.collectedId));
  // 从这个阅读标签再次点「添加知识」时，继续上次的检索或收录。
  if (fromSubmit) submitResultTabId = tabState.activeTabId;
}

async function createBlankArticle() {
  const button = $('btn-create-blank');
  if (button.disabled) return;
  const title = ($('blank-article-title')?.value || '').trim() || '未命名知识';
  try {
    button.disabled = true;
    button.textContent = '正在创建…';
    const result = await apiFetch('/api/articles/blank', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title })
    });
    closeSubmitModal();
    openArticleInTab(result.id, result.title);
    loadStats();
    loadArticles().catch(() => { /* the open article remains usable if list refresh is temporarily unavailable */ });
    const tab = tabState.tabs.find(item => item.type === TAB_TYPES.ARTICLE && Number(item.data?.articleId) === Number(result.id));
    const startEditing = () => {
      if (!tab) return;
      const article = tab.data?.article;
      if (article) { state.currentArticle = article; openEditBodyModalInTab(tab.id); }
      else window.setTimeout(startEditing, 80);
    };
    startEditing();
  } catch (error) {
    showToast(`创建空白知识失败：${error.message || '请稍后重试'}`, 'error');
  } finally {
    button.disabled = false;
    button.textContent = '创建并编辑';
  }
}

/* ─────────────────────────────────────────────
   文件拖拽
───────────────────────────────────────────── */
function handleDragOver(e) {
  e.preventDefault();
  $('file-drop-zone').classList.add('drag-over');
}

function handleDragLeave(e) {
  $('file-drop-zone').classList.remove('drag-over');
}

function handleDrop(e) {
  e.preventDefault();
  $('file-drop-zone').classList.remove('drag-over');
  const file = e.dataTransfer.files[0];
  if (file) {
    $('file-input').files = e.dataTransfer.files;
    onFileSelected();
  }
}

function onFileSelected() {
  const file = $('file-input').files[0];
  const selected = $('file-selected');
  selected.hidden = !file;
  selected.textContent = file ? `${file.name} · ${Math.ceil(file.size / 1024)} KB` : '';
  $('panel-file').querySelector('.submit-result').hidden = true;
  onPdfImageModeToggle(true);
}

function onPdfImageModeToggle(silent = false) {
  const checkbox = $('pdf-image-mode');
  if (!checkbox) return;
  const file = $('file-input')?.files?.[0];
  if (checkbox.checked && file && !/\.pdf$/i.test(file.name) && !silent) {
    showToast('当前文件不是 PDF，将按普通方式解析', 'warning');
  }
}

/* ─────────────────────────────────────────────
   提交逻辑
───────────────────────────────────────────── */
// 文件和路径可以在后台解析。进度、结果和按钮都跟随发起请求的面板。
function showProgress(source, text) {
  const panel = $(`panel-${source}`);
  const progress = panel.querySelector('.submit-progress');
  panel.querySelector('.submit-result').hidden = true;
  progress.querySelector('span').textContent = text;
  progress.hidden = false;
  $(`btn-submit-${source}`).disabled = true;
  progress.scrollIntoView({ block: 'nearest' });
}

function showResult(source, success, html) {
  const panel = $(`panel-${source}`);
  panel.querySelector('.submit-progress').hidden = true;
  const result = panel.querySelector('.submit-result');
  result.className = `submit-result ${success ? 'success' : 'error'}`;
  result.innerHTML = html;
  result.hidden = false;
  $(`btn-submit-${source}`).disabled = false;
  if (panel.classList.contains('active')) result.scrollIntoView({ block: 'nearest' });
}

const URL_IMPORT_STAGES = {
  provided_content: '正在整理已获取的正文…',
  wechat: '正在读取公众号页面并提取正文…',
  wechat_fallback: '正在用备用方式读取公众号正文…',
  web: '正在读取网页并提取正文…',
  check_content: '正在检查提取到的正文…',
  prepare: '正在生成初步摘要并判定专业领域…',
  save: '正在保存到知识库…',
};

async function requestUrlImport(url, onStage) {
  const form = new FormData();
  form.append('url', url);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 120000);
  try {
    const response = await fetch('/api/submit/url', {
      method: 'POST', body: form, signal: controller.signal,
      headers: { Accept: 'application/x-ndjson' },
    });
    if (!response.ok || !response.headers.get('content-type')?.includes('application/x-ndjson')) {
      const data = await response.json().catch(() => null);
      if (!response.ok || !data) throw new Error(data?.detail || '无法读取收录结果');
      return data;
    }
    let result;
    let failure;
    for await (const event of readNdjson(response)) {
      if (event.phase && Object.hasOwn(URL_IMPORT_STAGES, event.phase)) onStage(URL_IMPORT_STAGES[event.phase]);
      else if (event.result) result = event.result;
      else if (event.error) failure = event.error;
    }
    if (failure) throw new Error(failure);
    if (!result) throw new Error('收录连接已中断，未收到最终结果');
    return result;
  } finally {
    clearTimeout(timeout);
  }
}

async function refreshImportedSummary(result) {
  if (!result.ai_summary_pending || !result.id || result.duplicate) return;
  // Only fetch the byline and summary. Never poll the full article or an inactive window.
  let lastAuthor;
  for (const delay of [2000, 4000, 8000, 16000, 30000, 60000]) {
    await new Promise(resolve => setTimeout(resolve, delay));
    if (document.hidden) continue;
    try {
      const latest = await apiFetch(`/api/articles/${result.id}/summary`);
      // Knowledge extraction can finish before the background summary.
      if (latest.author && latest.author !== lastAuthor) {
        lastAuthor = latest.author;
        updateReaderAuthor(result.id, latest.author);
      }
      if (latest.summary && latest.summary !== result.summary) {
        updateReaderSummary(result.id, latest.summary);
        return;
      }
    } catch (error) {
      console.warn('后台摘要和作者暂未刷新', error.message);
      return;
    }
  }
}

async function submitUrl() {
  if (urlImportInProgress) return;
  const url = $('url-input').value.trim();
  if (!url) { $('url-input').focus(); return; }
  if (!/^https?:\/\/.+/.test(url)) {
    showResult('url', false, '请输入有效的网页链接（以 http:// 或 https:// 开头）');
    return;
  }
  urlImportInProgress = true;
  $('btn-submit-url').disabled = true;
  $('btn-close-url-import').textContent = '关闭';
  try {
    if (!(await isServerReachable(2500))) {
      enqueuePendingKnowledgeLink(url);
      $('url-input').value = '';
      showResult('url', true, `
        <strong>已加入待上传知识队列</strong><br>
        <span class="submit-result-detail">恢复 Tailscale 连接后会自动解析并收录。</span>
      `);
      showToast('链接已保存到待上传知识队列');
      return;
    }
    const progress = $('submit-progress');
    $('submit-result').hidden = true;
    progress.hidden = false;
    const glow = startSummaryGenerationGlow(progress, '正在提交网页链接…', null);
    if ($('submit-modal').classList.contains('open')) {
      progress.querySelector('button').focus({ preventScroll: true });
    }
    const res = await requestUrlImport(url, glow.setStatus).finally(() => glow.finish());

    const open = collectedArticleButton(res.id);
    if (!res.duplicate && res.success === false) throw new Error(res.message || '网页收录失败');
    if (!$('submit-modal').classList.contains('open')) {
      showToast(res.duplicate ? '该网页已在知识库中' : '网页已收录到知识库');
    }
    if (res.duplicate && !open) {
      showResult('url', false, `<strong>${escapeHtml(res.message || '该内容已在知识库中')}</strong>`);
      return;
    }
    const meta = res.duplicate ? '' : [
      (res.domains || []).join('、') || '综合法律',
      res.ai_summary_pending ? 'AI 摘要已安排在后台生成' : res.ai_summary ? 'AI 摘要' : '',
    ].filter(Boolean).join(' · ');
    showResult('url', true, `
      <div class="url-import-result">
        <div class="url-import-heading">
          <strong><svg class="reader-icon" width="17" height="17" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>${res.duplicate ? '已在知识库中' : '收录成功'}</strong>
          ${open}
        </div>
        <h4>${escapeHtml(res.title || url)}</h4>
        ${meta ? `<small>${escapeHtml(meta)}</small>` : ''}
        ${res.summary ? `<p>${escapeHtml(truncate(res.summary, 120))}</p>` : ''}
      </div>
    `);
    if (res.duplicate) return;
    refreshImportedSummary(res);
    loadArticles();
    loadStats();
    loadDomains();
    loadAuthors();
  } catch (e) {
    if (!(await isServerReachable(1500))) {
      enqueuePendingKnowledgeLink(url);
      $('url-input').value = '';
      showResult('url', true, `
        <strong>已加入待上传知识队列</strong><br>
        <span class="submit-result-detail">当前无法连接 Mac，恢复 Tailscale 后会自动收录。</span>
      `);
      showToast('链接已保存到待上传知识队列');
      return;
    }
    const aborted = e?.name === 'AbortError'
      || /fetch is aborted|aborted|aborterror/i.test(String(e?.message || ''));
    const message = aborted
      ? '超过 2 分钟未收到收录结果，请检查知识库和链接状态'
      : (e.message || '请稍后重试');
    showResult('url', false, `<strong>收录失败</strong><br>${escapeHtml(message)}`);
    if (!$('submit-modal').classList.contains('open')) showToast(`网页收录失败：${message}`, 'error');
  } finally {
    urlImportInProgress = false;
    $('btn-submit-url').disabled = false;
    $('btn-close-url-import').textContent = '取消';
    if ($('submit-modal').classList.contains('open') && $('submit-progress').contains(document.activeElement)) {
      ($('submit-result').querySelector('button') || $('url-input')).focus({ preventScroll: true });
    }
  }
}

async function toggleFeishuArticleSettings() {
  const panel = $('feishu-article-settings');
  if (!panel) return;
  const toggle = $('feishu-article-toggle');
  panel.hidden = !panel.hidden;
  toggle.setAttribute('aria-expanded', String(!panel.hidden));
  if (panel.hidden) return;
  toggle.scrollIntoView({ block: 'start' });
  const hint = $('feishu-article-settings-result');
  if (hint) hint.textContent = '正在读取已保存的设置…';
  try {
    const settings = await apiFetch('/api/articles/feishu-settings');
    $('feishu-article-app-id').value = settings.app_id || '';
    $('feishu-article-base-url').value = settings.base_url || '';
    $('feishu-article-form-url').value = settings.form_url || '';
    $('feishu-article-app-secret').placeholder = settings.app_secret_configured
      ? `已保存：${settings.app_secret_masked}（留空则不修改）`
      : '请输入 App Secret';
    if (hint) hint.textContent = settings.configured ? '已配置；系统启动后会自动同步。' : '请填写飞书应用和多维表格信息。';
  } catch (error) {
    if (hint) hint.textContent = `无法读取设置：${error.message}`;
  }
}

async function saveFeishuArticleSettings() {
  const hint = $('feishu-article-settings-result');
  if (hint) hint.textContent = '正在连接飞书并检查表单字段…';
  try {
    const result = await apiFetch('/api/articles/feishu-settings', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
        app_id: $('feishu-article-app-id').value.trim(),
        app_secret: $('feishu-article-app-secret').value.trim(),
        base_url: $('feishu-article-base-url').value.trim(),
        form_url: $('feishu-article-form-url').value.trim(), verify: true,
      }),
    });
    $('feishu-article-app-secret').value = '';
    if (hint) hint.textContent = result.verification?.message || '设置已保存。';
    showToast('飞书离线收录设置已保存');
  } catch (error) {
    if (hint) hint.textContent = `保存失败：${error.message}`;
  }
}

async function syncFeishuArticles() {
  const hint = $('feishu-article-settings-result');
  if (hint) hint.textContent = '正在同步飞书表单中的文章链接…';
  try {
    const result = await apiFetch('/api/articles/feishu-sync', { method: 'POST' });
    if (!result.ok) throw new Error(result.message || '同步未完成');
    if (hint) hint.textContent = `同步完成：新增 ${Number(result.imported || 0)} 篇，重复 ${Number(result.duplicate || 0)} 篇。`;
    showToast(`飞书文章同步完成：新增 ${Number(result.imported || 0)} 篇`);
    loadArticles(); loadStats(); loadDomains(); loadAuthors();
  } catch (error) {
    if (hint) hint.textContent = `同步失败：${error.message}`;
  }
}

async function openFeishuArticleForm() {
  try {
    const settings = await apiFetch('/api/articles/feishu-settings');
    const url = settings.form_url || settings.base_url;
    if (!url) { showToast('请先保存飞书表单链接', 'warning'); return; }
    window.open(url, '_blank', 'noopener');
  } catch (error) {
    showToast(error.message || '无法打开飞书表单', 'error');
  }
}

function showDocumentImportResult(source, res) {
  if (res.duplicate) {
    showResult(source, false, `<strong>${escapeHtml(res.message)}</strong>`);
    return;
  }
  const meta = [
    (res.domains || []).join('、') || '综合法律',
    res.ai_summary_pending ? 'AI 摘要正在后台生成' : res.ai_summary ? 'AI 摘要' : '',
    res.vision_used && '视觉模型识读', res.ocr_used && '扫描件 OCR', res.pdf_pages && '页面图片版',
  ].filter(Boolean).join(' · ');
  showResult(source, true, `
    <div class="url-import-result">
      <div class="url-import-heading"><strong>收录成功</strong></div>
      <h4>${escapeHtml(res.title)}</h4>
      <small>${escapeHtml(meta)}</small>
      ${res.summary ? `<p>${escapeHtml(truncate(res.summary, 120))}</p>` : ''}
    </div>
  `);
  refreshImportedSummary(res);
  loadArticles();
  loadStats();
  loadDomains();
  loadAuthors();
}

async function submitFile() {
  if ($('btn-submit-file').disabled) return;
  const file = $('file-input').files[0];
  if (!file) { $('file-drop-zone').focus(); showToast('请先选择文件', 'warning'); return; }
  const pdfImageMode = !!(($('pdf-image-mode')?.checked)) && /\.pdf$/i.test(file.name);
  showProgress('file', pdfImageMode
    ? `正在渲染 PDF 页面「${file.name}」…（保留原始排版，扫描页逐页识读）`
    : `正在解析文档「${file.name}」…（扫描页逐页识读，可能需要几分钟）`);
  try {
    const form = new FormData();
    form.append('file', file);
    if (pdfImageMode) form.append('pdf_image_mode', '1');
    // 扫描页逐页识读可能耗时较长。
    const res = await apiFetch('/api/submit/file', { method: 'POST', body: form, timeoutMs: 600000 });

    showDocumentImportResult('file', res);
  } catch (e) {
    showResult('file', false, `<strong>收录失败</strong><br>${escapeHtml(e.message)}`);
  }
}

async function submitLocalPath() {
  if ($('btn-submit-localpath').disabled) return;
  const path = $('localpath-input').value.trim();
  if (!path) { $('localpath-input').focus(); return; }
  showProgress('localpath', '正在读取并解析文件…（扫描页逐页识读，可能需要几分钟）');
  try {
    const form = new FormData();
    form.append('path', path);
    // 扫描页逐页识读可能耗时较长。
    const res = await apiFetch('/api/submit/localpath', { method: 'POST', body: form, timeoutMs: 600000 });

    showDocumentImportResult('localpath', res);
  } catch (e) {
    showResult('localpath', false, `<strong>收录失败</strong><br>${escapeHtml(e.message)}`);
  }
}
