function judicialSettingSwitch(id, title, checked, hint, icon = '') {
  return `<div class="jm-pref-row">
    ${icon ? `<span class="jm-pref-icon">${icon}</span>` : ''}
    <div class="jm-pref-copy"><label for="${id}">${title}</label><p id="${id}Help">${hint}</p></div>
    <input class="jm-switch" type="checkbox" role="switch" id="${id}" aria-describedby="${id}Help" ${checked ? 'checked' : ''}>
  </div>`;
}

function judicialNumberControl(id, label, value, max, unit) {
  return `<div class="jm-pref-number">
    <label for="${id}">${label}</label>
    <div class="jm-stepper">
      <button type="button" data-step="-1" aria-label="减少${label}">−</button>
      <input id="${id}" type="number" inputmode="numeric" min="1" max="${max}" value="${Number(value)}" aria-label="${label}（${unit}）">
      <span>${unit}</span><button type="button" data-step="1" aria-label="增加${label}">+</button>
    </div></div>`;
}

function judicialContactRow(kind, item) {
  const phone = kind === 'phone';
  const fields = phone ? `<input type="tel" inputmode="tel" aria-label="收件手机号" placeholder="11 位手机号" value="${esc(item)}">` :
    `<input data-sender aria-label="发件人" placeholder="发件人或号码" value="${esc(item.sender)}">
     <input data-institution aria-label="机构名称" placeholder="机构名称（选填）" value="${esc(item.institution)}">
     <label><input class="jm-switch" type="checkbox" data-verified role="switch" ${item.verified ? 'checked' : ''}>已验证</label>`;
  return `<div class="jm-contact-row">${fields}<button class="jm-remove" type="button" aria-label="移除${phone ? '收件手机号' : '受信发件人'}"><i class="apex-close-icon-sm" aria-hidden="true"></i></button></div>`;
}

function judicialContactGroup(kind, items) {
  const phone = kind === 'phone';
  const name = phone ? '收件手机号' : '受信发件人';
  return `<details id="${phone ? 'jmPhonesGroup' : 'jmSendersGroup'}" data-contact="${kind}">
    <summary><span class="jm-pref-icon">${phone ? caseHomeIcon('phone') : caseDetailIcon('contacts')}</span>${name}
      <span class="jm-contact-count"></span><i class="jm-dd-caret"></i></summary>
    <p>${phone ? '电子送达身份核验会按这里的顺序尝试号码后四位，最多保存 3 个。' : '用于判断短信来源。请核实发件人及所属机构后再标记为已验证。关联案件时还会核对案号和当事人。'}</p>
    <div id="${phone ? 'jmRecipientPhones' : 'jmTrustedSenders'}">${items.map(item => judicialContactRow(kind, item)).join('')}</div>
    <button class="btn jm-add" type="button">${caseHomeIcon('plus')}添加${name}</button>
  </details>`;
}

function bindJudicialContacts(group) {
  const kind = group.dataset.contact;
  const phone = kind === 'phone';
  const add = group.querySelector('.jm-add'), list = add.previousElementSibling;
  function update() {
    const count = list.children.length;
    group.querySelector('.jm-contact-count').textContent = phone ? `${count} / 3` : `${count} 个`;
    add.hidden = phone && count >= 3;
  }
  update();
  group.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (button === add) {
      list.insertAdjacentHTML('beforeend', judicialContactRow(kind, phone ? '' : {}));
      list.lastElementChild.querySelector('input').focus();
    } else if (button?.classList.contains('jm-remove')) {
      const row = button.closest('.jm-contact-row');
      const next = row.nextElementSibling || row.previousElementSibling;
      row.remove();
      update();
      (next?.querySelector('input') || add).focus();
      return;
    } else return;
    update();
  });
}

