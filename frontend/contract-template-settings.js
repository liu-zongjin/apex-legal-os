(() => {
  const byId = id => document.getElementById(id);
  const section = byId('settings-section-contract-template');
  if (!section) return;

  const base = '/api/contract-templates';
  const upload = byId('contract-template-upload');
  const uploadButton = byId('contract-template-upload-button');
  const restore = byId('contract-template-restore');
  const retry = byId('contract-template-retry');
  const library = byId('contract-template-library');
  const list = byId('contract-template-setting-list');
  const defaultName = byId('contract-default-setting-name');
  const status = byId('contract-template-setting-status');
  const form = byId('contract-template-mapping-form');
  const title = byId('contract-template-mapping-title');
  const formStatus = byId('contract-template-mapping-status');
  const warnings = byId('contract-template-warnings');
  const confirm = byId('contract-template-confirm');
  const cancel = byId('contract-template-cancel');
  const editView = byId('contract-template-edit-view');
  const wordView = byId('contract-template-word-view');
  const editPanel = byId('contract-template-edit-panel');
  const wordPanel = byId('contract-template-preview-panel');
  const canvas = byId('contract-template-document');
  const inspector = byId('contract-template-inspector');
  const count = byId('contract-template-mapping-count');
  const nextField = byId('contract-template-next-field');
  const addField = byId('contract-template-add-field');
  const previewStatus = byId('contract-template-preview-status');
  const previewFrame = byId('contract-template-preview-frame');
  const previewDownload = byId('contract-template-preview-download');

  let busy = false;
  let templateList = null;
  let review = null;
  let selected = null;
  let textSelection = null;
  let previewRequest = null;
  let returnFocus = null;
  let lastFirmBrand;

  const examples = {
    'case.title': '示例买卖合同纠纷', 'case.type': '买卖合同纠纷', 'case.stage': '一审',
    'case.number': '（2026）示01民初123号', 'case.court': '示例市人民法院', 'case.subject_amount': '100,000元',
    'client.name': '示例科技有限公司', 'client.identity_code': '000000000000000000',
    'client.address': '示例市示例路1号', 'client.email': 'client@example.com',
    'client.legal_representative': '张示例', 'client.phone': '000-00000000',
    'client.details': '示例科技有限公司（统一社会信用代码：000000000000000000，法定代表人：张示例）',
    'client.legal_representative_title': '执行董事', 'client.contact_person': '李示例',
    'opponents.names': '示例商贸有限公司',
    'firm.name': '示例律师事务所', 'firm.address': '示例市示例路2号',
    'firm.credit_code': '000000000000000000', 'firm.bank': '示例银行营业部',
    'firm.account': '0000 0000 0000 0000', 'firm.phone': '000-00000000',
    'firm.code': '示律', 'firm.logo': '律所标识（示例）',
    'engagement.lawyers': '陈示例', 'engagement.lawyer_phones': '000-00000000',
    'engagement.scope': '代理本案一审诉讼', 'engagement.entrust_role': '原告',
    'engagement.background_matter': '与示例商贸有限公司的买卖合同纠纷',
    'engagement.background_stage': '一审', 'engagement.matter_label': '案件',
    'engagement.fee_type': '固定收费', 'engagement.fee_amount': '10,000元',
    'engagement.payment_terms': '合同签署后五日内支付。',
    'engagement.authorization': '代为调查取证、参加庭审及签收法律文书。',
    'engagement.authority_lines': '代为调查取证；\n代为签收法律文书。',
    'engagement.fee_clause': '律师服务费为人民币10,000元，合同签署后五日内支付。',
    'engagement.fee_plan': 'fixed', 'engagement.fee_base_amount': '10,000',
    'engagement.fee_stage_items': '一审10,000元，二审5,000元',
    'engagement.fee_risk_items': '按实际回款金额的5%计费', 'engagement.risk_rate': '5',
    'engagement.copies': '2', 'engagement.sign_date': '2026年1月1日',
    'contract.current_year': '2026', 'contract.cover_month': '二〇二六年一月',
  };
  const checkedExamples = new Set([
    'engagement.authorization.investigate', 'engagement.authorization.file_case',
    'engagement.authorization.documents', 'engagement.fee_plan.fixed', 'engagement.matter_kind.case',
  ]);
  const fieldGroups = ['委托人', '案件资料', '律师事务所', '委托事项与律师', '代理权限', '收费与付款', '封面与签署'];
  const partLabels = {header: '页眉', footer: '页脚', footnotes: '脚注', endnotes: '尾注'};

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
    for (const control of form.querySelectorAll('button, input, textarea')) control.disabled = busy;
    addField.disabled = busy || !textSelection;
    confirm.disabled = busy || !reviewing;
    nextField.hidden = !review?.items.some(isSuggestion);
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
      const actions = element('div');
      actions.className = 'settings-contract-actions';
      actions.append(action);
      if (ready && !isDefault) {
        const makeDefault = button('设为默认', () => setDefaultTemplate(template.id));
        makeDefault.setAttribute('aria-label', `设为默认 ${template.name || template.original_filename}`);
        actions.append(makeDefault);
      }
      row.append(copy, actions);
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

  function isMapped(item) {
    return Boolean(item.confirmed && item.semantic_key);
  }

  function isSuggestion(item) {
    return !item.confirmed && Boolean(item.semantic_key);
  }

  function isCheckbox(item) {
    return item.locator?.checkbox || /^[☐☑☒]$/.test(item.token_text);
  }

  function example(key) {
    if (review.fields[key]?.type === 'boolean') return checkedExamples.has(key) ? '☑' : '☐';
    return examples[key] || `示例${review.fields[key]?.label || ''}`;
  }

  function fieldGroup(key) {
    if (key.startsWith('client.')) return 0;
    if (/^(case|opponents)\./.test(key)) return 1;
    if (key.startsWith('firm.')) return 2;
    if (/^engagement\.(authorization|authority_lines)/.test(key)) return 4;
    if (/^engagement\.(fee|risk|payment)/.test(key)) return 5;
    if (/^contract\.|^engagement\.(copies|sign_date)$/.test(key)) return 6;
    return 3;
  }

  function paragraphKey(locator) {
    return `${locator.part}:${locator.paragraph}`;
  }

  function anchorRange(item, paragraph) {
    const length = paragraph.characters.length;
    const {start, end} = item.locator;
    if (Number.isInteger(start) && Number.isInteger(end) && start >= 0 && start <= end && end <= length) {
      return [start, end];
    }
    if (item.fill_type === 'insert_text') return [length, length];
    return null;
  }

  function crossesLineStructure(paragraph, [start, end]) {
    return paragraph.display?.separators?.some(({offset}) => start < offset && offset < end);
  }

  function sourceLabel(item, paragraph) {
    if (item.fill_type === 'replace_image') return '原有图片';
    const range = anchorRange(item, paragraph);
    const original = range && paragraph.characters.slice(...range).join('');
    return original?.trim() ? original : item.fill_type === 'content_control' ? 'Word 填写框' : '填写位置';
  }

  function chip(item, paragraph, inline, start, end) {
    const label = review.fields[item.semantic_key]?.label;
    const original = sourceLabel(item, paragraph);
    const sample = isMapped(item);
    const caption = sample ? example(item.semantic_key) : inline && start !== end && original !== '填写位置'
      ? original : label || original;
    const control = element('button', caption, 'settings-contract-anchor');
    control.type = 'button';
    control.dataset.state = sample ? 'mapped' : isSuggestion(item) ? 'suggestion' : 'unassigned';
    control.dataset.start = start;
    control.dataset.end = end;
    control.setAttribute('aria-pressed', String(selected === item));
    const accessibleLabel = label || original.slice(0, 80);
    control.setAttribute('aria-label', `填写位置，${accessibleLabel}`);
    control.title = accessibleLabel;
    control.addEventListener('click', () => {
      textSelection = null;
      updateSelectionButton();
      selectItem(item);
    });
    review.chips.set(item, control);
    return control;
  }

  function renderParagraph(paragraph) {
    const line = paragraph.node;
    const {characters, display = {}} = paragraph;
    const pieces = document.createDocumentFragment();
    if (['left', 'center', 'right', 'justify'].includes(display.alignment)) line.style.textAlign = display.alignment;
    const separators = display.separators || [];
    const formatting = display.fragments || [];
    let offset = 0;
    let separatorIndex = 0;
    let formatIndex = 0;
    const original = (start, end) => {
      while (start < end) {
        while (formatting[formatIndex]?.end <= start) formatIndex += 1;
        const style = formatting[formatIndex];
        const beforeStyle = style && start < style.start;
        const cut = style ? Math.min(end, beforeStyle ? style.start : style.end) : end;
        const span = element('span', characters.slice(start, cut).join(''));
        span.dataset.start = start;
        span.dataset.end = cut;
        if (style && !beforeStyle) {
          span.classList.toggle('is-bold', Boolean(style.bold));
          span.classList.toggle('is-italic', Boolean(style.italic));
          span.classList.toggle('is-underlined', Boolean(style.underline));
        }
        pieces.append(span);
        start = cut;
      }
    };
    const through = end => {
      while (separators[separatorIndex]?.offset <= end) {
        const {offset: position, kind} = separators[separatorIndex++];
        if (position < offset) continue;
        original(offset, position);
        const spacer = kind === 'break' ? element('br') : element('span', '\t');
        spacer.dataset.start = spacer.dataset.end = position;
        pieces.append(spacer);
        offset = position;
      }
      original(offset, end);
      offset = end;
    };
    const anchored = [];
    const adjacent = [];
    for (const item of paragraph.items) {
      review.chips.delete(item);
      const range = anchorRange(item, paragraph);
      if (range && !crossesLineStructure(paragraph, range)) anchored.push({item, range});
      else adjacent.push(item);
    }
    anchored.sort((a, b) => a.range[0] - b.range[0] || Number(isMapped(b.item)) - Number(isMapped(a.item)) || a.range[1] - b.range[1]);
    for (const {item, range: [start, end]} of anchored) {
      if (start < offset) {
        adjacent.push(item);
        continue;
      }
      through(start);
      pieces.append(chip(item, paragraph, true, start, end));
      offset = end;
    }
    through(characters.length);
    if (adjacent.length) {
      const extras = element('span', '', 'settings-contract-extra-anchors');
      extras.append(...adjacent.map(item => chip(item, paragraph, false, characters.length, characters.length)));
      pieces.append(extras);
    }
    if (!pieces.childNodes.length) {
      const space = element('span', '\u00a0');
      space.dataset.start = space.dataset.end = 0;
      pieces.append(space);
    }
    line.replaceChildren(pieces);
  }

  function renderDocument(paragraphs, byParagraph) {
    const content = document.createDocumentFragment();
    let part;
    let page;
    for (const paragraph of paragraphs) {
      const {locator, text} = paragraph;
      const key = paragraphKey(locator);
      if (part !== locator.part) {
        part = locator.part;
        page = element('section', '', 'settings-contract-document-part');
        if (partLabels[locator.scope]) page.append(element('h5', partLabels[locator.scope]));
        content.append(page);
      }
      const node = element('p', '', 'settings-contract-paragraph');
      node.dataset.paragraph = key;
      if (/^第[\d一二三四五六七八九十百]+条/.test(text.trim())) node.classList.add('is-clause');
      const entry = {...paragraph, node, characters: Array.from(text), items: byParagraph.get(key) || []};
      review.paragraphs.set(key, entry);
      renderParagraph(entry);
      page.append(node);
    }
    canvas.replaceChildren(content);
    canvas.scrollTop = 0;
  }

  function updateCount() {
    const mapped = review.items.filter(isMapped).length;
    const suggestions = review.items.filter(isSuggestion).length;
    count.textContent = suggestions ? `已标注 ${mapped} 处 · ${suggestions} 处建议待核对` : `已标注 ${mapped} 处`;
    nextField.hidden = !suggestions;
    confirm.textContent = mapped ? '确认映射并设为默认' : '保留原文并设为默认';
  }

  function compatibleFields(item) {
    return Object.entries(review.fields).filter(([key, data]) => {
      if (item.fill_type === 'replace_image') return key === 'firm.logo';
      if (isCheckbox(item)) return data.type === 'boolean';
      return true;
    });
  }

  function topFields(item, fields) {
    const normalize = value => value.toLowerCase().replace(/[\s\p{P}]/gu, '');
    const source = normalize(item.locator.source || '');
    const common = ['client.name', 'case.title', 'engagement.lawyers', 'engagement.sign_date'];
    return fields.map(([key, info]) => {
      const pattern = [info.label.replace(/^勾选\s*·\s*/, ''), ...(info.patterns || [])]
        .map(normalize).filter(value => value.length >= 2 && source.includes(value));
      const score = key === item.semantic_key ? 100 : pattern.length ? Math.max(...pattern.map(value => value.length)) : 0;
      return {key, score};
    }).filter(field => field.score || common.includes(field.key))
      .sort((a, b) => b.score - a.score).slice(0, 4).map(field => field.key);
  }

  function renderInspector(item = null) {
    if (!item) {
      inspector.replaceChildren(
        element('h5', '填写位置'),
        element('p', '选择一处位置后，可指定要填入的资料或保留原文。', 'settings-contract-note'),
      );
      return;
    }
    const paragraph = review.paragraphs.get(paragraphKey(item.locator));
    const original = sourceLabel(item, paragraph);
    const fields = compatibleFields(item);
    const suggested = topFields(item, fields);
    const heading = element('h5', '此处填写');
    const before = element('p', '', 'settings-contract-source');
    before.append(element('span', '原文'), element('span', original));
    const current = element('p', '', 'settings-contract-source settings-contract-sample');
    const label = element('label', '', 'settings-contract-required');
    const required = element('input');
    required.type = 'checkbox';
    required.addEventListener('change', () => { item.required = required.checked; });
    label.append(required, '出合同时必须填写');
    const search = element('input', '', 'pc-security-input');
    search.type = 'search';
    search.placeholder = '搜索字段，如委托人';
    search.setAttribute('aria-label', '搜索合同字段');
    search.autocomplete = 'off';
    const options = element('div', '', 'settings-contract-field-options');
    const keep = button('保留原文', () => {
      item.semantic_key = '';
      item.confirmed = item.required = false;
      review.version += 1;
      renderParagraph(paragraph);
      updateCount();
      refresh();
      formStatus.textContent = '已保留这一处的模板原文。';
    });
    const close = button('完成', () => {
      const trigger = review.chips.get(item);
      clearSelection();
      trigger?.scrollIntoView({block: 'nearest', behavior: 'instant'});
      trigger?.focus({preventScroll: true});
    });
    const actions = element('div', '', 'settings-contract-actions settings-contract-inspector-actions');
    actions.append(keep, close);
    function refresh() {
      const mapped = isMapped(item);
      current.replaceChildren(
        element('span', mapped ? '示例' : '当前'),
        element('span', mapped ? example(item.semantic_key) : '沿用原文'),
      );
      label.hidden = !mapped;
      required.checked = Boolean(item.required);
      for (const option of options.querySelectorAll('[data-field]')) {
        option.setAttribute('aria-pressed', String(mapped && option.dataset.field === item.semantic_key));
      }
    }
    function fieldButton(key, info) {
      const option = element('button', info.label, 'settings-contract-field');
      option.type = 'button';
      option.dataset.field = key;
      option.addEventListener('click', () => {
        item.semantic_key = key;
        item.confirmed = true;
        review.version += 1;
        renderParagraph(paragraph);
        updateCount();
        refresh();
        formStatus.textContent = '';
      });
      return option;
    }
    function showOptions() {
      const terms = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
      options.replaceChildren();
      if (terms.length) {
        const matches = fields.filter(([key, info]) => {
          const haystack = `${key} ${info.label} ${(info.patterns || []).join(' ')}`.toLowerCase();
          return terms.every(term => haystack.includes(term));
        });
        options.append(...matches.map(([key, info]) => fieldButton(key, info)));
        if (!matches.length) options.append(element('p', '没有匹配的字段', 'settings-contract-note'));
      } else {
        if (suggested.length) {
          options.append(element('p', '建议字段', 'settings-contract-option-label'));
          options.append(...suggested.map(key => fieldButton(key, review.fields[key])));
        }
        for (const [index, name] of fieldGroups.entries()) {
          const members = fields.filter(([key]) => fieldGroup(key) === index && !suggested.includes(key));
          if (!members.length) continue;
          const group = element('details');
          group.append(element('summary', name), ...members.map(([key, info]) => fieldButton(key, info)));
          group.addEventListener('toggle', () => {
            if (group.open) {
              for (const other of options.querySelectorAll('details[open]')) if (other !== group) other.open = false;
            }
          });
          options.append(group);
        }
      }
      refresh();
    }
    search.addEventListener('input', showOptions);
    search.addEventListener('keydown', event => { if (event.key === 'Enter') event.preventDefault(); });
    inspector.replaceChildren(heading, before, current, search, options, label, actions);
    showOptions();
  }

  function clearSelection() {
    if (selected) review.chips.get(selected)?.setAttribute('aria-pressed', 'false');
    selected = null;
    renderInspector();
  }

  function selectItem(item) {
    clearSelection();
    selected = item;
    review.chips.get(item)?.setAttribute('aria-pressed', 'true');
    renderInspector(item);
    if (inspector.offsetTop > canvas.offsetTop + canvas.offsetHeight / 2) {
      inspector.scrollIntoView({block: 'nearest'});
    }
  }

  function boundaryPosition(node, offset, line) {
    if (node === line) {
      const previous = line.childNodes[offset - 1];
      return Number(previous?.dataset?.end ?? 0);
    }
    const parent = node.nodeType === Node.TEXT_NODE ? node.parentElement : node;
    const marker = parent?.closest?.('[data-start]');
    if (!marker || marker.closest('[data-paragraph]') !== line) return null;
    const start = Number(marker.dataset.start);
    const end = Number(marker.dataset.end);
    if (marker.matches('button')) return null;
    if (start === end) return start;
    if (node.nodeType === Node.TEXT_NODE) return start + Array.from(node.textContent.slice(0, offset)).length;
    return offset ? end : start;
  }

  function updateSelectionButton() {
    addField.disabled = busy || !textSelection;
    addField.textContent = textSelection && textSelection.start === textSelection.end
      ? '在此处填入字段' : '标注所选文字';
  }

  function trackSelection() {
    if (!review || busy || editPanel.hidden) return;
    const selection = window.getSelection();
    if (!selection?.rangeCount) return;
    const range = selection.getRangeAt(0);
    const lineFor = node => (node.nodeType === Node.TEXT_NODE ? node.parentElement : node)?.closest?.('[data-paragraph]');
    const first = lineFor(range.startContainer);
    const last = lineFor(range.endContainer);
    if (!canvas.contains(first) && !canvas.contains(last)) return;
    textSelection = null;
    if (first && first === last && canvas.contains(first)) {
      const paragraph = review.paragraphs.get(first.dataset.paragraph);
      const start = boundaryPosition(range.startContainer, range.startOffset, first);
      const end = boundaryPosition(range.endContainer, range.endOffset, first);
      if (start !== null && end !== null && (start === end || paragraph.characters.slice(start, end).join('').trim())) {
        textSelection = {paragraph, start, end};
      }
    }
    updateSelectionButton();
  }

  function addMapping() {
    if (!textSelection || busy) return;
    const {paragraph, start, end} = textSelection;
    if (crossesLineStructure(paragraph, [start, end])) {
      formStatus.textContent = '请选择同一行内要替换的文字。';
      return;
    }
    const conflict = paragraph.items.find(item => {
      if (!isMapped(item)) return false;
      const range = anchorRange(item, paragraph);
      if (!range) return false;
      const [left, right] = range;
      return (start === end && start === left && end === right) || start < right && left < end;
    });
    if (conflict) {
      selectItem(conflict);
      formStatus.textContent = '所选位置与已标注字段重叠。请先修改原来的标注。';
      return;
    }
    const item = {
      semantic_key: '', label: '手动标注', locator: {...paragraph.locator, start, end},
      fill_type: start === end ? 'insert_text' : 'replace_text',
      token_text: paragraph.characters.slice(start, end).join(''),
      required: false, confirmed: false, confidence: 1,
    };
    review.items.push(item);
    paragraph.items.push(item);
    textSelection = null;
    window.getSelection()?.removeAllRanges();
    updateSelectionButton();
    renderParagraph(paragraph);
    selectItem(item);
    inspector.querySelector('input[type="search"]')?.focus({preventScroll: true});
    formStatus.textContent = '';
  }

  function previewPayload() {
    const items = review.items.filter(isMapped);
    const values = Object.fromEntries(items.map(item => {
      const key = item.semantic_key;
      return [key, review.fields[key]?.type === 'boolean' ? (checkedExamples.has(key) ? '1' : '0') : example(key)];
    }));
    values['engagement.fee_plan'] = review.feeBlocks[0] || 'fixed';
    return {items, values};
  }

  function stopPreview() {
    previewRequest?.abort();
    previewRequest = null;
  }

  async function setPreview(show) {
    editView.setAttribute('aria-pressed', String(!show));
    wordView.setAttribute('aria-pressed', String(show));
    editPanel.hidden = show;
    wordPanel.hidden = !show;
    if (!show) {
      stopPreview();
      return;
    }
    if (review.previewVersion === review.version || previewRequest) return;
    previewFrame.hidden = true;
    previewStatus.textContent = '正在生成样例 Word 预览…';
    const reading = review;
    const version = review.version;
    const controller = new AbortController();
    previewRequest = controller;
    const payload = previewPayload();
    try {
      const result = await request(`/${reading.id}/preview`, {
        method: 'POST', signal: controller.signal,
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload),
      });
      if (review !== reading || controller.signal.aborted) return;
      previewFrame.srcdoc = result.html;
      previewFrame.hidden = false;
      review.previewVersion = version;
      previewStatus.textContent = result.renderer === 'paginated'
        ? (payload.items.length ? '根据样例 Word 文件分页预览' : '根据原模板文件分页预览')
        : '当前显示文字预览，可下载样例 Word 查看排版。';
    } catch (error) {
      if (error.name !== 'AbortError' && review === reading) previewStatus.textContent = `预览加载失败。${errorText(error)}`;
    } finally {
      if (previewRequest === controller) previewRequest = null;
    }
  }

  async function downloadPreview() {
    if (!review || busy) return;
    const current = review;
    previewDownload.disabled = true;
    try {
      const response = await fetch(`${base}/${current.id}/preview?format=docx`, {
        method: 'POST', cache: 'no-store',
        headers: {'Content-Type': 'application/json'}, body: JSON.stringify(previewPayload()),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(data.detail || `请求失败（${response.status}）`);
      }
      const objectUrl = URL.createObjectURL(await response.blob());
      const link = element('a');
      link.href = objectUrl;
      link.download = `${current.name}（样例）.docx`;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    } catch (error) {
      if (review === current) previewStatus.textContent = `样例下载失败。${errorText(error)}`;
    } finally {
      if (review === current) previewDownload.disabled = busy;
    }
  }

  function renderReview(template, data) {
    const items = data.items || data.mappings || [];
    const name = template.name || template.original_filename || '审核合同模板';
    const byParagraph = new Map();
    for (const item of items) {
      const key = paragraphKey(item.locator);
      if (!byParagraph.has(key)) byParagraph.set(key, []);
      byParagraph.get(key).push(item);
    }
    review = {
      id: template.id, name, version: 0,
      revision: data.structure?.mapping_revision,
      feeBlocks: data.structure?.fee_blocks || [],
      fields: data.semantic_fields || {},
      items, paragraphs: new Map(), chips: new Map(),
    };
    title.textContent = name;
    const notes = Array.isArray(data.warnings) ? data.warnings.filter(note => !/^部分位置需要确认|^未识别到可直接匹配/.test(note)) : [];
    warnings.replaceChildren(...notes.map(note => element('li', note)));
    warnings.hidden = !notes.length;
    renderDocument(data.structure?.paragraphs || [], byParagraph);
    clearSelection();
    textSelection = null;
    setPreview(false);
    updateCount();
    formStatus.textContent = items.length ? '' : '可直接保存为原样模板，也可在正文中选中文字或插入位置，添加自动填写字段。';
    list.hidden = true;
    library.hidden = true;
    form.hidden = false;
    updateControls();
    title.focus();
  }

  function endReview() {
    stopPreview();
    previewFrame.removeAttribute('srcdoc');
    previewFrame.hidden = true;
    review = selected = textSelection = null;
    canvas.replaceChildren();
    inspector.replaceChildren();
    form.hidden = true;
    library.hidden = false;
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
    if (!file || busy || review) return;
    if (file.size > 20 * 1024 * 1024) {
      status.textContent = '文件超过 20 MB，请选择较小的 Word 文件。';
      upload.value = '';
      return;
    }
    setBusy(true);
    returnFocus = uploadButton;
    status.textContent = '正在上传并识别 Word 模板…';
    let template;
    try {
      const body = new FormData();
      body.append('file', file, file.name || '委托代理合同.docx');
      template = await request('', {method: 'POST', body});
      await readReview(template);
      await loadList();
    } catch (error) {
      const message = `${template ? '文件已上传，字段识别未完成。' : '上传模板失败。'}${errorText(error)}`;
      if (template) await loadList(message);
      else status.textContent = message;
    } finally {
      upload.value = '';
      setBusy(false);
    }
  });

  async function setDefaultTemplate(templateId) {
    if (busy || review) return;
    setBusy(true);
    status.textContent = '正在切换默认模板…';
    try {
      const result = await write('/default', {template_id: templateId});
      showSavedDefault(result);
      notifyDefaultChanged();
      status.textContent = templateId ? '已更新默认模板。' : '已切回内置委托代理合同模板。';
    } catch (error) { status.textContent = `切换失败。${errorText(error)}`; }
    finally {
      setBusy(false);
      if (restore.hidden) uploadButton.focus();
    }
  }
  restore.addEventListener('click', () => setDefaultTemplate(null));

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !review) return;
    const items = review.items.filter(item => item.id || isMapped(item));
    setBusy(true);
    formStatus.textContent = '正在保存模板…';
    try {
      const result = await write(`/${review.id}/mappings`, {items, mapping_revision: review.revision});
      notifyDefaultChanged();
      endReview();
      showSavedDefault(result);
      await loadList('模板已保存，可回到合同工作台选用，也可在这里设为默认。');
    } catch (error) { formStatus.textContent = `保存失败。${errorText(error)}`; }
    finally {
      setBusy(false);
      if (!review) uploadButton.focus();
    }
  });

  section.addEventListener('settings:opened', reload);
  section.addEventListener('settings:closed', () => { if (review) setPreview(false); });
  retry.addEventListener('click', reload);
  cancel.addEventListener('click', endReview);
  editView.addEventListener('click', () => setPreview(false));
  wordView.addEventListener('click', () => setPreview(true));
  previewDownload.addEventListener('click', downloadPreview);
  nextField.addEventListener('click', () => {
    const items = review.items.filter(isSuggestion);
    const next = items[(items.indexOf(selected) + 1) % items.length];
    if (!next) return;
    const marker = review.chips.get(next);
    marker?.scrollIntoView({block: 'center', behavior: 'instant'});
    marker?.focus({preventScroll: true});
    selectItem(next);
  });
  addField.addEventListener('pointerdown', event => event.preventDefault());
  addField.addEventListener('click', addMapping);
  canvas.addEventListener('click', event => {
    const line = event.target.closest('[data-paragraph]');
    if (!line || event.target.closest('button') || !window.getSelection()?.isCollapsed) return;
    const caret = document.caretRangeFromPoint?.(event.clientX, event.clientY);
    const paragraph = review.paragraphs.get(line.dataset.paragraph);
    const offset = caret ? boundaryPosition(caret.startContainer, caret.startOffset, line) : null;
    if (offset === null && paragraph.characters.length) return;
    textSelection = {paragraph, start: offset ?? 0, end: offset ?? 0};
    updateSelectionButton();
  });
  document.addEventListener('selectionchange', trackSelection);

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
