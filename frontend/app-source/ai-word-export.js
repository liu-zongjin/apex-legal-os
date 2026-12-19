
const ASK_WORD_LAYOUT_OPTIONS = [
  {
    id: 'legal_standard', title: '标准法律文档', badge: '默认',
    description: 'A4；正文/二级标题仿宋_GB2312；一级标题黑体；24磅行距',
    previewTitle: '法律问答', previewSubtitle: '一、核心结论', previewClass: 'legal',
  },
  {
    id: 'court_document', title: '法院文书', badge: '',
    description: '仿宋三号、黑体标题、28磅行距、法院文书页边距',
    previewTitle: '民事答辩状', previewSubtitle: '答辩人：×××', previewClass: 'court',
  },
  {
    id: 'official_document', title: '党政公文', badge: '',
    description: '小标宋标题、仿宋三号、楷体二级标题、规范页边距',
    previewTitle: '×××单位', previewSubtitle: '〔2026〕1号', previewClass: 'official',
  },
  {
    id: 'law_firm_report', title: '律所报告', badge: '',
    description: '微软雅黑、清晰标题层级、蓝色强调、适合研究报告',
    previewTitle: '法律意见书', previewSubtitle: '致：××公司', previewClass: 'report',
  },
];

let askWordExportState = null;
let askWordCustomLayouts = [];
let askWordBuiltinNames = {};

const ASK_WORD_DEFAULT_CUSTOM_LAYOUT = {
  name: '我的法律文档', description: '自定义 Word 排版格式',
  page_size_cm: [21, 29.7], margins_cm: [3, 2.5, 2.5, 2.5],
  body_font: '仿宋_GB2312', body_size: 12,
  heading1_font: '黑体', heading1_size: 14, heading1_bold: true,
  heading2_font: '仿宋_GB2312', heading2_size: 12, heading2_bold: true,
  title_font: '黑体', title_size: 20,
  first_line_chars: 2, line_spacing: 24,
  body_before: 0, body_after: 12,
  heading1_before: 24, heading1_after: 12,
  heading2_before: 0, heading2_after: 12,
  accent: [0, 0, 0],
};

async function loadAskWordCustomLayouts() {
  const response = await fetch('/api/preferences/word-export-layouts');
  if (!response.ok) throw new Error('无法读取已保存的 Word 格式');
  const data = await response.json();
  askWordCustomLayouts = Array.isArray(data.layouts) ? data.layouts : [];
  askWordBuiltinNames = data.builtin_names && typeof data.builtin_names === 'object' ? data.builtin_names : {};
  return askWordCustomLayouts;
}

function askWordLayoutDescription(layout) {
  const margins = layout.margins_cm || [];
  return `页面 ${Number(layout.page_size_cm?.[0] || 21)}×${Number(layout.page_size_cm?.[1] || 29.7)}cm；${layout.body_font || '仿宋'}；${Number(layout.line_spacing || 24)}磅行距；页边距 ${margins.map(Number).join('/')}cm`;
}

function renderAskWordLayoutGrid(modal) {
  const grid = modal.querySelector('.ask-word-export-grid');
  const options = [
    ...ASK_WORD_LAYOUT_OPTIONS.map(item => ({ ...item, title: askWordBuiltinNames[item.id] || item.title, custom: false })),
    ...askWordCustomLayouts.map(item => ({
      ...item, custom: true, title: item.name, badge: '自定义',
      description: askWordLayoutDescription(item), previewTitle: item.name,
      previewSubtitle: '自定义排版', previewClass: 'custom',
    })),
  ];
  grid.innerHTML = options.map(option => `
    <div class="ask-word-layout-card${askWordExportState?.layout === option.id ? ' selected' : ''}" data-layout="${escapeAttr(option.id)}" role="button" tabindex="0" aria-pressed="${askWordExportState?.layout === option.id ? 'true' : 'false'}">
      <div class="ask-word-layout-copy">
        <strong>${escapeHtml(option.title)}${option.badge ? `<em>${escapeHtml(option.badge)}</em>` : ''}</strong>
        <small>${escapeHtml(option.description)}</small>
        <span class="ask-word-layout-selected">✓ 已选择</span>
        <span class="ask-word-layout-manage">
          ${option.custom ? `<button type="button" data-edit-layout="${escapeAttr(option.id)}">编辑</button><button type="button" data-delete-layout="${escapeAttr(option.id)}">删除</button>` : `<button type="button" data-rename-layout="${escapeAttr(option.id)}" data-current-name="${escapeAttr(option.title)}">重命名</button>`}
        </span>
      </div>
      <div class="ask-word-layout-preview ${escapeAttr(option.previewClass || 'custom')}">
        <b>${escapeHtml(option.previewTitle || option.title)}</b><i>${escapeHtml(option.previewSubtitle || 'Word 文档')}</i><span></span><span></span><span></span>
      </div>
    </div>`).join('');
}