function renderJudicialModelMenu(settings, draft) {
  const policy = settings.ai_model_policy, menu = $('jmModelDd');
  if (!policy) {
    // A previous service build only returns a raw catalog with no visibility information.
    menu.innerHTML = '<p>请重新启动 Stella，加载已配置的分析模型。</p>';
    return;
  }
  const groups = policy.groups;
  const models = groups.flatMap(group => group.models);
  const many = models.length > 8;
  const selected = draft ?? policy.selected;
  const normalize = text => String(text).normalize('NFKC').toLowerCase().replace(/[\s_·:/-]/g, '');
  const option = (value, label, keywords = '') => `<button type="button" class="jm-dd-option" data-value="${esc(value)}"
    data-search="${esc(normalize(keywords + ' ' + label + ' ' + value))}" title="${esc(value || policy.default_label)}">${esc(label)}</button>`;
  const follow = `跟随默认 · ${policy.default_label}`;
  menu.innerHTML = `<div class="jm-model-row"><label for="jmAiModel">分析模型</label>
    <button type="button" id="jmAiModel" class="jm-field jm-dd-trigger" aria-expanded="false" aria-controls="jmModelPanel">
      <span class="jm-dd-label"></span><i class="jm-dd-caret"></i>
    </button></div>
    <div class="jm-dd-menu" id="jmModelPanel">
      ${option('', follow)}
      ${models.length ? '<input type="search" id="jmModelSearch" autocomplete="off" placeholder="搜索模型或服务商" aria-label="搜索模型或服务商">' : ''}
      <div id="jmModelList">${groups.map(group => `<details class="jm-provider" ${many ? '' : 'open'}>
        <summary><span>${esc(group.label)}</span><small>${group.models.length} 个</small><i class="jm-dd-caret"></i></summary>
        ${group.models.map(item => option(item.value, item.label, group.name + ' ' + group.label + ' ' + group.provider)).join('')}
      </details>`).join('')}</div>
      <p id="jmNoModel" hidden>没有匹配的模型。请检查下方的显示设置。</p>
    </div>
    <p id="jmModelNote" role="status"></p>`;
  const trigger = $('jmAiModel'), search = $('jmModelSearch'), note = $('jmModelNote');
  const options = [...menu.querySelectorAll('.jm-dd-option')];
  const providers = [...menu.querySelectorAll('.jm-provider')];
  const select = value => {
    trigger.value = value;
    const current = value === policy.selected;
    const found = models.find(model => model.value === value);
    const label = !value ? follow : found?.label || (current ? policy.current_label : value);
    trigger.querySelector('.jm-dd-label').textContent = value ? '单独指定 · ' + label : label;
    trigger.title = label;
    const configured = !value ? policy.default_configured : current ? policy.configured : !!found;
    const hidden = !value ? policy.default_hidden : current && policy.hidden;
    note.textContent = value && !current && !found ? '所选模型已不可用，请重新选择。'
      : current && value && value !== settings.ai_model ? '原先指定的模型不可用，当前使用默认模型。'
      : configured === false ? '当前服务尚未配置，暂时无法分析短信。'
      : hidden ? '当前模型已隐藏，仍用于短信分析。'
      : !models.length ? '暂时没有可选模型，请先配置服务并勾选要显示的模型。' : '';
    for (const item of options) {
      const active = item.dataset.value === value;
      item.classList.toggle('active', active);
      item.setAttribute('aria-pressed', String(active));
    }
  };
  select(selected);
  trigger.disabled = !$('jmAiEnabled').checked || (!models.length && !selected);
  const filter = () => {
    const query = normalize(search?.value || '');
    for (const group of providers) {
      let count = 0;
      for (const item of group.querySelectorAll('.jm-dd-option')) {
        item.hidden = !item.dataset.search.includes(query);
        if (!item.hidden) count++;
      }
      group.hidden = !count;
      const chosen = group.querySelector('.jm-dd-option.active:not([hidden])');
      group.querySelector('small').textContent = (chosen ? '已选 · ' : '') + count + ' 个';
      group.open = !!query || !many;
    }
    $('jmNoModel').hidden = !query || providers.some(group => !group.hidden);
    $('jmModelList').scrollTop = 0;
  };
  trigger.onclick = event => {
    toggleJmCategoryDropdown(event);
    if (menu.classList.contains('open')) {
      if (search) search.value = '';
      filter();
      (search || options[0]).focus({preventScroll:true});
      menu.scrollIntoView({block:'nearest'});
    }
  };
  if (search) search.oninput = filter;
  menu.onclick = event => {
    const item = event.target.closest('.jm-dd-option');
    if (!item) return;
    select(item.dataset.value);
    closeJmCategoryDropdown();
    trigger.focus();
  };
  menu.onkeydown = event => {
    if (event.isComposing) return;
    if (!menu.classList.contains('open')) {
      if (event.key === 'ArrowDown') { event.preventDefault(); trigger.click(); }
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      closeJmCategoryDropdown();
      trigger.focus();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      const rows = [...menu.querySelectorAll('#jmModelPanel :is(input,summary,button)')].filter(el => el.getClientRects().length);
      const index = rows.indexOf(event.target) + (event.key === 'ArrowDown' ? 1 : -1);
      rows[(index + rows.length) % rows.length]?.focus();
    } else if (event.key === 'Enter' && event.target === search) {
      event.preventDefault();
      if (normalize(search.value)) options.find(item => item.dataset.value && !item.hidden)?.click();
    }
  };
}

