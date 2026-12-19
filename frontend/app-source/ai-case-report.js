/** A report is an explicit, editable export of one saved answer, never a new search. */
async function openAskCaseReport(record, trigger) {
  if (document.getElementById('ask-case-report')) return;
  const history = loadAskHistory().slice();
  const route = '/api/ai-ask/messages/' + encodeURIComponent(record.id) + '/case-report';
  trigger.disabled = true;
  try {
    await saveAskHistory(history);
    const response = await fetch(route, {cache:'no-store'});
    const draft = await response.json();
    if (!response.ok) throw new Error(draft.detail || '无法整理检索结果');
    if (!loadAskHistory().some(item => item.id === record.id) || document.getElementById('ask-case-report')) return;
    showAskCaseReport(draft, record, trigger, route);
  } catch (error) {
    showToast(error.message || '读取检索结果失败', 'error');
  } finally {
    trigger.disabled = false;
  }
}

function bindAskCaseDialogKeys(modal, content, close) {
  modal.addEventListener('keydown', event => {
    if (event.key === 'Escape') { event.stopPropagation(); event.preventDefault(); close(); }
    if (event.key !== 'Tab') return;
    const controls = [...content.querySelectorAll('button,input,textarea,summary,a')].filter(el => !el.disabled && el.getClientRects().length);
    const first = controls[0], last = controls[controls.length-1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  });
}

function showAskCaseReport(draft, record, trigger, route) {
  const options = [
    ['standard', '标准版', '裁判观点与本案比较，首案另页'],
    ['compact', '紧凑版', '聚焦争点，观点与首案同页'],
    ['topic', '专题版', '双行标题，分段归纳多项争议'],
  ];
  const modal = document.createElement('div');
  modal.id = 'ask-case-report';
  modal.className = 'ask-word-export-modal';
  modal.setAttribute('role', 'dialog');
  modal.setAttribute('aria-modal', 'true');
  modal.setAttribute('aria-labelledby', 'ask-report-title');
  modal.innerHTML = `
    <form class="ask-word-export-dialog" novalidate>
      <div class="ask-word-export-header">
        <h3 id="ask-report-title">生成案例检索报告</h3>
        <button type="button" class="ask-word-export-close" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div class="ask-report-content">
        <div class="ask-report-profiles" role="group" aria-label="报告版式">
          ${options.map(([id, title, note]) => `<button type="button" data-profile="${id}"><strong>${title}</strong><span>${note}</span></button>`).join('')}
        </div>
        <label>检索争点<input name="issue" maxlength="64" placeholder="填写简明的争点，用作报告名称"></label>
        <details class="ask-report-cover">
          <summary>封面信息 <span>可选填当事人、案号和提交人</span></summary>
          <label>本案信息<textarea name="cover" maxlength="230" rows="3" placeholder="每行填写一项，可留空"></textarea></label>
          <div class="ask-report-fields">
            <label>提交人<input name="submitter" maxlength="80" placeholder="留空则不署名"></label>
            <label>落款日期<input name="date" maxlength="10" placeholder="YYYY-MM-DD"></label>
          </div>
          <p>封面页眉使用设置中的律所标识，未上传时留空。</p>
        </details>
        <div class="ask-report-heading"><strong>入选裁判</strong><span role="status"></span></div>
        <div class="ask-report-cases"></div>
        <div class="ask-report-heading"><strong>报告导语</strong>
          <button type="button" class="ask-report-summarize">AI 归纳</button>
        </div>
        <p>直接导出不调用模型。「AI 归纳」会将争点和所选裁判摘录发送给原回答模型，重写导语和要旨，可能产生费用。</p>
        <label>裁判观点<textarea name="opinion" maxlength="2400" rows="3"></textarea></label>
        <label class="ask-report-reference">对本案的参考价值<textarea name="reference" maxlength="2400" rows="3" placeholder="可补充本案相同点、差异及适用条件，留空则省略此项"></textarea></label>
        <p class="ask-report-feedback" role="alert"></p>
      </div>
      <div class="ask-word-export-footer">
        <span>Word 核对稿 · 请核实裁判原文、效力及后续程序</span>
        <div><button type="button" class="ask-word-export-cancel">取消</button><button type="submit" class="ask-word-export-confirm">生成 Word</button></div>
      </div>
    </form>`;
  const form = modal.querySelector('form');
  const field = name => form.elements.namedItem(name);
  const status = form.querySelector('[role=status]');
  const feedback = form.querySelector('[role=alert]');
  const submit = form.querySelector('[type=submit]');
  const summarize = form.querySelector('.ask-report-summarize');
  const fields = [['title','案名'], ['court','审理法院'], ['date','裁判日期'], ['cause','案由'], ['stage','审判程序'], ['digest','裁判要旨']];
  for (const name of ['issue','cover','date']) field(name).value = draft[name] || '';
  let profile = draft.profile;
  const choose = value => {
    profile = value;
    form.querySelectorAll('[data-profile]').forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.profile === value)));
    form.querySelector('.ask-report-reference').hidden = value === 'compact';
  };
  form.querySelectorAll('[data-profile]').forEach(btn => { btn.onclick = () => choose(btn.dataset.profile); });
  choose(profile);

  const isComparison = item => ['different','related'].includes(item.stance);
  const addRow = item => {
    const row = document.createElement('div');
    row.className = 'ask-report-row';
    row.innerHTML = `<button type="button" aria-pressed="true" class="ask-report-include" aria-label="纳入报告">✓</button>
      <details><summary><strong></strong><span></span></summary>
        <div class="ask-report-fields">${fields.map(([key, label]) =>
          `<label>${label}${key === 'digest' ? '<textarea rows="3" maxlength="2000"></textarea>' : '<input maxlength="240">'}</label>`).join('')}</div>
        <p>裁判文书原文摘录</p><blockquote></blockquote>
      </details>`;
    const check = row.querySelector('button');
    check.setAttribute('aria-label', '纳入报告 ' + item.number);
    if (isComparison(item)) check.setAttribute('aria-pressed', 'false');
    const heading = row.querySelector('summary strong');
    heading.textContent = item.number;
    const body = row.querySelector('blockquote');
    const pos = item.excerpt.indexOf(item.focus);
    const focus = document.createElement('strong');
    focus.textContent = item.focus;
    body.append(item.excerpt.slice(0, pos), focus, item.excerpt.slice(pos + item.focus.length));
    if (/^https?:\/\//i.test(item.url || '')) {
      const source = (record.citedSources?.length ? record.citedSources : record.sources)?.[item.source_position];
      if (source?.source_type === 'public_case' && source.url === item.url) {
        const preview = document.createElement('button');
        preview.type = 'button';
        preview.className = 'btn-secondary';
        preview.textContent = '在 Stella 核对原文';
        preview.onclick = () => openSavedPublicCase(record, item.source_position, preview);
        row.querySelector('details').append(preview, ' ');
      }
      const link = document.createElement('a');
      link.href = item.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      link.textContent = '打开原站 ↗';
      row.querySelector('details').append(link);
    }
    const inputs = {};
    row.querySelectorAll('input,textarea').forEach((input, i) => {
      const key = fields[i][0];
      inputs[key] = input;
      input.value = item[key] || '';
      input.placeholder = key === 'date' ? 'YYYY-MM-DD' : '待核实';
      input.addEventListener('input', () => refresh(false));
    });
    check.onclick = () => {
      check.setAttribute('aria-pressed', String(check.getAttribute('aria-pressed') !== 'true'));
      refresh(true);
    };
    form.querySelector('.ask-report-cases').append(row);
    return {item, row, inputs, check, included:() => check.getAttribute('aria-pressed') === 'true'};
  };
  const rows = draft.cases.map(addRow);
  let pending = draft.unavailable?.length || 0;
  for (const item of draft.unavailable || []) {
    const row = document.createElement('div');
    row.className = 'ask-report-row';
    const note = document.createElement('span');
    note.textContent = item.number + ' · ' + item.reason;
    const retry = document.createElement('button');
    retry.type = 'button';
    retry.className = 'btn-secondary';
    retry.textContent = '补读原文';
    retry.onclick = async () => {
      retry.disabled = true;
      note.textContent = item.number + ' · 正在回查公开来源…';
      try {
        const response = await fetch(route.replace(/case-report$/, 'case-source/' + item.position), {method:'POST', credentials:'same-origin'});
        if (!response.ok || (await response.json()).excerpt_only) throw new Error('未取得与案号和引文相符的正文');
        const updated = await fetch(route, {credentials:'same-origin'});
        const restored = updated.ok && (await updated.json()).cases.find(c => c.source_position === item.position);
        if (!restored) throw new Error('仍缺少可独立核对的裁判理由');
        const entry = addRow(restored);
        row.replaceWith(entry.row);
        rows.push(entry);
        rows.sort((a,b) => a.item.source_position - b.item.source_position);
        pending--;
        refresh(false);
        entry.check.focus();
      } catch (error) {
        note.textContent = item.number + ' · ' + error.message;
        retry.disabled = false;
      }
    };
    row.append(note, retry);
    form.querySelector('.ask-report-cases').append(row);
  }
  let automatic = true;
  field('opinion').oninput = () => { automatic = false; };
  function refresh(selectionChanged) {
    const selected = rows.filter(row => row.included());
    let incomplete = 0;
    for (const {row, inputs, item, included} of rows) {
      const missing = fields.filter(([key]) => !inputs[key].value.trim());
      if (included() && missing.length) incomplete++;
      const note = row.querySelector('summary span');
      const stance = ({oppose:'限制或反向 · ', analogy:'分论点支持 · ', different:'文书对象有别，仅作对照 · ', related:'仅作对照 · '})[item.stance] || '';
      const source = item.database_excerpt ? '专业库详情节选，全文待核 · '
        : item.indexed_copy ? '索引留存正文，原站待核 · ' : '';
      note.textContent = stance + source + (missing.length ? '待核实 ' + missing.map(([,name]) => name).join('、') : inputs.title.value);
    }
    status.textContent = `已选 ${selected.length} / ${rows.length + pending} 份` + (pending ? ` · ${pending} 份待补读` : '') + (incomplete ? ` · ${incomplete} 份有待核实字段` : '');
    submit.disabled = summarize.disabled = !selected.length;
    if (automatic) {
      const keyCases = [...new Set([selected.find(row => !isComparison(row.item)), selected.find(row => row.item.stance === 'oppose')])].filter(Boolean);
      field('opinion').value = selected.length && !keyCases.length ? '以下裁判仅供对照，不据此得出支持结论。' : keyCases.map(({inputs}) => inputs.digest.value.trim()).join(' ');
    } else if (selectionChanged) {
      feedback.textContent = '入选裁判已变化，请核对导语或重新归纳。';
    }
  }
  refresh(false);

  const collect = () => ({
    profile, issue:field('issue').value.trim(), cover:field('cover').value, date:field('date').value,
    submitter:field('submitter').value.trim(), opinion:field('opinion').value.trim(),
    reference: profile === 'compact' ? '' : field('reference').value.trim(),
    cases:rows.filter(row => row.included()).map(({item,inputs}) => ({
      number:item.number, ...Object.fromEntries(fields.map(([name]) => [name,inputs[name].value.trim()])),
    })),
  });
  let busy = false;
  function close() {
    if (busy) return;
    modal.remove();
    if (trigger.isConnected) trigger.focus({preventScroll:true});
  }
  form.querySelector('.ask-word-export-close').onclick = form.querySelector('.ask-word-export-cancel').onclick = close;
  bindAskCaseDialogKeys(modal, form, close);
  function lock(value) {
    busy = value;
    form.setAttribute('aria-busy', String(value));
    form.querySelector('.ask-report-content').inert = value;
    submit.disabled = value;
  }
  summarize.onclick = async () => {
    const payload = collect();
    if (!payload.issue) { field('issue').focus(); return; }
    if (busy || !payload.cases.length) return;
    lock(true);
    feedback.textContent = '正在根据所选裁判归纳，原文和案号保持不变…';
    try {
      const res = await fetch(route + '/summarize', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({issue:payload.issue, profile, cases:payload.cases.map(({number}) => ({number}))})});
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || '归纳失败，请保留现有草稿。');
      field('opinion').value = data.opinion;
      if (profile !== 'compact') field('reference').value = data.reference;
      rows.filter(row => row.included()).forEach(({inputs}, i) => { inputs.digest.value = data.digests[i]; });
      automatic = false;
      feedback.textContent = '已更新导语与要旨，请对照各案原文核实。';
    } catch (error) {
      feedback.textContent = error.message;
    } finally {
      lock(false);
      summarize.focus({preventScroll:true});
    }
  };
  form.onsubmit = async event => {
    event.preventDefault();
    if (busy) return;
    const payload = collect();
    if (!payload.issue || !payload.opinion) {
      feedback.textContent = '请填写检索争点和裁判观点。';
      field(!payload.issue ? 'issue' : 'opinion').focus();
      return;
    }
    lock(true);
    let saved = false;
    try {
      saved = await exportAskAnswer(record.id, 'docx', submit, 'legal_standard', null, 'other', payload);
    } finally {
      lock(false);
    }
    if (saved) close();
  };
  document.body.append(modal);
  modal.classList.add('open');
  form.querySelector('[aria-pressed="true"]').focus({preventScroll:true});
}