function fillAskWordLayoutEditor(modal, layout = ASK_WORD_DEFAULT_CUSTOM_LAYOUT) {
  const form = modal.querySelector('.ask-word-layout-editor-form');
  const value = { ...ASK_WORD_DEFAULT_CUSTOM_LAYOUT, ...layout };
  form.dataset.layoutId = layout.id || '';
  const set = (name, inputValue) => {
    const field = form.elements.namedItem(name);
    if (!field) return;
    if (field.type === 'checkbox') field.checked = Boolean(inputValue);
    else field.value = inputValue;
  };
  ['name', 'body_font', 'body_size', 'heading1_font', 'heading1_size', 'heading2_font', 'heading2_size',
    'title_font', 'title_size', 'first_line_chars', 'line_spacing', 'body_before', 'body_after',
    'heading1_before', 'heading1_after', 'heading2_before', 'heading2_after', 'heading1_bold', 'heading2_bold']
    .forEach(key => set(key, value[key]));
  set('page_width', value.page_size_cm?.[0] ?? 21);
  set('page_height', value.page_size_cm?.[1] ?? 29.7);
  ['margin_top', 'margin_bottom', 'margin_left', 'margin_right'].forEach((key, index) => set(key, value.margins_cm?.[index] ?? [3, 2.5, 2.5, 2.5][index]));
  modal.querySelector('.ask-word-layout-editor-title').textContent = layout.id ? '编辑自定义格式' : '新建导出格式';
  modal.querySelector('.ask-word-layout-editor').hidden = false;
  form.elements.namedItem('name')?.focus();
}

function readAskWordLayoutEditor(modal) {
  const form = modal.querySelector('.ask-word-layout-editor-form');
  const number = name => Number(form.elements.namedItem(name).value);
  const text = name => String(form.elements.namedItem(name).value || '').trim();
  return {
    name: text('name'), description: '用户自定义 Word 排版格式',
    page_size_cm: [number('page_width'), number('page_height')],
    margins_cm: [number('margin_top'), number('margin_bottom'), number('margin_left'), number('margin_right')],
    body_font: text('body_font'), body_size: number('body_size'),
    heading1_font: text('heading1_font'), heading1_size: number('heading1_size'), heading1_bold: form.elements.namedItem('heading1_bold').checked,
    heading2_font: text('heading2_font'), heading2_size: number('heading2_size'), heading2_bold: form.elements.namedItem('heading2_bold').checked,
    title_font: text('title_font'), title_size: number('title_size'),
    first_line_chars: number('first_line_chars'), line_spacing: number('line_spacing'),
    body_before: number('body_before'), body_after: number('body_after'),
    heading1_before: number('heading1_before'), heading1_after: number('heading1_after'),
    heading2_before: number('heading2_before'), heading2_after: number('heading2_after'),
    accent: [0, 0, 0],
  };
}