// Refresh the picker alone when AI API 管理 changes. Never replace edits to the other fields.
async function refreshJudicialModels(event) {
  if (event.detail?.source === 'judicial-messages' ||
      (event.detail?.keys && !event.detail.keys.includes('judicial_messages'))) return;
  const editor = state.editing, root = $('jmSmsSettings');
  if (editor?.mode === 'smsSettings' && root && !root.inert && $('jmModelDd')) {
    const refresh = editor.modelRefresh = {};
    try {
      const latest = await api(JM_API + '/settings', {bypassOffline:true});
      if (!root.isConnected || root.inert || state.editing !== editor || editor.modelRefresh !== refresh) return;
      const current = $('jmAiModel')?.value;
      const draft = current !== editor.modelPolicy?.selected ? current : undefined;
      editor.modelPolicy = latest.ai_model_policy;
      renderJudicialModelMenu(latest, draft);
    } catch (_) {
      if (state.editing === editor && editor.modelRefresh === refresh && $('jmModelNote')) {
        $('jmModelNote').textContent = '模型列表更新失败，请重新打开短信设置。';
      }
    }
  }
  if (activeTab === 'judicialMessages' && !state.offlineMode) loadJudicialMessages(true);
}

if (window.frameElement) {
  const workspace = window.parent;
  for (const name of ['apex:ai-models-changed', 'apex:ai-purpose-models-changed']) {
    workspace.addEventListener(name, refreshJudicialModels);
    window.addEventListener('pagehide', () => workspace.removeEventListener(name, refreshJudicialModels), {once:true});
  }
}

function manageJudicialModels() {
  if (window.frameElement && typeof parent.openAiApiManagerTab === 'function') {
    parent.openAiApiManagerTab();
  } else {
    window.open('/ai-api-manager', '_blank', 'noopener');
    window.addEventListener('focus', refreshJudicialModels, {once:true});
  }
}