// A source preference can be displayed again, but a paid confirmation is
// consumed on dispatch and never stored in history, presets or resumable tasks.
let askCaseChoice = null;

function currentAskCaseChoice() {
  return askCaseChoice?.key === getAskHistoryKey(askContext) ? askCaseChoice : null;
}

function askCaseChannelLabel(choice = currentAskCaseChoice()) {
  if (!choice || choice.channel === 'public') return '仅检索网络公开裁判文书';
  return (choice.channel === 'both' ? '互联网公开信息 + ' : '') +
    '专业法律数据库 MCP（' + choice.names.join('、') + '）';
}

async function chooseAskCaseSources({prior, supplement, question} = {}) {
  if (document.getElementById('ask-case-sources')) return null;
  const trigger = document.activeElement;
  const overlay = document.createElement('div');
  overlay.className = 'ask-word-export-modal ask-case-channel-backdrop open';
  const dialog = document.createElement('div');
  dialog.className = 'ask-word-export-dialog';
  dialog.setAttribute('role', 'dialog');
  dialog.setAttribute('aria-modal', 'true');
  dialog.id = 'ask-case-sources';
  dialog.setAttribute('aria-labelledby', 'ask-case-source-title');
  dialog.setAttribute('aria-describedby', 'ask-case-source-intro ask-case-cost');
  dialog.innerHTML = '<h2 id="ask-case-source-title"></h2><p id="ask-case-source-intro"></p>' +
    '<div class="ask-case-channel-options" role="group" aria-label="本次检索来源">' +
      '<button type="button" data-channel="public">互联网公开信息</button>' +
      '<button type="button" data-channel="mcp">专业法律数据库 MCP</button>' +
      '<button type="button" data-channel="both">两者兼选</button>' +
    '</div><section><div class="ask-case-db-heading"><strong>选择案例库</strong>' +
      '<button type="button" data-all>全选可用库</button></div>' +
      '<div class="ask-case-databases"></div><p role="status"></p>' +
      '<div class="ask-case-db-links"><button type="button" data-settings>去配置 MCP</button>' +
      '<button type="button" data-reload>重新检查配置</button></div></section>' +
    '<p id="ask-case-cost"></p><footer><button type="button" class="btn-secondary" data-cancel></button>' +
      '<button type="button" class="btn-primary" data-confirm></button></footer>';
  const find = selector => dialog.querySelector(selector);
  const choices = dialog.querySelectorAll('[data-channel]');
  const confirm = find('[data-confirm]');
  const list = find('.ask-case-databases');
  const status = find('[role=status]');
  const all = find('[data-all]');
  const reload = find('[data-reload]');
  const cost = find('#ask-case-cost');
  let channel = supplement ? 'mcp' : prior?.channel || 'public';
  find('h2').textContent = supplement ? '是否使用专业法律数据库补查？' : '选择类案检索来源';
  find('#ask-case-source-intro').textContent = supplement
    ? supplement + ' 保留原回答，仅用所选案例库补查同一问题。'
    : '本次选择仅用于类案检索，可在发送前更改。';
  if (question) {
    const preview = document.createElement('p');
    preview.className = 'ask-case-source-question';
    preview.textContent = question;
    find('#ask-case-source-intro').after(preview);
  }
  if (supplement) find('.ask-case-channel-options').remove();
  find('[data-cancel]').textContent = supplement ? '暂不补查' : '取消';
  const active = () => [...list.querySelectorAll('input:checked:not(:disabled)')];
  const available = () => [...list.querySelectorAll('input:not(:disabled)')];
  function render() {
    const paid = channel !== 'public';
    choices.forEach(btn => btn.setAttribute('aria-pressed', String(btn.dataset.channel === channel)));
    find('section').hidden = !paid;
    all.disabled = !available().length;
    all.textContent = active().length && active().length === available().length ? '取消全选' : '全选可用库';
    cost.textContent = paid
      ? '检索问题将发送至所选数据库，会消耗对应第三方积分。检索和读取详情可能分多次扣分，具体以各平台计费为准。仅授权本次。'
      : '仅查公开裁判文书，不消耗专业数据库积分。结果不足时会先询问你是否补查。';
    cost.classList.toggle('paid', paid);
    confirm.disabled = paid && !active().length;
    confirm.textContent = !paid ? '使用公开信息' : supplement ? '同意消耗积分并补查' : '同意本次使用积分';
  }
  async function checkConfig() {
    const previous = list.children.length ? active().map(el => el.value) : prior?.providers || [];
    list.replaceChildren();
    reload.disabled = true;
    status.textContent = '正在检查本机配置…';
    render();
    try {
      const response = await fetch('/api/ai-ask/case-sources', {cache:'no-store'});
      if (!response.ok) throw new Error();
      const {sources} = await response.json();
      if (!Array.isArray(sources) || !sources.length) throw new Error();
      for (const source of sources) {
        const label = document.createElement('label');
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.disabled = !source.usable;
        box.value = source.id;
        box.dataset.name = source.name;
        box.checked = source.usable && previous.includes(source.id);
        label.append(box, document.createTextNode(source.name));
        if (box.disabled) {
          const badge = document.createElement('small');
          badge.textContent = !source.configured ? '未配置' : !source.allowed ? '策略未启用' : '不可用';
          label.append(badge);
        }
        list.append(label);
      }
      if (!previous.length && available().length) available()[0].checked = true;
      status.textContent = !available().length ? '暂无可用案例库。请先配置 MCP 并在问答策略中启用。'
        : sources.some(item => !item.configured) ? '未配置的案例库需先完成配置才能启用。' : '';
    } catch (_) {
      list.replaceChildren();
      status.textContent = '无法读取配置，请重新检查。未调用任何数据库。';
    } finally {
      reload.disabled = false;
      render();
    }
  }
  let checked = false;
  function refresh() {
    render();
    if (!checked && channel !== 'public') { checked = true; checkConfig(); }
  }
  choices.forEach(btn => btn.onclick = () => { channel = btn.dataset.channel; refresh(); });
  list.onchange = render;
  all.onclick = () => {
    const select = active().length !== available().length;
    available().forEach(box => { box.checked = select; });
    render();
  };
  reload.onclick = checkConfig;
  overlay.append(dialog);
  document.body.append(overlay);
  return new Promise(resolve => {
    const finish = value => {
      overlay.remove();
      if (trigger?.isConnected) trigger.focus?.({preventScroll:true});
      resolve(value);
    };
    find('[data-cancel]').onclick = () => finish(null);
    find('[data-settings]').onclick = () => {
      finish(null);
      if (!document.getElementById('ask-panel')?.classList.contains('ask-tabbed')) closeAskPanel();
      openMcpManagerTab();
    };
    bindAskCaseDialogKeys(overlay, dialog, () => finish(null));
    overlay.onclick = event => { if (event.target === overlay) finish(null); };
    confirm.onclick = () => {
      const boxes = channel === 'public' ? [] : active();
      if (!boxes.length && channel !== 'public') return;
      finish({channel, providers:boxes.map(box => box.value), names:boxes.map(box => box.dataset.name)});
    };
    refresh();
    (supplement ? find('[data-cancel]') : find('[aria-pressed=true]')).focus();
  });
}