function ensureAskWordExportModal() {
  let modal = document.getElementById('ask-word-export-modal');
  if (modal) return modal;
  modal = document.createElement('div');
  modal.id = 'ask-word-export-modal';
  modal.className = 'ask-word-export-modal';
  modal.hidden = true;
  modal.setAttribute('role', 'dialog');
  modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-labelledby', 'ask-word-export-title');
  modal.innerHTML = `
    <div class="ask-word-export-dialog">
      <div class="ask-word-export-header">
        <h3 id="ask-word-export-title">选择 Word 排版格式</h3>
        <button type="button" class="ask-word-export-close" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div class="ask-word-export-tip">
        选择格式后生成新的 Word 文件，不会修改当前回答。自定义格式保存后，可在所有 AI 增强页面重复使用。
      </div>
      <div class="ask-word-export-toolbar"><button type="button" class="ask-word-layout-create">＋ 新建导出格式</button></div>
      <div class="ask-word-export-grid"></div>
      <section class="ask-word-layout-editor" hidden>
        <div class="ask-word-layout-editor-head"><strong class="ask-word-layout-editor-title">新建导出格式</strong><button type="button" class="ask-word-layout-editor-hide">收起</button></div>
        <form class="ask-word-layout-editor-form">
          <div class="ask-word-field wide"><label>格式名称</label><input name="name" maxlength="40" required></div>
          <fieldset><legend>页面尺寸与页边距（厘米）</legend>
            <label>页面宽度<input name="page_width" type="number" min="10" max="50" step="0.1" required></label><label>页面高度<input name="page_height" type="number" min="10" max="50" step="0.1" required></label>
            <label>上边距<input name="margin_top" type="number" min="0.5" max="8" step="0.1" required></label><label>下边距<input name="margin_bottom" type="number" min="0.5" max="8" step="0.1" required></label><label>左边距<input name="margin_left" type="number" min="0.5" max="8" step="0.1" required></label><label>右边距<input name="margin_right" type="number" min="0.5" max="8" step="0.1" required></label>
          </fieldset>
          <fieldset><legend>字体与字号（磅）</legend>
            <label>文档标题字体<input name="title_font" required></label><label>文档标题字号<input name="title_size" type="number" min="8" max="54" step="0.5" required></label>
            <label>一级标题字体<input name="heading1_font" required></label><label>一级标题字号<input name="heading1_size" type="number" min="8" max="48" step="0.5" required></label><label class="check"><input name="heading1_bold" type="checkbox"> 一级标题加粗</label>
            <label>二级标题字体<input name="heading2_font" required></label><label>二级标题字号<input name="heading2_size" type="number" min="8" max="42" step="0.5" required></label><label class="check"><input name="heading2_bold" type="checkbox"> 二级标题加粗</label>
            <label>正文字体<input name="body_font" required></label><label>正文字号<input name="body_size" type="number" min="8" max="36" step="0.5" required></label>
          </fieldset>
          <fieldset><legend>缩进、行距与段落间距（磅）</legend>
            <label>正文首行缩进（字符）<input name="first_line_chars" type="number" min="0" max="10" step="0.5" required></label><label>固定行距<input name="line_spacing" type="number" min="10" max="72" step="0.5" required></label>
            <label>正文段前<input name="body_before" type="number" min="0" max="72" step="0.5" required></label><label>正文段后<input name="body_after" type="number" min="0" max="72" step="0.5" required></label>
            <label>一级标题段前<input name="heading1_before" type="number" min="0" max="72" step="0.5" required></label><label>一级标题段后<input name="heading1_after" type="number" min="0" max="72" step="0.5" required></label>
            <label>二级标题段前<input name="heading2_before" type="number" min="0" max="72" step="0.5" required></label><label>二级标题段后<input name="heading2_after" type="number" min="0" max="72" step="0.5" required></label>
          </fieldset>
          <div class="ask-word-layout-editor-actions"><button type="button" class="ask-word-layout-editor-cancel">取消</button><button type="submit">保存格式</button></div>
        </form>
      </section>
      <fieldset class="ask-word-destination" hidden><legend>保存位置</legend><label><input type="radio" name="ask-word-destination" value="case"> <span data-case-label>绑定的案件文件夹</span></label><label><input type="radio" name="ask-word-destination" value="other"> 选择其他位置</label></fieldset>
      <div class="ask-word-export-footer">
        <span>输出格式：.docx · 所选页面尺寸 · 自动页码</span>
        <div><button type="button" class="ask-word-export-cancel">取消</button><button type="button" class="ask-word-export-confirm">生成 Word</button></div>
      </div>
    </div>`;
  const grid = modal.querySelector('.ask-word-export-grid');
  grid.addEventListener('click', event => {
    const renameButton = event.target.closest('[data-rename-layout]');
    if (renameButton) {
      event.stopPropagation();
      const name = prompt('请输入新的格式名称', renameButton.dataset.currentName || '');
      if (name === null) return;
      fetch(`/api/preferences/word-export-layouts/builtin/${encodeURIComponent(renameButton.dataset.renameLayout)}/name`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: name.trim() }),
      }).then(async response => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || '重命名失败');
        await loadAskWordCustomLayouts(); renderAskWordLayoutGrid(modal); showToast('系统格式名称已更新', 'success');
      }).catch(error => showToast(error.message || '重命名失败', 'error'));
      return;
    }
    const editButton = event.target.closest('[data-edit-layout]');
    if (editButton) {
      event.stopPropagation();
      const layout = askWordCustomLayouts.find(item => item.id === editButton.dataset.editLayout);
      if (layout) fillAskWordLayoutEditor(modal, layout);
      return;
    }
    const deleteButton = event.target.closest('[data-delete-layout]');
    if (deleteButton) {
      event.stopPropagation();
      if (!confirm('确定删除这个自定义 Word 格式吗？')) return;
      fetch(`/api/preferences/word-export-layouts/${encodeURIComponent(deleteButton.dataset.deleteLayout)}`, { method: 'DELETE' })
        .then(response => { if (!response.ok) throw new Error('删除失败'); return loadAskWordCustomLayouts(); })
        .then(() => { if (askWordExportState?.layout === deleteButton.dataset.deleteLayout) askWordExportState.layout = 'legal_standard'; renderAskWordLayoutGrid(modal); showToast('已删除自定义格式', 'success'); })
        .catch(error => showToast(error.message || '删除失败', 'error'));
      return;
    }
    const card = event.target.closest('[data-layout]');
    if (!card) return;
    modal.querySelectorAll('[data-layout]').forEach(item => {
      const selected = item === card;
      item.classList.toggle('selected', selected);
      item.setAttribute('aria-pressed', selected ? 'true' : 'false');
    });
    if (askWordExportState) askWordExportState.layout = card.dataset.layout;
  });
  grid.addEventListener('keydown', event => {
    if ((event.key === 'Enter' || event.key === ' ') && event.target.matches('[data-layout]')) event.target.click();
  });
  modal.querySelector('.ask-word-layout-create').addEventListener('click', () => fillAskWordLayoutEditor(modal));
  const hideEditor = () => { modal.querySelector('.ask-word-layout-editor').hidden = true; };
  modal.querySelector('.ask-word-layout-editor-hide').addEventListener('click', hideEditor);
  modal.querySelector('.ask-word-layout-editor-cancel').addEventListener('click', hideEditor);
  modal.querySelector('.ask-word-layout-editor-form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    if (!form.reportValidity()) return;
    const id = form.dataset.layoutId;
    const response = await fetch(`/api/preferences/word-export-layouts${id ? `/${encodeURIComponent(id)}` : ''}`, {
      method: id ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(readAskWordLayoutEditor(modal)),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) { showToast(data.detail || '保存格式失败', 'error'); return; }
    await loadAskWordCustomLayouts();
    askWordExportState.layout = data.layout.id;
    hideEditor();
    renderAskWordLayoutGrid(modal);
    showToast('Word 格式已保存，可在所有 AI 增强页面使用', 'success');
  });
  const close = () => closeAskWordExportModal();
  modal.querySelector('.ask-word-export-close').addEventListener('click', close);
  modal.querySelector('.ask-word-export-cancel').addEventListener('click', close);
  modal.addEventListener('click', event => { if (event.target === modal) close(); });
  modal.querySelector('.ask-word-export-confirm').addEventListener('click', async () => {
    const state = askWordExportState;
    if (!state) return;
    const destination = modal.querySelector('input[name="ask-word-destination"]:checked')?.value || 'other';
    closeAskWordExportModal();
    if (state.kind === 'research-single') await exportResearchQuestion(state.targetId, 'docx', state.buttonEl, state.layout);
    else if (state.kind === 'research-all') await exportAllResearchQuestions(state.targetId, 'docx', state.buttonEl, state.layout);
    else await exportAskAnswer(state.messageId, 'docx', state.buttonEl, state.layout, null, destination);
  });
  document.body.appendChild(modal);
  return modal;
}