async function openJudicialSettings() {
  if (!requireOnlineAction()) return;
  const editor = state.editing = {tab:'judicialMessages', mode:'smsSettings'};
  matterTitle('settings', '司法短信设置');
  $('drawerHeadActions').replaceChildren();
  $('drawerBody').innerHTML = '<div class="matter-sheet" id="jmSmsSettings"><p role="status">正在读取设置…</p></div>';
  $('drawerFoot').innerHTML = '<button type="button" class="btn" onclick="closeEditor()">取消</button>';
  $('drawerMask').classList.add('show');
  $('drawer').classList.remove('edit-wide');
  $('drawer').classList.add('show','detail-mode');
  const root = $('jmSmsSettings');
  try {
    const [settings, automation] = await Promise.all([api(JM_API + '/settings', {bypassOffline:true}), api(JM_AUTOMATION_API, {bypassOffline:true})]);
    if (state.editing !== editor || !root.isConnected) return;
    state.judicialMessages.settings = settings;
    state.judicialMessages.automationSettings = automation;
    const last = settings.last_success_at ? `上次成功扫描　${esc(fmt(settings.last_success_at))}` : 'Stella 运行时，自动查找新收到的司法短信。';
    const spark = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-linejoin="round" aria-hidden="true"><path d="M10 3l2.5 6.5L19 12l-6.5 2.5L10 21l-2.5-6.5L1 12l6.5-2.5Z M19 2v6m-3-3h6"/></svg>';
    root.innerHTML = `
      ${judicialManualOnly() ? '' : `<section class="matter-block jm-pref-source">
        ${judicialSettingSwitch('jmEnabled','定时读取 Mac 信息',settings.enabled,last,caseDetailIcon('sync'))}
        <div class="jm-pref-times">
          ${judicialNumberControl('jmInterval','读取间隔',judicialInterval({settings}),60,'分钟')}
          ${judicialNumberControl('jmBackfill','首次回溯',settings.backfill_days || 90,3650,'天')}
        </div>
      </section>`}
      <section class="matter-block jm-pref-auto">
        <h3><span class="jm-pref-icon">${caseDetailIcon('case')}</span>案件自动处理</h3>
        ${judicialSettingSwitch('jmAutoWrite','自动关联案件并添加仲裁开庭提醒',automation.sms_write,'关闭后仍会推荐关联案件，由你确认是否写入。')}
        ${judicialSettingSwitch('jmAutoDownload','自动获取并归档送达文书',automation.sms_downloads,
          '<span id="jmDownloadCondition">需先开启自动关联。</span>获取法院文书可能反馈签收回执，影响签收时间。')}
      </section>
      <section class="matter-block">
        ${judicialSettingSwitch('jmAiEnabled','云端智能分析',settings.ai_enabled,'仅发送初筛后的候选短信。主模型请求失败时可能使用备用模型。',spark)}
        <div class="jm-dd" id="jmModelDd"></div>
        <div class="jm-model-info"><span>与设置中的「司法短信分析」同步，只列出已配置且勾选显示的模型。</span>
          <button type="button" class="jm-setup-link" onclick="manageJudicialModels()">管理模型 ${caseHomeIcon('jump', 14)}</button>
        </div>
      </section>
      <section class="matter-block jm-pref-contacts">
        ${judicialContactGroup('phone', settings.recipient_phones || [])}
        ${judicialContactGroup('sender', settings.trusted_senders || [])}
      </section>`;
    $('drawerFoot').innerHTML = `<span id="jmSettingsError" role="alert"></span>
      <button type="button" class="btn" onclick="closeEditor()">取消</button>
      <button type="button" class="btn primary" id="jmSaveSettings" onclick="saveJudicialSettings()">保存设置</button>`;
    root.querySelectorAll('[data-contact]').forEach(bindJudicialContacts);
    editor.modelPolicy = settings.ai_model_policy;
    renderJudicialModelMenu(settings);
    $('jmModelDd').addEventListener('focusout', event => {
      if (event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) closeJmCategoryDropdown();
    });
    const updateSwitches = () => {
      $('jmAutoDownload').disabled = !$('jmAutoWrite').checked;
      $('jmDownloadCondition').hidden = $('jmAutoWrite').checked;
      if ($('jmAiModel')) $('jmAiModel').disabled = !$('jmAiEnabled').checked ||
        (!editor.modelPolicy.groups.length && !editor.modelPolicy.selected);
      const interval = $('jmInterval');
      if (interval) {
        const off = !$('jmEnabled').checked;
        if (off && (!interval.value || !interval.validity.valid)) interval.value = interval.defaultValue;
        interval.disabled = off;
        interval.parentElement.querySelectorAll('button').forEach(button => { button.disabled = off; });
      }
    };
    updateSwitches();
    root.addEventListener('change', updateSwitches);
    const clearError = () => { $('jmSettingsError').textContent = ''; };
    root.addEventListener('input', clearError);
    root.addEventListener('click', event => { if (event.target.closest('.jm-remove')) clearError(); });
    root.querySelectorAll('[data-step]').forEach(button => {
      button.onclick = () => {
        const input = button.parentElement.querySelector('input');
        if (button.dataset.step === '1') input.stepUp();
        else input.stepDown();
        clearError();
      };
    });
  } catch (error) {
    if (state.editing !== editor || !root.isConnected) return;
    $('drawerFoot').querySelector('.primary')?.remove();
    root.innerHTML = '<p role="alert">未能读取完整设置，请稍后重试。</p><button type="button" class="btn" onclick="openJudicialSettings()">重新加载</button>';
  }
}