async function changeAskCaseSources() {
  if (askIsLoading) return showToast('请等待当前回答完成后再切换来源', 'warning');
  const key = getAskHistoryKey(askContext);
  const choice = await chooseAskCaseSources({prior:currentAskCaseChoice()});
  if (!choice || askIsLoading || getAskHistoryKey(askContext) !== key || askSourceMode !== 'public_web_cases') return;
  askCaseChoice = {...choice, key, ready:true};
  updateAskSourceModeUI();
}

async function offerAskCaseSupplement(id, reason = '', key = getAskHistoryKey(askContext)) {
  const isCurrent = () => askContext?.type === 'public_web_cases' && askSourceMode === 'public_web_cases'
    && getAskHistoryKey(askContext) === key && !askConversationTasks.has(key)
    && document.querySelector('#ask-panel.open:not([aria-hidden=true])')?.getClientRects().length;
  if (!isCurrent()) return;
  const history = loadAskHistory();
  const pos = history.findIndex(row => row.id === id && row.role === 'ai');
  if (pos < 1 || (reason && pos !== history.length - 1)) return;
  const question = history.slice(0, pos).reverse().find(row => row.role === 'user')?.content;
  if (!question) return;
  const choice = await chooseAskCaseSources({supplement:reason || '可继续查找同一争议的裁判。', question});
  if (!choice || !isCurrent() || !loadAskHistory().some(row => row.id === id)) return;
  await sendAskQuestion({key, question, choice});
}