async function openAskWordExportModal(messageId, buttonEl) {
  const modal = ensureAskWordExportModal();
  askWordExportState = { kind: 'ask', messageId, buttonEl, layout: 'legal_standard' };
  const record = loadAskHistory().find(item => item.id === messageId && item.role === 'ai');
  const caseId = Number(record?.caseLink?.caseId || record?.askContext?.files?.caseId || record?.askContext?.caseId || record?.focus_case_id || record?.case_id || 0);
  const destination = modal.querySelector('.ask-word-destination');
  destination.hidden = false;
  const caseOption = destination.querySelector('[value="case"]');
  caseOption.disabled = !(caseId > 0);
  destination.querySelector('[data-case-label]').textContent = caseId > 0 ? `绑定的案件文件夹 · ${record?.caseLink?.caseTitle || record?.askContext?.files?.caseTitle || '当前案件'}` : '绑定的案件文件夹（当前回答未关联案件）';
  destination.querySelector(`[value="${caseId > 0 ? 'case' : 'other'}"]`).checked = true;
  try { await loadAskWordCustomLayouts(); } catch (error) { showToast(error.message, 'error'); }
  renderAskWordLayoutGrid(modal);
  modal.querySelector('.ask-word-layout-editor').hidden = true;
  modal.hidden = false;
  requestAnimationFrame(() => modal.classList.add('open'));
  modal.querySelector('[data-layout]')?.focus();
}