async function saveJudicialSettings() {
  const button = $('jmSaveSettings'), root = $('jmSmsSettings'), editor = state.editing;
  if (!button || button.disabled || !requireOnlineAction()) return;
  const fail = (input, message) => {
    $('jmSettingsError').textContent = message;
    const group = input.closest('details');
    if (group) group.open = true;
    input.focus();
    input.select();
  };
  const saved = state.judicialMessages.settings;
  for (const input of root.querySelectorAll('input[type="number"]')) {
    if (!Number.isInteger(input.valueAsNumber) || input.valueAsNumber < 1 || input.valueAsNumber > Number(input.max))
      return fail(input, `${input.id === 'jmInterval' ? '读取间隔' : '首次回溯'}请填 1 到 ${input.max} 的整数`);
  }
  const recipient_phones = [], trusted_senders = [];
  for (const input of $('jmRecipientPhones').querySelectorAll('input')) {
    const phone = input.value.replace(/[\s-]/g,'');
    if (!phone) continue;
    if (!/^1\d{10}$/.test(phone)) return fail(input,'请填写 11 位手机号');
    if (recipient_phones.includes(phone)) return fail(input,'手机号重复，请修改或移除');
    if (recipient_phones.length >= 3) return fail(input,'最多保留 3 个手机号，请移除多余号码');
    recipient_phones.push(phone);
  }
  for (const row of $('jmTrustedSenders').children) {
    const input = row.querySelector('[data-sender]');
    const sender = input.value.trim(), institution = row.querySelector('[data-institution]').value.trim();
    const verified = row.querySelector('[data-verified]').checked;
    if (!sender && !institution && !verified) continue;
    if (!sender) return fail(input, '请填写发件人或号码');
    if (trusted_senders.some(item => item.sender === sender)) return fail(input, '发件人重复，请修改或移除');
    trusted_senders.push({sender, institution, verified});
  }
  const payload = {
    enabled: $('jmEnabled')?.checked || false,
    poll_interval_seconds: $('jmInterval') ? Number($('jmInterval').value) * 60 : saved.poll_interval_seconds,
    backfill_days: $('jmBackfill') ? Number($('jmBackfill').value) : saved.backfill_days,
    ai_enabled: $('jmAiEnabled').checked, trusted_senders, recipient_phones,
  };
  const choice = $('jmAiModel')?.value;
  if (choice !== undefined && choice !== editor.modelPolicy?.selected) {
    if (choice && !editor.modelPolicy.groups.some(group => group.models.some(item => item.value === choice))) {
      $('jmSettingsError').textContent = '所选模型已不可用，请重新选择';
      return;
    }
    payload.ai_model = choice;
  }
  const automation = Object.fromEntries([
    ['sms_write', $('jmAutoWrite').checked], ['sms_downloads', $('jmAutoDownload').checked],
  ].filter(([key, value]) => Boolean(state.judicialMessages.automationSettings[key]) !== value));
  let settingsSaved = false;
  button.disabled = true;
  root.inert = true;
  $('jmSettingsError').textContent = '';
  button.textContent = '正在保存…';
  try {
    await api(JM_API + '/settings', {method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    settingsSaved = true;
    if ('ai_model' in payload && window.frameElement) {
      parent.dispatchEvent(new parent.CustomEvent('apex:ai-purpose-models-changed', {
        detail: {keys:['judicial_messages'], source:'judicial-messages'},
      }));
    }
    if (Object.keys(automation).length) {
      await api(JM_AUTOMATION_API, {method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(automation)});
    }
    if (state.editing === editor && button.isConnected) closeEditor();
    toast('司法短信设置已保存');
    await loadJudicialMessages();
  } catch (e) {
    toast(settingsSaved ? `自动处理设置未保存：${e.message || '请重试'}` : (e.message || '设置保存失败'));
  } finally {
    root.inert = false;
    button.disabled = false;
    button.textContent = '保存设置';
  }
}
