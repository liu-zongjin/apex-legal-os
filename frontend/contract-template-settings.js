(() => {
  const byId = id => document.getElementById(id);
  const section = byId('settings-section-contract-template');
  if (!section) return;

  const base = '/api/contract-templates';
  const upload = byId('contract-template-upload');
  const uploadButton = byId('contract-template-upload-button');
  const restore = byId('contract-template-restore');
  const retry = byId('contract-template-retry');
  const list = byId('contract-template-setting-list');
  const defaultName = byId('contract-default-setting-name');
  const status = byId('contract-template-setting-status');
  const form = byId('contract-template-mapping-form');
  const title = byId('contract-template-mapping-title');
  const rowList = byId('contract-template-mapping-rows');
  const formStatus = byId('contract-template-mapping-status');
  const warnings = byId('contract-template-warnings');
  const confirm = byId('contract-template-confirm');
  const cancel = byId('contract-template-cancel');
  const manual = byId('contract-template-manual');
  const paragraphSearch = byId('contract-template-paragraph-search');
  const paragraphList = byId('contract-template-paragraphs');
  const paragraphDetail = byId('contract-template-paragraph-detail');
  const paragraphText = byId('contract-template-paragraph-text');

  let busy = false;
  let templateList = null;
  let review = null;
  let selectedParagraph = null;
  let paragraphPage = 0;
  let openChoice = null;
  let returnFocus = null;
  let lastFirmBrand;

  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (className) node.className = className;
    return node;
  }

  function button(text, action) {
    const node = element('button', text, 'settings-logo-reset-button');
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
  }

  async function request(path = '', options = {}) {
    const response = await fetch(base + path, {cache: 'no-store', ...options});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `请求失败（${response.status}）`);
    return data;
  }

  function write(path, data) {
    return request(path, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(data)});
  }

  function errorText(error) {
    return error instanceof TypeError ? '请检查与 Stella 的连接后重试。' : error.message;
  }

  function relayToCaseFrames(type) {
    document.querySelectorAll('iframe[src^="/case-manager?"]').forEach(frame => {
      frame.contentWindow?.postMessage({type}, location.origin);
    });
  }

  function notifyDefaultChanged() {
    relayToCaseFrames('apex:contract-template-changed');
    try { localStorage.setItem('stella.contract-template.changed', String(Date.now())); } catch (_) { /* Storage may be unavailable. */ }
  }

  function updateControls() {
    const reviewing = Boolean(review);
    upload.disabled = uploadButton.disabled = restore.disabled = busy || reviewing;
    for (const control of list.querySelectorAll('button')) control.disabled = busy || reviewing;
    for (const control of form.querySelectorAll('button, input')) control.disabled = busy || control.dataset.unavailable === 'true';
    confirm.disabled = busy || !review?.rows.length;
  }

  function setBusy(value) {
    busy = value;
    section.setAttribute('aria-busy', String(value));
    updateControls();
  }

  function renderList(data) {
    templateList = data;
    const current = data.default_template;
    defaultName.textContent = current?.name || '内置委托代理合同';
    restore.hidden = current?.kind !== 'custom';
    const templates = (data.items || []).filter(item => item.kind !== 'builtin' && Number(item.id) > 0);
    list.replaceChildren(...templates.map(template => {
      const row = element('li');
      const copy = element('div');
      const isDefault = Number(current?.id) === Number(template.id);
      const ready = template.analysis_status === 'ready' && !template.needs_review;
      const states = [template.version > 1 ? `第 ${template.version} 版` : '', isDefault ? '当前默认' : '', ready ? '已确认' : '待审核'];
      copy.append(element('strong', template.name || template.original_filename), element('small', states.filter(Boolean).join(' · ')));
      const action = button(ready ? '编辑映射' : '审核映射', () => openReview(template, action));
      action.setAttribute('aria-label', `${action.textContent} ${template.name || template.original_filename}`);
      row.append(copy, action);
      return row;
    }));
    list.hidden = !templates.length || Boolean(review);
    updateControls();
  }

  async function loadList(message = '') {
    try {
      renderList(await request());
      status.textContent = message;
      retry.hidden = true;
    } catch (error) {
      if (!templateList) defaultName.textContent = '读取失败';
      status.textContent = `${message}暂时无法读取模板列表。${errorText(error)}`;
      retry.hidden = false;
    }
  }

  function showSavedDefault(result) {
    const {default_template: current, template} = result;
    if (!current) return;
    const items = templateList?.items || [];
    const updated = template ? [{...template, needs_review: false}, ...items.filter(item => item.id !== template.id)] : items;
    renderList({items: updated, default_template: current});
  }

  async function reload() {
    if (busy || review) return;
    setBusy(true);
    status.textContent = '正在读取合同模板…';
    try { await loadList(); } finally { setBusy(false); }
  }

  function position(locator = {}) {
    const scope = {body: '正文', header: '页眉', footer: '页脚', footnotes: '脚注', endnotes: '尾注'}[locator.scope] || '文档';
    const region = [scope, locator.context].filter(Boolean).join(' · ');
    return Number.isInteger(locator.paragraph) ? `${region}第 ${locator.paragraph + 1} 段` : region;
  }

  function closeChoice() {
    if (!openChoice) return;
    openChoice.trigger.setAttribute('aria-expanded', 'false');
    openChoice.panel.remove();
    openChoice = null;
  }

  function rowChoice(item, trigger, update) {
    const wasOpen = openChoice?.trigger === trigger;
    closeChoice();
    if (wasOpen) return;
    const panel = element('div', '', 'settings-contract-choices');
    const options = element('div', '', 'settings-contract-actions');
    const fields = Object.entries(review.fields).filter(([key]) => {
      if (item.fill_type === 'replace_image') return key === 'firm.logo';
      return !item.locator?.checkbox || /^engagement\.(authorization|fee_plan|matter_kind)\./.test(key);
    });
    const search = element('input', '', 'pc-security-input');
    search.type = 'search';
    search.placeholder = '搜索合同字段';
    search.setAttribute('aria-label', search.placeholder);
    const choose = key => {
      item.semantic_key = key;
      item.confirmed = true;
      if (!key) item.required = false;
      closeChoice();
      update();
      formStatus.textContent = '';
      trigger.focus();
    };
    function showOptions() {
      const query = search.value.trim().toLowerCase();
      options.replaceChildren(...fields.filter(([key, info]) => `${info.label} ${key}`.toLowerCase().includes(query)).map(([key, info]) => button(info.label, () => choose(key))));
      if (!options.childElementCount) options.append(element('span', '没有匹配的字段', 'settings-contract-note'));
    }
    search.addEventListener('input', showOptions);
    search.addEventListener('keydown', event => { if (event.key === 'Enter') event.preventDefault(); });
    panel.addEventListener('keydown', event => {
      if (event.key !== 'Escape') return;
      event.stopPropagation();
      closeChoice();
      trigger.focus();
    });
    panel.append(search, options);
    options.after(button('保留模板原文', () => choose('')));
    showOptions();
    trigger.closest('.settings-contract-row').append(panel);
    trigger.setAttribute('aria-expanded', 'true');
    openChoice = {trigger, panel};
    search.focus();
  }

  function mappingRow(item) {
    const row = element('div', '', 'settings-contract-row');
    const place = element('strong', position(item.locator), 'settings-contract-position');
    const source = item.locator?.source || '';
    const anchor = item.token_text || (item.fill_type === 'replace_image' ? '现有图片' : item.fill_type === 'insert_text' ? '段末填入' : '空白位置');
    const excerpt = element('span', source || anchor, 'settings-contract-excerpt');
    const actions = element('div', '', 'settings-contract-row-actions');
    const change = button('', () => rowChoice(item, change, update));
    change.setAttribute('aria-expanded', 'false');
    const label = element('label');
    const required = element('input');
    required.type = 'checkbox';
    required.checked = Boolean(item.required);
    required.addEventListener('change', () => { item.required = required.checked; });
    label.append(required, '导出前必填');
    function update() {
      const mapped = review.fields[item.semantic_key]?.label;
      change.textContent = item.confirmed ? mapped || '保留模板原文' : mapped ? `待确认 · ${mapped}` : '选择填充字段';
      required.dataset.unavailable = String(!item.confirmed || !mapped);
      required.disabled = busy || required.dataset.unavailable === 'true';
      required.checked = Boolean(item.required);
    }
    actions.append(change, label);
    row.append(place, excerpt);
    if (source && source !== anchor) row.append(element('span', `填充位置 · ${anchor}`, 'settings-contract-position'));
    row.append(actions);
    update();
    return {item, row, change};
  }

  function renderParagraphs() {
    const query = paragraphSearch.value.trim().toLowerCase();
    const matches = review.paragraphs.filter(paragraph => !query || `${position(paragraph.locator)} ${paragraph.text}`.toLowerCase().includes(query));
    const from = paragraphPage * 20;
    paragraphList.replaceChildren(...matches.slice(from, from + 20).map(paragraph => {
      const excerpt = paragraph.text.length > 120 ? `${paragraph.text.slice(0, 120)}…` : paragraph.text;
      const action = button(`${position(paragraph.locator)} · ${excerpt || '空段落'}`, () => selectParagraph(paragraph, action));
      action.setAttribute('aria-pressed', String(selectedParagraph === paragraph));
      return action;
    }));
    if (!matches.length) paragraphList.append(element('span', '没有匹配的段落', 'settings-contract-note'));
    if (matches.length > 20) {
      const pagination = element('div', '', 'settings-contract-actions');
      const changePage = page => {
        paragraphPage = page;
        selectedParagraph = null;
        paragraphDetail.hidden = true;
        renderParagraphs();
        paragraphList.querySelector('button')?.focus();
      };
      const previous = button('上一页', () => changePage(paragraphPage - 1));
      const next = button('下一页', () => changePage(paragraphPage + 1));
      previous.disabled = !paragraphPage;
      next.disabled = from + 20 >= matches.length;
      previous.dataset.unavailable = String(previous.disabled);
      next.dataset.unavailable = String(next.disabled);
      pagination.append(previous, element('span', `${from + 1}–${Math.min(from + 20, matches.length)} / ${matches.length} 段`, 'settings-contract-note'), next);
      paragraphList.append(pagination);
    }
  }

  function selectParagraph(paragraph, action) {
    selectedParagraph = paragraph;
    paragraphList.querySelector('[aria-pressed="true"]')?.setAttribute('aria-pressed', 'false');
    action.setAttribute('aria-pressed', 'true');
    paragraphDetail.hidden = false;
    paragraphText.value = paragraph.text;
    paragraphText.focus();
    paragraphText.setSelectionRange(0, 0);
  }

  function addManualMapping(insert) {
    if (busy || !selectedParagraph) return;
    const {text, locator} = selectedParagraph;
    const start = insert ? text.length : paragraphText.selectionStart;
    const end = insert ? start : paragraphText.selectionEnd;
    if (!insert && (start === end || !text.slice(start, end).trim())) {
      formStatus.textContent = '请在段落中选中要替换的文字。';
      paragraphText.focus();
      return;
    }
    const row = mappingRow({
      semantic_key: '', label: '手动标注',
      locator: {...locator, start: [...text.slice(0, start)].length, end: [...text.slice(0, end)].length},
      fill_type: insert ? 'insert_text' : 'replace_text', token_text: text.slice(start, end),
      required: false, confirmed: false, confidence: 1,
    });
    review.rows.push(row);
    rowList.append(row.row);
    formStatus.textContent = '';
    updateControls();
    row.change.focus();
    row.change.click();
  }

  function renderReview(template, data) {
    review = {
      id: template.id,
      revision: data.structure?.mapping_revision,
      fields: data.semantic_fields || {},
      paragraphs: data.structure?.paragraphs || [],
      rows: [],
    };
    title.textContent = template.name || template.original_filename || '审核合同模板';
    const items = (data.items || data.mappings || []).map(item => ({
      ...item,
      confirmed: item.confirmed || (template.analysis_status === 'ready' && !item.semantic_key),
    }));
    review.rows = items.map(mappingRow);
    rowList.replaceChildren(...review.rows.map(entry => entry.row));
    const notes = Array.isArray(data.warnings) ? data.warnings : [];
    warnings.replaceChildren(...notes.map(text => element('li', text)));
    warnings.hidden = !notes.length;
    manual.hidden = !review.paragraphs.length;
    manual.open = !items.length && !manual.hidden;
    paragraphDetail.hidden = true;
    selectedParagraph = null;
    paragraphSearch.value = '';
    paragraphPage = 0;
    renderParagraphs();
    formStatus.textContent = items.length ? '' : '没有识别到稳定的填充位置。可手动标注，或在 Word 中添加占位符后重新上传。';
    list.hidden = true;
    form.hidden = false;
    updateControls();
    title.focus();
  }

  function endReview() {
    closeChoice();
    review = null;
    selectedParagraph = null;
    rowList.replaceChildren();
    paragraphList.replaceChildren();
    form.hidden = true;
    if (templateList) list.hidden = !list.childElementCount;
    updateControls();
    if (!busy) (returnFocus?.isConnected ? returnFocus : uploadButton).focus();
  }

  async function readReview(template) {
    const analyze = template.needs_review || !['ready', 'review'].includes(template.analysis_status);
    const data = analyze ? await request(`/${template.id}/analyze`, {method: 'POST'}) : await request(`/${template.id}/mappings`);
    renderReview({...template, ...data.template}, data);
    status.textContent = '';
  }

  async function openReview(template, trigger) {
    if (busy || review) return;
    setBusy(true);
    returnFocus = trigger;
    status.textContent = '正在读取模板字段…';
    try { await readReview(template); }
    catch (error) { status.textContent = `无法读取模板字段。${errorText(error)}`; }
    finally { setBusy(false); }
  }

  uploadButton.addEventListener('click', () => upload.click());
  upload.addEventListener('change', async () => {
    const file = upload.files?.[0];
    upload.value = '';
    if (!file || busy || review) return;
    if (!/\.docx$/i.test(file.name) || file.size > 20 * 1024 * 1024) {
      status.textContent = '请选择 20 MB 以内的 .docx 文件。';
      return;
    }
    setBusy(true);
    returnFocus = uploadButton;
    status.textContent = '正在上传并识别 Word 模板…';
    let template;
    try {
      const body = new FormData();
      body.append('file', file);
      const name = file.name.replace(/\.docx$/i, '').trim();
      template = await request(`?name=${encodeURIComponent(name)}`, {method: 'POST', body});
      await readReview(template);
      await loadList();
    } catch (error) {
      const message = `${template ? '文件已上传，字段识别未完成。' : '上传模板失败。'}${errorText(error)}`;
      if (template) await loadList(message);
      else status.textContent = message;
    } finally { setBusy(false); }
  });

  restore.addEventListener('click', async () => {
    if (busy || review) return;
    setBusy(true);
    status.textContent = '正在切换默认模板…';
    try {
      const result = await write('/default', {template_id: null});
      showSavedDefault(result);
      notifyDefaultChanged();
      await loadList('已切回内置委托代理合同模板。');
    } catch (error) { status.textContent = `切换失败。${errorText(error)}`; }
    finally {
      setBusy(false);
      if (restore.hidden) uploadButton.focus();
    }
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !review) return;
    const pending = review.rows.find(entry => !entry.item.confirmed);
    if (pending) {
      formStatus.textContent = '还有未确认的填充位置。请选择对应字段或保留模板原文。';
      pending.change.focus();
      pending.change.scrollIntoView({block: 'center'});
      return;
    }
    const items = review.rows.map(({item}) => item);
    if (!items.some(item => item.semantic_key)) {
      formStatus.textContent = '请至少确认一处要由 Stella 填充的字段。';
      return;
    }
    setBusy(true);
    formStatus.textContent = '正在保存并启用模板…';
    try {
      const result = await write(`/${review.id}/mappings`, {items, mapping_revision: review.revision, make_default: true});
      notifyDefaultChanged();
      endReview();
      showSavedDefault(result);
      await loadList('映射已确认。以后生成委托代理合同时，将默认使用此模板。');
    } catch (error) { formStatus.textContent = `保存失败。${errorText(error)}`; }
    finally {
      setBusy(false);
      if (!review) uploadButton.focus();
    }
  });

  section.addEventListener('settings:opened', reload);
  section.addEventListener('settings:closed', closeChoice);
  retry.addEventListener('click', reload);
  cancel.addEventListener('click', endReview);
  paragraphSearch.addEventListener('input', () => {
    selectedParagraph = null;
    paragraphDetail.hidden = true;
    paragraphPage = 0;
    renderParagraphs();
  });
  paragraphSearch.addEventListener('keydown', event => { if (event.key === 'Enter') event.preventDefault(); });
  byId('contract-template-replace-text').addEventListener('click', () => addManualMapping(false));
  byId('contract-template-insert-text').addEventListener('click', () => addManualMapping(true));

  function openSettings() {
    window.openSettingsModal?.('appearance');
    window.SettingsAccordion?.open(section);
    requestAnimationFrame(() => section.scrollIntoView({block: 'start', behavior: 'instant'}));
  }

  window.addEventListener('message', event => {
    if (event.origin !== location.origin || event.data?.type !== 'apex:open-contract-template-settings') return;
    const frames = document.querySelectorAll('iframe[src^="/case-manager?"]');
    if (Array.from(frames).some(frame => frame.contentWindow === event.source)) openSettings();
  });
  window.addEventListener('apex:appearance-changed', () => {
    const profile = window.ApexAppearance?.profile;
    if (!profile) return;
    const firm = Object.entries(profile).filter(([key]) => key.startsWith('firm_'));
    if (lastFirmBrand && firm.some(([key, value]) => lastFirmBrand[key] !== value)) relayToCaseFrames('apex:appearance-changed');
    lastFirmBrand = Object.fromEntries(firm);
  });
  if (new URLSearchParams(location.search).get('settings') === 'contract-template') openSettings();
})();