async function openResearchWordExportModal(scope, targetId, buttonEl) {
  if (!targetId) { showToast('未找到可导出的问答记录', 'error'); return; }
  const modal = ensureAskWordExportModal();
  modal.querySelector('.ask-word-destination').hidden = true;
  askWordExportState = { kind: scope === 'all' ? 'research-all' : 'research-single', targetId, buttonEl, layout: 'legal_standard' };
  try { await loadAskWordCustomLayouts(); } catch (error) { showToast(error.message, 'error'); }
  renderAskWordLayoutGrid(modal);
  modal.querySelector('.ask-word-layout-editor').hidden = true;
  modal.hidden = false;
  requestAnimationFrame(() => modal.classList.add('open'));
  modal.querySelector('[data-layout]')?.focus();
}

function closeAskWordExportModal() {
  const modal = document.getElementById('ask-word-export-modal');
  if (!modal) return;
  modal.classList.remove('open');
  modal.hidden = true;
  askWordExportState = null;
}

function renderAskArtifacts(container, record) {
  for (const artifact of (record.artifacts || []).slice(0, 8)) {
    if (!['html', 'svg', 'md', 'txt', 'csv', 'json'].includes(artifact.format)) continue;
    const card = document.createElement('section');
    card.className = 'ask-artifact-card';
    const header = document.createElement('div');
    header.className = 'ask-artifact-header';
    const name = document.createElement('strong');
    name.textContent = artifact.filename;
    header.appendChild(name);
    const download = document.createElement('button');
    download.type = 'button';
    download.className = 'btn-secondary';
    download.textContent = `下载 ${artifact.format.toUpperCase()}`;
    download.addEventListener('click', () => exportAskAnswer(record.id, artifact.format, download, 'legal_standard', artifact.index));
    header.appendChild(download);
    if (['md', 'txt'].includes(artifact.format)) {
      const word = document.createElement('button');
      word.type = 'button';
      word.className = 'btn-secondary';
      word.textContent = '下载 Word';
      word.addEventListener('click', () => exportAskAnswer(record.id, 'docx', word, 'legal_standard', artifact.index));
      header.appendChild(word);
    }
    card.appendChild(header);
    if (['html', 'svg'].includes(artifact.format)) {
      const preview = document.createElement('iframe');
      preview.className = 'ask-artifact-preview';
      preview.title = `预览：${artifact.filename}`;
      preview.setAttribute('sandbox', '');
      preview.setAttribute('referrerpolicy', 'no-referrer');
      preview.setAttribute('loading', 'lazy');
      const policy = '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:; font-src data:; form-action \'none\'; base-uri \'none\'">';
      // Preserve original download bytes; only the embedded preview is inert.
      const parsed = new DOMParser().parseFromString(artifact.content || '', 'text/html');
      parsed.querySelectorAll('script,iframe,frame,frameset,object,embed,base,meta[http-equiv],link,form').forEach(node => node.remove());
      parsed.querySelectorAll('a,area').forEach(node => { node.removeAttribute('href'); node.removeAttribute('target'); });
      const source = parsed.documentElement.outerHTML;
      preview.srcdoc = artifact.format === 'svg'
        ? `<!doctype html><html><head>${policy}<style>body{margin:0;min-height:280px;display:grid;place-items:center;background:white}svg{max-width:100%;max-height:280px}</style></head><body>${source}</body></html>`
        : `<!doctype html><html><head>${policy}</head><body>${source}</body></html>`;
      card.appendChild(preview);
    }
    const details = document.createElement('details');
    const summary = document.createElement('summary');
    summary.textContent = '查看文件内容';
    const code = document.createElement('pre');
    code.textContent = artifact.content || '';
    details.append(summary, code);
    card.appendChild(details);
    container.appendChild(card);
  }
}

async function exportAskAnswer(messageId, format, buttonEl, layout = 'legal_standard', artifactIndex = null, destination = 'other', caseReport = null) {
  const originalText = buttonEl?.textContent || '';
  if (buttonEl) {
    buttonEl.disabled = true;
    buttonEl.textContent = '导出中...';
  }
  try {
    // 回答会先渲染、再异步持久化。导出前强制保存当前内存快照，避免用户
    // 在写库尚未完成时点击导出而得到“未找到对应的 AI 回答”。这也能修复
    // 因服务短暂重载而留在页面内存、尚未落库的回答。
    const history = loadAskHistory().slice();
    const record = history.find(item => item.id === messageId && item.role === 'ai');
    if (!record) throw new Error('当前页面中未找到对应的 AI 回答');
    const caseId = Number(record.caseLink?.caseId || record.askContext?.files?.caseId || record.askContext?.caseId || record.focus_case_id || record.case_id || 0);
    if (record.askContext?.type === 'case_database' || askContext?.type === 'case_database') {
      record.content = cleanCaseAiContent(record.content);
    }
    await saveAskHistory(history);

    const exportParams = new URLSearchParams({ format });
    if (Number.isInteger(artifactIndex)) exportParams.set('artifact_index', artifactIndex);
    if (format === 'docx') exportParams.set('layout', layout);
    const route = `/api/ai-ask/messages/${encodeURIComponent(messageId)}/`
      + (caseReport ? 'case-report' : 'export?' + exportParams.toString());
    const options = caseReport ? {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(caseReport)} : {};
    const download = () => ApexDownloads.fetch(route, options, {case_id:caseId});
    let response = await download();
    // 极少数情况下数据库连接刚恢复，立即重试一次即可读取刚保存的记录。
    if (response.status === 404) {
      await saveAskHistory(history);
      response = await download();
    }
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail || `导出失败（${response.status}）`);
    }
    const blob = await readExportBlob(response, format);
    if (format === 'docx' && destination === 'case') {
      if (!caseId) throw new Error('当前回答未关联案件，请选择其他保存位置');
      const saved = await ApexDownloads.saveBlobToCase(blob, caseId);
      showToast(`已保存到案件文件夹：${saved.destination}`, 'success');
      return true;
    }
    const disposition = response.headers.get('Content-Disposition') || '';
    const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
    const filename = utf8Match ? decodeURIComponent(utf8Match[1]) : `AI法律问答.${format}`;
    const url = ApexDownloads.objectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    showToast(`已导出 ${format === 'docx' ? 'Word' : format.toUpperCase()} 文件`, 'success');
    return true;
  } catch (error) {
    showToast(error.message || '导出失败', 'error');
    return false;
  } finally {
    if (buttonEl) {
      buttonEl.disabled = false;
      buttonEl.textContent = originalText;
    }
  }
}
