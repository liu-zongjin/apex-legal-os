// Browser-side handoff. Only Stella's server generates launch URLs and task identifiers.
(() => {
  const wb = window.StellaWorkBuddy;
  if (!wb) return;
  const {node, icon} = wb;
  const get = name => document.getElementById('wb-' + name);
  const composer = get('compose'), request = get('request'), picker = get('files');
  const status = get('prepare-status'), chips = get('chips'), send = get('send');
  const casePanel = get('case-select'), find = get('case-search'), relate = get('relate'), attach = get('attach');
  const presets = get('presets'), library = get('library'), settings = get('study-toggle');
  const materials = get('materials'), options = get('options');
  const list = get('journal'), detail = get('detail'), prepared = get('prepared');
  let activeAgent = 'workbuddy', detailRevision = -1;
  const embedded = () => wb.direct(activeAgent);
  const agentName = () => wb.agentName(activeAgent);
  const defaultMode = () => wb.workspace.read('mode','native') === 'isolated' ? 'isolated' : 'native';
  let executionMode = 'native';
  const modeNames = {isolated:'隔离模式',native:'原生模式',full:'完全访问'};
  const modeHints = {
    isolated:'只使用本次授权的 Stella 工具，关闭终端、外部插件和网络检索。',
    native:'可使用插件、技能、终端和网页检索，可读取任务目录外的文件。额外权限按需审批。',
    full:'可直接访问网络和读写任务目录外的文件，发送前需确认。'
  };
  const modeButton = document.getElementById('cx-mode');
  const selectableMode = () => activeAgent === 'codex' || activeAgent === 'harness';
  const taskMode = () => activeAgent === 'kimi' ? 'isolated' : selectableMode() ? executionMode : '';
  const isolated = () => taskMode() === 'isolated';
  const fullDialog = document.getElementById('cx-confirm-full');
  function confirmFullAccess() {
    return new Promise(resolve => {
      const title = workflow?.title || wb.action(kind)?.title || (study ? '法律研究' : '自定义任务');
      const context = document.getElementById('cx-full-task');
      document.getElementById('cx-full-agent').textContent = agentName();
      context.textContent = [title,target?.title].filter(Boolean).join(' · ');
      fullDialog.returnValue = '';
      fullDialog.addEventListener('close',()=>{
        context.textContent = '';
        resolve(fullDialog.returnValue === 'allow');
      },{once:true});
      fullDialog.showModal();
    });
  }
  const apiBase = () => '/api/' + activeAgent + '/tasks';
  const modelList = document.getElementById('cx-models');
  const modelSettings = window.StellaTaskModelSettings;
  const {strengths,wbKey,readCatalog:readModelCatalog} = modelSettings;
  const preference = () => modelSettings.choiceKey(activeAgent);
  let catalog = [], generalChoice = {}, openPicker, modelRequest = 0, previewCatalog = false;
  let pendingChoice = generalChoice;
  let defaults = {}, selectedShortcut, wbOverride, savingDefault = false;
  const shortcut = () => workflow?.id || kind;
  function applyDefault(explicit) {
    const key = shortcut();
    if (selectedShortcut === key && !explicit) return;
    selectedShortcut = key;
    wbOverride = undefined;
    closePicker();
    if (!embedded()) return;
    const model = defaults[key];
    pendingChoice = explicit ? {...explicit} : model ? {model} : generalChoice;
    if (catalog.length) setupPickers(modelList,pendingChoice,false,previewCatalog);
    else if (modelList.querySelector('button')) showModelRetry();
  }

  function refreshDefaultLabels() {
    get('grid').querySelectorAll('[data-default-model]').forEach(b=>b.updateDefault());
  }
  function applyShortcutDefaults(saved) {
    const changed = defaults[shortcut()] !== saved[shortcut()];
    defaults = saved;
    if (changed) {
      selectedShortcut = null;
      applyDefault();
      showWorkBuddyModel();
    }
    refreshDefaultLabels();
  }
  modelSettings.changes?.addEventListener('message', ({data}) => {
    if (active && activeAgent === data.agent) applyShortcutDefaults(data.defaults);
  });
  function defaultPicker(trigger, item, message) {
    const key = item.id;
    const options = () => embedded() ? catalog : wbCatalog;
    const label = () => options().find(m=>m.model === defaults[key])?.name || defaults[key] || '沿用原设置';
    trigger.dataset.defaultModel = key;
    trigger.setAttribute('aria-expanded','false');
    function update() {
      trigger.classList.toggle('has-default',!!defaults[key]);
      trigger.querySelector('small').textContent = label();
      trigger.title = item.title + ' · 默认模型 · ' + label();
      trigger.setAttribute('aria-label', trigger.title);
    }
    update();
    trigger.onclick = () => pick(trigger, () => ({
      caption: item.title + ' · 默认模型',
      choices: [['','沿用原设置'],...options().map(m=>[m.model,m.name])],
      selected: defaults[key] || '',
      async onPick(model) {
        if (savingDefault || model === (defaults[key] || '')) return;
        const grid = get('grid');
        savingDefault = true;
        get('defaults').disabled = grid.inert = true;
        message.textContent = '正在保存「' + item.title + '」的默认模型…';
        try {
          applyShortcutDefaults(await modelSettings.setDefault(activeAgent,key,model));
          message.textContent = '已保存 · ' + item.title + ' · ' + label();
        } catch (error) {
          message.textContent = '未保存「' + item.title + '」的默认模型。' + error.message;
          message.scrollIntoView({block:'nearest'});
        } finally {
          savingDefault = false;
          get('defaults').disabled = grid.inert = false;
          if (document.activeElement === document.body) trigger.focus({preventScroll:true});
        }
      }
    }));
    trigger.updateDefault = update;
  }

  function closePicker() {
    if (!openPicker) return;
    openPicker.controller.abort();
    openPicker.trigger.setAttribute('aria-expanded','false');
    openPicker.menu.remove();
    openPicker = null;
  }

  async function pick(trigger, describe, reload=true) {
    const same = openPicker?.trigger === trigger;
    closePicker();
    if (same) return;
    const menu = node('div','','wb-flyout cx-options');
    if (trigger === attach) menu.classList.add('wb-material-menu');
    const controller = new AbortController();
    openPicker = {trigger,menu,controller};
    trigger.setAttribute('aria-expanded','true');
    menu.setAttribute('role','group');
    menu.tabIndex = -1;
    // WebKit can focus the surrounding task panel before a menu click lands.
    menu.onmousedown = e => e.preventDefault();
    menu.onkeydown = e => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        closePicker();
        trigger.focus();
      } else if (['ArrowDown','ArrowUp','Home','End'].includes(e.key)) {
        e.preventDefault();
        const items = [...menu.querySelectorAll('button')];
        if (!items.length) return;
        const next = items.indexOf(e.target) + (e.key === 'ArrowDown' ? 1 : -1);
        items[e.key === 'Home' ? 0 : e.key === 'End' ? items.length-1 : (next+items.length)%items.length].focus();
      }
    };
    trigger.parentNode.append(menu);
    if (reload) {
      const displayed = catalog;
      if (embedded() && catalog.length) draw();
      else {
        menu.append(node('strong','正在更新模型…'));
        menu.focus({preventScroll:true});
      }
      const recipient = activeAgent, cx = embedded();
      let items;
      try { items = await readModelCatalog(recipient,controller.signal); }
      catch { /* Keep the prior selection on a transient local connection error. */ }
      if (openPicker?.menu !== menu || recipient !== activeAgent || !active || !menu.isConnected) return;
      if (!items || (cx && !items.length)) {
        if (cx && items === undefined && catalog.length) {
          menu.querySelector('strong').textContent = '更新失败，显示上次目录';
          return;
        }
        if (cx) {
          catalog = [];
          modelList.syncChoice?.();
        }
        const message = items === null ? '请检查 ' + agentName() + ' 登录和授权' : '未能更新模型，已保留原选择';
        menu.replaceChildren(node('strong',message),button('重新获取模型',()=>{
          closePicker();
          trigger.click();
        },'cx-option'));
        if (defaults[trigger.dataset.defaultModel]) {
          menu.append(button('沿用原设置',()=>{
            closePicker();
            describe().onPick('');
          },'cx-option'));
        }
        menu.querySelector('button').focus();
        return;
      }
      if (cx) {
        previewCatalog = false;
        if (JSON.stringify(displayed) === JSON.stringify(items) && menu.querySelector('button')) return;
        catalog = items;
        modelList.syncChoice?.();
        detail.querySelector('.cx-pickers')?.syncChoice?.();
      } else {
        wbCatalog = items;
        showWorkBuddyModel();
      }
      refreshDefaultLabels();
    }
    return draw();
    async function draw() {
      const {caption, choices, selected, onPick} = describe();
      menu.setAttribute('aria-label',caption);
      menu.replaceChildren(node('strong',caption));
      let options = choices;
      if (typeof choices === 'function') {
        const status = node('strong','正在读取…');
        status.setAttribute('role','status');
        menu.append(status);
        trigger.addEventListener('keydown', menu.onkeydown, {signal:controller.signal});
        trigger.focus({preventScroll:true});
        try {
          options = await choices();
        } catch (error) {
          if (controller.signal.aborted || !menu.isConnected) return;
          status.textContent = error.message;
          const retry = button('重试',draw,'cx-option');
          menu.append(retry);
          retry.focus();
          return;
        }
        if (controller.signal.aborted || !menu.isConnected) return;
        status.remove();
      }
      const wbInfo = !embedded() && reload && wbCatalog.length ? new Map(wbCatalog.map(m=>[m.model,m])) : null;
      const rows = wbInfo ? node('div','','wb-model-rows') : menu;
      const preview = wbInfo && node('div','','wb-model-preview');
      if (wbInfo) {
        menu.classList.add('wb-model-menu');
        const panes = node('div','','wb-model-panes');
        panes.append(rows,preview);
        menu.append(panes);
        const container = trigger.closest('#wb-grid, #wb-compose');
        const position = () => {
          if (!menu.isConnected) return;
          const bounds = container.getBoundingClientRect();
          const anchor = trigger.parentNode.getBoundingClientRect();
          const width = Math.min(630,bounds.width - 16);
          const left = Math.min(0,bounds.right - 8 - anchor.left - width);
          menu.style.width = width + 'px';
          menu.style.left = left + 'px';
          menu.style.right = 'auto';
          panes.classList.toggle('wb-preview-left',left < -width / 3);
          const below = innerHeight - anchor.bottom;
          menu.classList.toggle('cx-above',below < menu.offsetHeight + 8 && anchor.top > below);
        };
        position();
        const observer = new ResizeObserver(position);
        observer.observe(container);
        observer.observe(menu);
        controller.signal.addEventListener('abort',()=>observer.disconnect(),{once:true});
      }
      for (const [value, label, hint] of options) {
        const option = button(label, () => {
          closePicker();
          trigger.focus({preventScroll:true});
          onPick(value);
        },'cx-option');
        if (hint) option.append(node('small',hint));
        if (trigger === attach) option.prepend(icon(value === 'folder' ? 'folder' : 'notes'));
        else option.setAttribute('aria-pressed',String(value === selected));
        if (wbInfo) modelPreview(option,preview,wbInfo.get(value));
        rows.append(option);
      }
      const rect = trigger.getBoundingClientRect();
      if (trigger === attach) {
        const anchor = menu.offsetParent.getBoundingClientRect();
        menu.style.left = Math.max(0, Math.min(rect.left-anchor.left, anchor.width-menu.offsetWidth))+'px';
      }
      if (rect.bottom + menu.offsetHeight > innerHeight && rect.top > innerHeight - rect.bottom)
        menu.classList.add('cx-above');
      (menu.querySelector('[aria-pressed=true]') || menu.querySelector('button') || menu).focus();
      menu.scrollIntoView({block:'nearest'});
    }
  }

  const wbModels = get('models'), wbModelButton = wbModels.querySelector('button');
  function tokenSize(n) {
    if (n % 1000000 === 0) return n / 1000000 + 'M';
    return n % 1000 === 0 ? n / 1000 + 'K' : String(n);
  }
  function modelPreview(option, preview, item) {
    const rate = item?.credit_multiplier ? item.credit_multiplier + '×' : '';
    const levels = item?.efforts?.map(level=>strengths[level]).join(' / ') ||
      (item?.default_effort ? '默认' + strengths[item.default_effort] : '');
    const windows = item?.context_windows?.map(tokenSize).join(' / ') ||
      (item?.max_input_tokens ? '输入上限 ' + tokenSize(item.max_input_tokens) : '');
    const summary = [levels && '思考 ' + levels, item?.context_windows ? '窗口 ' + windows : windows].filter(Boolean);
    const title = option.textContent;
    const label = node('span',title,'wb-model-label');
    option.replaceChildren(label);
    if (rate) option.append(node('span',rate,'wb-model-rate'));
    if (summary.length) label.append(node('span',summary.join('\n'),'wb-model-summary'));
    option.setAttribute('aria-label',[title,rate && '消耗速度 ' + rate,...summary].filter(Boolean).join('，'));
    function show() {
      const heading = node('b',title);
      if (!item) {
        preview.replaceChildren(heading,node('p','在 WorkBuddy 里选择模型、查看繁忙程度并调整思考强度和上下文窗口。'));
        return;
      }
      const details = node('dl');
      for (const [name,text] of [['消耗速度',rate],['繁忙程度','在客户端查看'],['思考强度',levels],['上下文窗口',windows]]) {
        details.append(node('dt',name),node('dd',text || '目录未提供'));
      }
      const preset = [item.efforts && strengths[item.default_effort],item.default_window && tokenSize(item.default_window)].filter(Boolean);
      const note = preset.length ? '目录默认 ' + preset.join(' · ') + '。' : '';
      preview.replaceChildren(heading,details,node('p',note + '请在 WorkBuddy 里调整档位，实际消耗以发送时为准。'));
    }
    option.onmouseenter = option.onfocus = show;
  }
  get('copy-task').prepend(icon('copy'));
  const wbChoices = new Map();
  let wbCatalog = [];
  const wbGroup = () => ['create_case','filing'].includes(kind) ? kind : 'other';
  window.addEventListener('storage', event => {
    const group = Object.keys(modelSettings.groups).find(key=>event.key === wbKey(key));
    if (group) {
      wbChoices.delete(group);
      if (active && !embedded() && group === wbGroup()) showWorkBuddyModel();
    } else if (embedded() && event.key === preference()) {
      // Preserve an explicit one-task choice or a shortcut's dedicated model.
      const follows = pendingChoice === generalChoice;
      generalChoice = modelSettings.readChoice(activeAgent);
      if (!follows) return;
      pendingChoice = generalChoice;
      if (!active) return;
      closePicker();
      if (catalog.length) setupPickers(modelList,pendingChoice,false,true);
      if (!catalog.length || (pendingChoice.model && !catalog.some(item=>item.model === pendingChoice.model))) void loadModels();
    }
  });
  function wbSelection() {
    if (defaults[shortcut()]) return wbOverride ?? defaults[shortcut()];
    const group = wbGroup();
    if (!wbChoices.has(group)) {
      let id = '';
      try { id = localStorage.getItem(wbKey(group)) || ''; } catch {}
      wbChoices.set(group,id);
    }
    return wbChoices.get(group);
  }
  function showWorkBuddyModel() {
    wbModels.hidden = !active || embedded();
    if (wbModels.hidden) return;
    const id = wbSelection();
    const match = wbCatalog.find(item => item.model === id);
    const label = match?.name || (id ? '请重选模型' : '跟随 WorkBuddy');
    wbModelButton.querySelector('span').textContent = label;
    wbModelButton.title = label + ' · 思考强度和上下文窗口在 WorkBuddy 中调整';
    wbModelButton.setAttribute('aria-label','选择 WorkBuddy 模型，当前' + label);
  }
  wbModelButton.onclick = () => pick(wbModelButton, () => {
    const group = wbGroup();
    const scope = modelSettings.groups[group];
    const choices = [['','跟随 WorkBuddy'],...wbCatalog.map(item=>[item.model,item.name])];
    const caption = defaults[shortcut()] ? '仅本次使用' :
      wbCatalog.length ? scope + ' · 记住本次选择' : '暂无本机模型目录，请在 WorkBuddy 中选择';
    return {caption,choices,selected:wbSelection(),onPick(id) {
      if (embedded() || group !== wbGroup()) return;
      if (defaults[shortcut()]) {
        wbOverride = id;
        return showWorkBuddyModel();
      }
      wbChoices.set(group,id);
      try {
        if (id) localStorage.setItem(wbKey(group),id);
        else localStorage.removeItem(wbKey(group));
      } catch { notice('本次选择有效，未能保存到本机。'); }
      showWorkBuddyModel();
    }};
  });

  function setupPickers(box, choice, reply=false, preview=false) {
    const current = () => catalog.find(m => m.model === choice.model);
    function save() {
      const item = current();
      model.querySelector('span').textContent = item?.name || (choice.model ? '请重选模型' : '默认模型');
      model.title = '选择模型 · ' + model.querySelector('span').textContent;
      const level = strengths[choice.effort] || choice.effort || '默认';
      effort.querySelector('span').replaceChildren('思考',node('span','强度','cx-prefix'),' · ' + level);
      effort.disabled = !!item && !item.efforts.length;
      effort.title = effort.disabled ? '此模型不支持调整思考强度' : '选择思考强度';
      if (!reply && choice === generalChoice) {
        try { localStorage.setItem(preference(), JSON.stringify(choice)); } catch {}
      }
    }
    function trigger(label, fn) {
      const b = button('',fn);
      b.title = label;
      b.setAttribute('aria-label', label);
      b.setAttribute('aria-expanded','false');
      b.append(node('span'),node('i','','wb-chevron'));
      box.append(b);
      return b;
    }
    function modelMenu(thenEffort) {
      const choices = catalog.map(m => [m.model,m.name]);
      if (!reply && !thenEffort) choices.unshift(['','默认模型']);
      return {caption:thenEffort ? '请先选择模型' : !reply && choice !== generalChoice ? '仅本次使用' : '选择模型', choices, selected:choice.model, onPick(value) {
        if (value !== choice.model) {
          choice.model = value;
          choice.effort = current()?.default || '';
          save();
        }
        if (thenEffort && !effort.disabled) pick(effort,effortMenu,false);
      }};
    }
    function effortMenu() {
      const item = current();
      if (!item) return modelMenu(true);
      const levels = {minimal:'快速',low:'快速',medium:'均衡',high:'深度',xhigh:'深入'};
      const choices = item.efforts.map(v => [v,(strengths[v] || v) + (levels[v] ? ' · ' + levels[v] : '') + (v === item.default ? '（默认）' : '')]);
      return {caption:choices.length ? '思考强度' : '当前模型不支持调整思考强度', choices, selected:choice.effort,
        onPick(value) { choice.effort = value; save(); }};
    }
    box.replaceChildren();
    const model = trigger('选择模型', () => pick(model,()=>modelMenu(false)));
    const effort = trigger('选择思考强度', () => pick(effort,effortMenu));
    box.syncChoice = () => {
      const item = current();
      if (item && !item.efforts.includes(choice.effort) && (!reply || choice.effort)) {
        if (choice.effort) notice('可用思考档位已变化，请核对新的默认档位。');
        choice.effort = item.default;
      }
      save();
    };
    // Never reset the saved effort because of a stale local preview.
    if (preview) save();
    else box.syncChoice();
  }

  function showModelRetry() {
    modelList.replaceChildren(button('重新获取模型',loadModels));
    if (pendingChoice.model) modelList.append(button('使用默认模型', () => {
      if (pendingChoice === generalChoice) {
        generalChoice = {};
        try { localStorage.removeItem(preference()); } catch {}
        pendingChoice = generalChoice;
      } else pendingChoice = {};
      models([]);
    }));
  }
  function models(items, preview=false) {
    ++modelRequest;
    if (openPicker && ![modeButton,attach].includes(openPicker.trigger) && !openPicker.trigger.dataset.defaultModel) closePicker();
    catalog = items;
    previewCatalog = preview;
    refreshDefaultLabels();
    modelList.hidden = !embedded() || !active;
    if (!items.length) return showModelRetry();
    setupPickers(modelList,pendingChoice,false,preview);
    detail.querySelector('.cx-pickers')?.refresh();
  }

  async function loadModels() {
    const seq = ++modelRequest;
    if (!catalog.length) modelList.replaceChildren(node('small','正在获取模型…'));
    try {
      const items = await readModelCatalog(activeAgent);
      if (seq !== modelRequest || !embedded() || !active) return;
      if (catalog.length && items?.length) {
        catalog = items;
        previewCatalog = false;
        refreshDefaultLabels();
        modelList.syncChoice?.();
        detail.querySelector('.cx-pickers')?.syncChoice?.();
      } else models(items || []);
    } catch {
      if (seq === modelRequest && embedded() && active && !catalog.length) models([]);
    }
  }
  const localLists = ['today','recent','deadlines'];
  const optionalText = [...localLists,'pdf_split','brief','digest'];
  const labels = {waiting:'待发送或领取', reading:'处理中', review:'待确认建案', done:'已完成', failed:'未完成', cancelled:'已取消', expired:'操作记录'};
  const examples = {
    pdf_split:'可补充命名或分件要求，例如在标题前加上文件日期',
    filing:'补充立案要求（选填），例如需重点核对的当事人或申请事项',
    study:'输入法律争议，或选择预置问题后补充案情…',
    create_case:'粘贴案情或补充建案要求…',
    save_article:'在这里粘贴网址或文章正文，也可以拖入文件…',
    add_todo:'例如，明天下午三点提醒我核对证据目录',
    archive:'补充归档说明（选填）',
    research:'例如，检索知识库中关于工程款优先受偿权的文章',
    inventory:'例如，核对合同、验收单和付款凭证是否齐全',
    brief:'补充晨报要求（选填）',digest:'补充回顾要求（选填）',
    find_case:'输入案号、当事人或案件关键词',
    notes:'在这里粘贴讨论记录，或拖入文件…'
  };
  const baseHint = request.placeholder;
  let active = false, visible = false, busy = false, kind = 'custom', files = [], target = null;
  let workflow = null, splitPDF = null, materialAccess = false;
  let rows = [], selected = '', preparedId = '', detailSeq = 0;
  let pendingJump;
  let updateSeq = 0, timer = 0, mode = '';
  const tracking = () => window.frameElement && window.parent.StellaTrackWorkBuddy;
  const handoff = () => tracking() ? parent.StellaWorkBuddyHandoff : window.StellaWorkBuddyHandoff;
  const running = state => state === 'waiting' || state === 'reading';
  function button(text, fn, cls='wb-tool') {
    const b = node('button', text, cls);
    b.addEventListener('click', fn);
    return b;
  }
  function notice(text='') {
    status.textContent = text;
    status.hidden = !text;
  }
  async function api(operation='', payload, mode='', confirmation='', handoffModel='', keepOnce) {
    const options = {cache:'no-store', headers:{'X-Stella-Tasks':'1'}};
    if (operation === 'recent') {
      options.headers['X-Stella-Recent'] = '1';
      operation = '';
    }
    if (operation === 'open') {
      payload.launched_at = Date.now()/1000;
      handoff()?.rememberLaunch(payload.launched_at);
    }
    if (payload) {
      options.method = 'POST';
      if (payload instanceof FormData) {
        options.body = payload;
        options.headers['X-Stella-Materials'] = 'originals-v1';
        if (payload.has('folder_file')) options.headers['X-Stella-Folder-Drop'] = '1';
      }
      else {
        options.headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify(payload);
      }
    }
    if (!operation && payload instanceof FormData && !['handoff','supplement'].includes(payload.get('kind'))) {
      if (activeAgent === 'harness') options.headers['X-Stella-Goal-Rounds'] = String(wb.harness.rounds());
      if (selectableMode()) {
        options.headers['X-Stella-Codex-Mode'] = mode;
        if (confirmation) options.headers['X-Stella-Confirmation'] = confirmation;
      }
      options.headers['X-Stella-Retention'] = (keepOnce ?? wb.workspace.retention()) || 'temporary';
      options.headers['X-Stella-Layout'] = layout;
    }
    if (!embedded() && !operation && handoffModel) options.headers['X-Stella-Model'] = handoffModel;
    if (embedded() && payload instanceof FormData && payload.get('kind') === 'supplement') {
      if (payload.has('model')) {
        options.headers['X-Stella-Model'] = payload.get('model');
        options.headers['X-Stella-Effort'] = payload.get('effort') || '';
        payload.delete('model'); payload.delete('effort');
      }
    } else if (embedded() && payload instanceof FormData && catalog.length && pendingChoice.model && payload.get('kind') !== 'handoff') {
      options.headers['X-Stella-Model'] = pendingChoice.model;
      if (pendingChoice.effort) options.headers['X-Stella-Effort'] = pendingChoice.effort;
    }
    const data=await taskRequest(apiBase(),operation,options);
    if (operation === 'open' && data.launched_at && data.launched_at !== payload.launched_at)
      handoff()?.rememberLaunch(data.launched_at);
    return data;
  }
  // Searching another enabled connector may read local list metadata only.
  // Detail, continuation, files and every write still use the selected agent.
  function readJournal(recipient,query,saved,signal) {
    const options={cache:'no-store',headers:{'X-Stella-Tasks':'1'},signal};
    if(!saved) options.headers['X-Stella-History']='1';
    if(saved || query) {
      options.method='POST';
      options.headers['Content-Type']='application/json';
      options.body=JSON.stringify(saved || {query});
    }
    return taskRequest('/api/'+recipient+'/tasks',saved?'history':query?'search':'',options);
  }
  async function taskRequest(base,operation,options) {
    const res = await fetch(base + (operation ? '/' + operation : ''), options).catch(error=>{
      if(error instanceof TypeError) error.status=0;
      throw error;
    });
    const data = await res.json().catch(() => null);
    if (operation==='search' && res.status===404) throw new Error('本机服务尚未支持临时任务搜索，请更新后重试。');
    if (!res.ok || !data) {
      const error=new Error(typeof data?.detail === 'string' ? data.detail : '任务服务暂不可用，请稍后重试。');
      error.status=res.status;
      throw error;
    }
    return data;
  }
  function chip(type, text, fn, folderInfo) {
    const item = node(type==='case' ? 'div' : 'span','','wb-chip wb-chip-' + type);
    const label = folderInfo ? button('',()=>showFolder(folderInfo,label),'wb-folder-label') : node('span',text);
    if (folderInfo) {
      label.setAttribute('aria-expanded','false');
      const skipped = folderInfo.unsupported + folderInfo.unreadable;
      const note = folderInfo.selection && folderInfo.recipient!==activeAgent ? ' · 请重新选择' :
        skipped ? ' · 跳过 '+skipped+' 项' : '';
      label.append(node('span',text),node('small',folderInfo.names.length+' 份'+note),node('i','','wb-chevron'));
    }
    label.title = text;
    const remove = button('', () => { if(fn()!==false) { compose(); focusComposer(); } }, 'wb-remove');
    remove.append(node('i','','apex-close-icon-sm'));
    remove.title = '移除' + text;
    remove.setAttribute('aria-label',remove.title);
    item.append(icon({case:'link', task:'presets', file:'notes', article:'notes', folder:'folder'}[type]), label, remove);
    (type === 'file' || folderInfo ? materials : chips).append(item);
    return item;
  }
  function showFolder(info,label) {
    const open = label.getAttribute('aria-expanded') !== 'true';
    materials.querySelector('.wb-folder-list')?.remove();
    for (const b of materials.querySelectorAll('.wb-folder-label')) b.setAttribute('aria-expanded','false');
    if (!open) return;
    label.setAttribute('aria-expanded','true');
    const list = node('div','','wb-folder-list');
    const hint = info.selection ? '发送后按需调阅本机原件' : '发送时在本机制作临时副本';
    function page(start) {
      list.replaceChildren(node('strong',info.name+' · '+info.names.length+' 份 · '+hint));
      if (info.unsupported || info.unreadable)
        list.append(node('small','未纳入 '+info.unsupported+' 项不支持的格式、'+info.unreadable+' 项无法读取的材料。'));
      for (const path of info.names.slice(start,start+50)) list.append(node('div',path));
      if (start) list.append(button('上一页',()=>page(start-50),'wb-link'));
      if (start+50 < info.names.length) list.append(button('下一页',()=>page(start+50),'wb-link'));
      materials.scrollTop = 0;
    }
    materials.append(list);
    page(0);
  }
  let study = null, group = 'views', folder = null, filingType = 'auto', folderSeq = 0;
  const backToGrid = get('filing-back'), moreTools = get('filing-more'), steps = get('filing-steps');
  const defaultHeading = get('ask').textContent;
  const filingTypes = {auto:'自动识别',execution:'申请执行',civil:'一审民商事诉讼'};
  const localSources = {knowledge:'知识库', fada:'法答网', files:'本案索引'};
  const externalSources = {publicweb:'公开裁判', database:'专业案例库 MCP'};
  const sourceLabels = {article:'指定文章', ...localSources, ...externalSources};
  const filters = ['对照正反裁判','优先检索高层级法院','限定近三年'];
  function clearFolder() {
    ++folderSeq;
    folder = null;
  }
  let archiveChoice = null;
  function includeFolderOriginals() {
    return kind==='archive' && !!target && archiveChoice?.case===target && archiveChoice.files===files;
  }
  function resetOptions() {
    ++materialDraft;
    archiveChoice = null;
    selectedShortcut = null;
    splitPDF = null;
    if (workflow?.id==='pleadings' && target) delete target.scope;
    if (workflow) request.value = workflowNotes();
    workflow = null;
    wb.workspace.closeSheet();
    manualEntry = false;
    recentArticles=[];
    wb.workspace.hidePreview();
    if (study?.prompt && request.value === study.prompt) request.value = '';
    study = null;
    closeLibrary();
    clearFolder();
    filingType = 'auto';
    moreTools.setAttribute('aria-expanded','false');
  }
  function toggle(label, checked, click) {
    const item = button(label, () => {
      click();
      compose();
      [...options.querySelectorAll('button')].find(b => b.textContent === label)?.focus({preventScroll:true});
    });
    item.setAttribute('aria-pressed', String(checked));
    return item;
  }
  function optionRow(label, items, style) {
    const row = node('div','','wb-option-row');
    row.setAttribute('role','group');
    row.setAttribute('aria-label',label);
    row.append(node('strong',label));
    if (style === 'single') {
      const segments = node('div','','wb-categories');
      items.forEach(item => item.classList.remove('wb-tool'));
      segments.append(...items);
      row.append(segments);
    } else {
      if (style === 'multiple') {
        row.classList.add('wb-multiple');
        items.forEach(item => item.prepend(icon('copied')));
      }
      row.append(...items);
    }
    options.append(row);
  }
  function usePreset(preset) {
    closeLibrary();
    if (request.value.trim() && request.value !== study?.prompt && preset && request.value !== preset.question) {
      notice('已有草稿，如何使用「' + preset.title + '」？');
      const keep = button('保留并补充问题', () => applyPreset(preset,request.value));
      status.append(keep, button('仅使用预置问题', () => applyPreset(preset,'')),
        button('取消', () => { notice(); request.focus(); }));
      keep.focus();
      return;
    }
    applyPreset(preset,preset ? '' : request.value);
  }
  function studyOptions(preset, sources, article) {
    return {preset, article, prompt:preset?.question || '', sources, open:!!preset?.keepMcp || !sources.size, side:preset?.caseSide ? '原告' : '',
      filters:new Set(), format:preset?.exportPack ? '知识包' : '标准版'};
  }
  function presetSources(preset) {
    // The shared AI panel presets also select local libraries for case searches.
    const sources = new Set(!preset || preset.group === 'cases' ? ['publicweb'] : preset.kinds);
    if (study?.article) {
      sources.delete('knowledge');
      sources.add('article');
    }
    if (!target || target.scope || !study?.sources.has('files')) sources.delete('files');
    else sources.add('files');
    return sources;
  }
  function applyPreset(preset, draft) {
    workflow = null;
    study = studyOptions(preset, presetSources(preset), study?.article);
    kind = 'study';
    request.value = [study.prompt, draft].filter(Boolean).join('\n');
    closeCases();
    notice();
    compose();
    request.focus();
  }
  function changeSide(value) {
    const replace = text => text.replace(CASE_HUB_SIDE_PATTERN, (_,prefix) => prefix + value + '观点');
    request.value = replace(request.value);
    study.prompt = replace(study.prompt);
    study.side = value;
  }
  function checkStudy() {
    const {sources, format} = study;
    function invalid(message) {
      setStudyOpen(true);
      notice(message);
      options.querySelector('button')?.focus();
      return false;
    }
    if (isolated() && (sources.has('publicweb') || sources.has('database')))
      return invalid(activeAgent === 'kimi' ? 'Kimi 仅使用已授权的本地来源，请移除外部来源后发送。' : '隔离模式不能检索外部来源。请改用原生模式或移除外部来源。');
    if (!sources.size && !files.length && !target?.scope) return invalid('请添加材料或选择检索来源。');
    const hasKnowledge = sources.has('knowledge') || sources.has('article');
    if (format === '知识包' && !hasKnowledge && !sources.has('fada')) return invalid('请选择知识库或法答网。');
    const scopes = [];
    if (sources.has('article')) scopes.push('article_details');
    if (sources.has('knowledge')) {
      scopes.push('knowledge');
      if (format === '知识包') scopes.push('article_details');
    }
    if (sources.has('files')) scopes.push('case_materials');
    return wb.check({scopes},send);
  }
  function setStudyOpen(open) {
    study.open = open;
    settings.setAttribute('aria-expanded', String(open));
    options.hidden = !open;
  }
  settings.onclick = () => setStudyOpen(!study.open);
  options.addEventListener('keydown', e => {
    if (study && e.key === 'Escape' && !e.isComposing) {
      e.stopPropagation();
      setStudyOpen(false);
      settings.focus();
    }
  });
  function removeArticle() {
    study.sources.delete('article');
    study.article = null;
    study.open = true;
  }
  function showStudy() {
    const {sources, preset} = study;
    const summary = Object.keys(sourceLabels).filter(k => sources.has(k)).map(k => sourceLabels[k]);
    if (target?.scope) summary.push('所选案件材料');
    if (!target?.scope && study.article && sources.size === 1 && !files.length) summary[0] = '仅指定文章';
    if (!summary.length) summary.push(files.length ? '仅附件' : '请选择来源');
    if (study.side) summary.push(study.side);
    if (study.format !== '标准版') summary.push(study.format);
    if (study.filters.size) summary.push(study.filters.size + ' 项偏好');
    get('summary').textContent = summary.join(' · ');
    setStudyOpen(study.open);
    const change = (set, key) => set.has(key) ? set.delete(key) : set.add(key);
    const sourceButtons = labels => Object.entries(labels).map(([key,name]) => {
      if (key === 'knowledge' && study.article) return toggle(sourceLabels.article, true, removeArticle);
      if (key === 'files' && target?.scope) return button('更改选材',()=>get('scope-trigger').click());
      if (key === 'files' && !target) return button(name, () => relate.click());
      return toggle(name,sources.has(key), () => {
        change(sources,key);
        if (!sources.has('publicweb') && !sources.has('database')) study.filters.clear();
      });
    });
    optionRow('Stella 本地',sourceButtons(localSources), 'multiple');
    if (!isolated()) optionRow(agentName(),sourceButtons(externalSources), 'multiple');
    else if (sources.has('publicweb') || sources.has('database')) {
      options.append(button('移除外部来源和对应预设', () => {
        sources.delete('publicweb'); sources.delete('database');
        study.preset = null;
        study.filters.clear();
        compose();
      }));
    }
    if (preset?.caseSide) optionRow('研究立场',['原告','被告'].map(s => toggle(s,study.side === s, () => changeSide(s))), 'single');
    if (sources.has('publicweb') || sources.has('database')) {
      optionRow('检索偏好',filters.map(f => toggle(f,study.filters.has(f), () => change(study.filters,f))), 'multiple');
    }
    optionRow('报告结构',['标准版','紧凑版','专题版','知识包'].map(f => toggle(f,study.format === f, () => { study.format = f; })), 'single');
    const hints = [];
    if (study.limited) hints.push('部分限定范围、附件或外部来源无法带入，请核对本次来源，按需重新添加材料。');
    if (preset) hints.push('预设仅供起草，可调整问题和来源，以当前选择为准。');
    if (sources.has('files')) hints.push('按关键词查本案已索引正文，未索引或扫描材料请另行添加。');
    if (isolated()) hints.push(activeAgent === 'kimi' ? 'Kimi 仅使用本次授权的本地资料。' : '本次仅使用所选本地资料。外部检索可改用原生模式。');
    else if (sources.has('publicweb') || sources.has('database')) hints.push('外部检索使用 ' + agentName() + ' 可用的网页或已授权 MCP，仅发送去标识的检索词。');
    if (study.format === '知识包') hints.push('下载包包含报告和本次命中的原文。');
    if (hints.length) options.append(node('small',hints.join(' ')));
  }
  const groups = library.querySelector('.wb-categories'), questions = library.querySelector('.wb-study-list');
  const questionIcons = {
    'kb-views':'save_article', 'fada-views':'notes', 'compare-views':'copy',
    'public-cases':'find_case', 'database-cases':'link', 'adverse-cases':'filing',
    'issue-evidence':'inventory', 'research-brief':'notes', 'knowledge-pack':'archive'
  };
  for (const [id,title] of Object.entries(CASE_HUB_QUESTION_GROUPS)) {
    const tab = button(title, () => {
      group = id;
      showQuestions();
      tab.focus({preventScroll:true});
    }, '');
    tab.dataset.group = id;
    groups.append(tab);
  }
  function showQuestions() {
    for (const tab of groups.children) tab.setAttribute('aria-pressed',String(tab.dataset.group === group));
    questions.replaceChildren();
    for (const [id,preset] of Object.entries(CASE_HUB_QUESTIONS)) {
      if (preset.group !== group || (isolated() && preset.kinds.includes('publicweb'))) continue;
      const b = button('', () => usePreset(preset), 'wb-study-item');
      b.title = preset.question;
      const sources = [...presetSources(preset)].map(k => sourceLabels[k]);
      if (preset.keepMcp) sources.push('需勾选专业案例库');
      b.append(icon(questionIcons[id]), node('strong',preset.title), node('small',sources.join(' · ') || '需关联案件或添加材料'));
      if (study?.preset === preset) {
        b.setAttribute('aria-current','true');
        b.append(icon('copied'));
      }
      questions.append(b);
    }
  }
  function closeLibrary() {
    library.hidden = true;
    presets.setAttribute('aria-expanded','false');
  }
  presets.prepend(icon('presets'));
  get('public').prepend(icon('find_case'));
  presets.onclick = () => {
    if (!library.hidden) return closeLibrary();
    closeCases();
    notice();
    if (study?.preset && !(isolated() && study.preset.group === 'cases')) group = study.preset.group;
    showQuestions();
    library.hidden = false;
    presets.setAttribute('aria-expanded','true');
    groups.querySelector('[aria-pressed=true]').focus({preventScroll:true});
    library.scrollIntoView({block:'nearest'});
  };
  library.onkeydown = e => {
    if (e.isComposing) return;
    const tabs = [...groups.children].filter(t => !t.hidden), items = [...questions.children];
    const current = items.indexOf(e.target);
    if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
      const index = tabs.findIndex(t => t.dataset.group === group);
      const tab = tabs[(index + (e.key === 'ArrowLeft' ? -1 : 1) + tabs.length) % tabs.length];
      tab.click();
    } else if (e.key === 'ArrowDown') items[(current + 1) % items.length].focus();
    else if (e.key === 'ArrowUp') {
      if (current === 0) groups.querySelector('[aria-pressed=true]').focus();
      else items.at(current < 0 ? -1 : current - 1).focus();
    } else if (e.key === 'Escape') { closeLibrary(); presets.focus(); }
    else return;
    e.preventDefault();
    e.stopPropagation();
  };
  get('public').onclick = () => {
    if (!study || !study.sources.has('publicweb')) usePreset(null);
    else if (study.article) {
      study.sources.delete('publicweb');
      study.filters.clear();
      study.preset = null;
      compose();
      request.focus();
    }
    else { resetOptions(); kind = 'custom'; compose(); request.focus(); }
  };
  // The standalone task frame shares AI Enhance's layout picker, but has no ask history.
  window.showToast ??= (text, type) => {
    if (window.frameElement && window.parent.showToast) return window.parent.showToast(text, type);
    const host = document.getElementById('ask-word-export-modal');
    const target = host && !host.hidden ? host.querySelector('.ask-word-export-tip') : detail.querySelector('[role=status]');
    const history = document.querySelector('.workbuddy-activity:not([hidden]) #workbuddy-activity-message');
    if (target?.getClientRects().length) target.textContent = text;
    else if (history) history.textContent = text;
    else notice(text);
  };
  function caseRecord(task) {
    return Boolean(task?.workflow);
  }
  function nativeAnswer(task) {
    return task && !task.workflow && !task.receipt && !task.drafting &&
      !['pdf_split','create_case','filing','archive','add_todo','save_article','notes'].includes(task.kind) &&
      (!window.frameElement || typeof parent.openTaskAnswer==='function');
  }
  function resultLink(task,style='btn-primary') {
    const agent=activeAgent;
    if (task.organizer_id) return button('打开整理预览', () => window.StellaOrganizerEntry.open({
      caseId:task.case?.case_id || task.case_id, title:task.case?.title || task.subject, agent, draftId:task.organizer_id
    }),style);
    if (caseRecord(task)) return button('在案件中台查看',()=>StellaCaseTaskResults.navigate(task,agent),'wb-primary');
    if (!nativeAnswer(task)) return null;
    return button('在 AI 增强查看',async ()=>{
      try {
        if (!window.frameElement) {
          sessionStorage.setItem('apex:open-task-answer',JSON.stringify({agent,id:task.id,archived:!!task.archived}));
          location.assign('/');
          return;
        }
        const result = task.artifacts ? task : await api(task.archived?'saved':'details',{id:task.id});
        await parent.openTaskAnswer({question:result.request || result.title,answer:result.result,agent,
          artifacts:result.artifacts,createdAt:result.created_at,layout:result.layout || task.layout});
      } catch { window.showToast('问答加载失败，请刷新重试。','error'); }
    },style);
  }
  // The split report is generated by Stella. Keep its original text for copy and export.
  function splitReport(text) {
    const [heading,...parts] = text.split('\n\n');
    const entries = parts.map(part=>/^- (第 \d+(?:–\d+)? 页) · (.+\.pdf)$/.exec(part));
    if (!entries.length || !entries.every(Boolean)) return null;
    const report = node('article','','wb-result cx-files');
    const title = node('div','','cx-files-title');
    title.append(icon('folder'),node('span',heading));
    const list = node('ol');
    list.setAttribute('aria-label','分件清单');
    let shown = 0;
    const next = button('显示更多分件',()=>{
      const first = shown;
      show();
      const file = list.children[first];
      file.tabIndex = -1;
      file.focus({preventScroll:true});
      file.scrollIntoView({block:'nearest'});
    },'wb-link');
    function show() {
      for (const [,pages,name] of entries.slice(shown,shown+50)) {
        const file = node('li');
        file.append(node('span',pages),node('span',name));
        list.append(file);
        shown++;
      }
      next.hidden = shown === entries.length;
      next.textContent = '显示更多分件（还有 '+(entries.length-shown)+' 份）';
    }
    show();
    report.append(title,list,next);
    return report;
  }
  function resultBody(text,task,inline=false) {
    if ((!inline && nativeAnswer(task)) || (caseRecord(task) && !wb.harness.readOnly())) return document.createDocumentFragment();
    if (task?.kind === 'pdf_split') {
      const report = splitReport(text);
      if (report) return report;
    }
    const article = node('article','','wb-result ask-markdown');
    article.innerHTML = renderAskMarkdown(text, true);
    return article;
  }
  function resultActions(task, text, index = null) {
    const tools = node('div','','wb-compose-tools wb-result-tools');
    tools.setAttribute('role','group');
    tools.setAttribute('aria-label','复制与导出');
    if (index===null) {
      const link=resultLink(task,'wb-tool wb-open-answer');
      if (link) tools.append(link);
      if (caseRecord(task) || task.organizer_id) {
        tools.setAttribute('aria-label','打开成果');
        return tools;
      }
    }
    const endpoint = apiBase() + (task.archived ? '/saved-export' : '/export');
    const downloads = window.frameElement && window.parent.ApexDownloads;
    const feedback = node('small');
    feedback.setAttribute('role','status');
    const reportError = error => {
      if (tools.isConnected) feedback.textContent = error;
      else window.showToast(error,'error');
    };
    const caseId = Number(task.case?.case_id || 0);
    const title = (text.match(/^#\s+(.+)$/m)?.[1] || (task.study ? '法律研究报告' : task.title) || '任务结果')
      .replace(/[\\/:*?"<>|\x00-\x1f]/g,'').trim().slice(0,72) || '任务结果';
    const params = {id:task.id};
    if (task.archived) params.revision=task.revision;
    if (index !== null) Object.assign(params,{chat_index:index,revision:task.revision});
    async function save(el, format, layout, destination) {
      const name = format === 'zip' ? '研究知识包.zip' : title + '.' + format;
      const options = {method:'POST', headers:{'Content-Type':'application/json','X-Stella-Tasks':'1'},
        body:JSON.stringify({...params,format,layout})};
      el.disabled = true;
      feedback.textContent = '';
      try {
        const response = downloads ? await downloads.fetch(endpoint, options, {
          name, category:'ai', source:'AI 扩展任务中心', case_id:caseId, purpose:destination === 'case' ? 'case' : 'other'
        }) : await fetch(endpoint,options);
        if (!response.ok) throw new Error((await response.json()).detail || '导出未完成。');
        const blob = await response.blob();
        if (destination === 'case') {
          const saved = await downloads.saveBlobToCase(blob,caseId);
          window.showToast('已保存到案件文件夹 · ' + saved.destination,'success');
          return;
        }
        const a = node('a');
        a.download = name;
        a.href = downloads ? downloads.objectURL(blob) : URL.createObjectURL(blob);
        document.body.append(a);
        a.click();
        a.remove();
        if (a.href.startsWith('blob:')) setTimeout(() => URL.revokeObjectURL(a.href), 60000);
      } catch (error) { reportError(error.message || '导出失败，请重试。'); }
      finally { el.disabled = false; }
    }
    const copyLabel = node('span','复制回答');
    const copy = button('', async () => {
      try {
        await navigator.clipboard.writeText(text);
        copy.replaceChildren(icon('copied'),node('span','已复制'));
        setTimeout(() => copy.replaceChildren(icon('copy'),copyLabel), 1400);
      } catch { reportError('复制失败，请手动选择内容。'); }
    });
    const word = button('导出 Word', () => openAskWordExportModal(null,word,{
      caseId:downloads ? caseId : 0, caseTitle:task.case?.title, layout:task.layout, question:task.request, answer:text,
      onExport:(layout,destination) => save(word,'docx',layout,destination)
    }));
    copy.append(icon('copy'),copyLabel);
    const extra=node('div','','wb-compose-tools');
    if(task.drafting) extra.append(copy);
    else tools.append(copy);
    extra.append(word,button('导出 MD', e => save(e.currentTarget,'md')));
    if (index === null && task.study?.format === '知识包') {
      tools.append(button('下载研究知识包', e => save(e.currentTarget,'zip')));
    }
    if (downloads && caseId) extra.append(button('保存到案件', () => openAskWordExportModal(null,word,{
      caseId, caseTitle:task.case.title, layout:task.layout, question:task.request, answer:text, destination:'case',
      onExport:(layout,destination) => save(word,'docx',layout,destination)
    })));
    if (!task.interrupted) extra.append(button('引用这条回答',()=>wb.workspace.followup(extra,text,task)));
    tools.append(wb.workspace.toolDetails(task.drafting?'复制或导出回答':'导出与更多',extra),feedback);
    return tools;
  }

  function folderSource() {
    return {folder:folder.path, type:filingType, subfolders:[...folder.selected], case_id:target?.case_id};
  }
  async function localData(path, body) {
    const res = await fetch('/api/' + path, body ? {method:'POST', headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {cache:'no-store'});
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || '未能读取材料来源。');
    return data;
  }
  async function selectFolder(fromCase, draft) {
    const seq = ++folderSeq;
    const previous = !fromCase && !folder?.pending ? folder : null;
    folder = {pending:true, choices:[], items:[], keys:new Set(), selected:new Set()};
    compose();
    notice(fromCase ? '正在读取案件文件夹…' : '请选择立案材料所在的文件夹。');
    try {
      const binding = fromCase ? await localData('case-manager/cases/' + target.case_id + '/folder-binding')
        : draft?.path ? {folder_path:draft.path} : await localData('automated-filing/folder/select', {});
      if (seq !== folderSeq || !active) return;
      if (binding.cancelled) { folder = previous; compose(); focusComposer(); return notice(); }
      const root = binding.real_path || binding.folder_path;
      // History and manually picked folders may be unrelated to the tab's initial case.
      const detached = fromCase && draft?.path && (!binding.available || root !== draft.path);
      if (detached && draft.bound) throw new Error('案件目录已变更，请在立案页重新选择材料。');
      if (fromCase && !detached && (!binding.bound || !binding.available)) throw new Error('此案件没有可用的绑定目录，请直接选择材料文件夹。');
      const path = draft?.path || root;
      const sub = await localData('automated-filing/folders',{folder_path:path});
      if (seq !== folderSeq || !active) return;
      if (!fromCase || detached) target = null;
      folder = {path, detached, name:path.split(/[\\/]/).filter(Boolean).pop(), choices:sub.items, selected:new Set(draft?.subfolders), keys:new Set(), items:[]};
      closeCases();
      notice();
      if (draft?.browse || (fromCase && !draft?.path && sub.items.length)) { folder.browse = true; compose(); }
      else await listMaterials(draft?.selected);
    } catch (e) { if (seq === folderSeq) { folder = previous; compose(); notice(e.message); } }
  }
  function useCaseFolder() { return selectFolder(true); }
  async function listMaterials(selectedPaths, refresh=false) {
    const seq = ++folderSeq;
    const previous = refresh ? new Set(folder.keys) : null;
    const known = refresh ? new Set(folder.items.map(item=>item.key)) : null;
    folder.keys.clear();
    folder.pending = true;
    folder.browse = false;
    folder.items = [];
    folder.omitted = [];
    compose();
    notice('正在读取文件清单…');
    try {
      const [data, directories] = await Promise.all([api('filing-files',folderSource()),
        refresh ? localData('automated-filing/folders',{folder_path:folder.path}) : null]);
      if (seq !== folderSeq) return;
      if (directories) folder.choices = directories.items;
      folder.scanError = '';
      folder.items = data.items;
      const selected = Array.isArray(selectedPaths) ? new Set(selectedPaths) : null;
      folder.keys = new Set(data.items.filter(f => previous ? previous.has(f.key) :
        !selected || selected.has(f.relative_path)).map(f => f.key));
      folder.omitted = data.omitted;
      folder.omittedReasons = data.omitted_reasons;
      const added = known ? data.items.filter(item=>!known.has(item.key)).length : 0;
      notice(!folder.items.length ? '未找到可用材料，请检查扫描范围和未纳入原因。' :
        previous ? '已重新扫描。新增或变更 ' + added + ' 份，原选中失效 ' + (previous.size-folder.keys.size) + ' 份。' +
          (added ? '新增或变更的文件需手动勾选。' : '') :
        selected && selected.size !== folder.keys.size ? '部分已选原件未匹配，请核对材料清单。' : '');
    } catch (e) {
      if (seq === folderSeq) { folder.scanError = e.message; notice(e.message); }
    } finally {
      if (seq === folderSeq) { folder.pending = false; compose(); }
    }
  }
  function filingScope() {
    const details = node('details','','wb-filing-scope');
    const scopes = folder.selected.size ? [...folder.selected] : [folder.path];
    const counts = new Map();
    const omitted = folder.omitted || [];
    function record(path, excluded) {
      const parent = path.split(/[\\/]/).slice(0,-1).join('/') || '本层文件';
      const row = counts.get(parent) || {total:0, excluded:0};
      row.total++;
      if (excluded) row.excluded++;
      counts.set(parent,row);
    }
    folder.items.forEach(item=>record(item.relative_path || item.name,false));
    omitted.forEach(path=>record(path,true));
    details.append(node('summary',(folder.selected.size ? '仅扫描所选子目录' : '扫描整个文件夹') +
      '（含下级目录） · 共 ' + (folder.items.length+omitted.length) + ' 个文件 · 可选 ' + folder.items.length +
      ' 个 · 未纳入 ' + omitted.length + ' 个'));
    for (const path of scopes) details.append(node('div',path));
    for (const [name,row] of counts) {
      details.append(node('div',name+'　'+row.total+' 个'+(row.excluded ? '，其中未纳入 '+row.excluded+' 个' : '')));
    }
    details.append(node('small','按原文件计数，多页 PDF 计为一个文件。隐藏文件和隐藏目录不计入。'));
    return details;
  }
  const guide = get('guide');
  const caseGuides = {
    pleadings: {
      title:'起草诉讼与仲裁文书',hint:'按本次程序地位推荐，可多选目标或只生成其中一项。',
      result:'审阅文书与证据'
    },
    timeline: {
      title:'选择能说明事件先后的材料', hint:'可选合同、往来记录、付款凭证或裁判文书。补充起止日期或材料由哪一方提供。',
      result:'核对事件与出处', label:'事件范围', choices:['全部事件','履行经过','诉讼与仲裁程序']
    },
    case_visualization: {
      title:'这张图要说明什么？', hint:'选择合同、流水或双方陈述，写明要展示的主体、资金往来或争点。',
      result:'查看图稿', label:'图稿模板',
      choices:['自动选图','当事人及法律关系图','资金流向图','争点与双方意见对照表','证据链与待证事实图'],
      templates:['','party-relationships','fund-flow','issues-positions','evidence-chain']
    },
    material_analysis: {
      title:'选择要比对的材料', hint:'可同时提供双方陈述和相关证据，补充需要查明的问题或重点核对的金额。',
      result:'核对分析依据', label:'分析重点', choices:['综合分析','比对双方陈述','核查金额','查找证据缺口']
    },
    knowledge_match: {
      title:'要检索哪个案件问题？', hint:'写明案情和争议焦点，或提供案件材料。智能体将从 Stella 本地知识库查找相关观点和出处。',
      result:'查看关联知识', label:'检索立场', choices:['对照双方','原告或申请人','被告或被申请人']
    },
    fact_check: {
      title:'添加待核对文书和证据', hint:'可同时选入文书与证据，再指定待核对文书。也可在要求中粘贴原文或指定文件夹内的文书。',
      result:'核对原句与出处', document:'待核对文书'
    },
    evidence_book: {
      title:'添加拟提交文书和证据', hint:'根据起诉状、答辩状等文书编排证据目录，逐项说明待证事实和证明目的。可在要求中粘贴文书。',
      result:'核对目录草稿', document:'拟提交文书'
    },
    case_research: {
      title:'准备案件研究要点', hint:'提供案情、双方主张或已有的案件要点草稿，写明要进一步研究的争议。',
      result:'审阅研究要点', label:'研究重点', choices:['梳理全案','梳理攻防观点','完善已有草稿','准备庭审提纲']
    }
  };
  function workflowNotes() {
    const text = request.value, prefix = workflow.prefill;
    if (!prefix) return text;
    // Users can add their own notes before or after the generated instruction.
    return text.replace(text.includes(prefix+'\n') ? prefix+'\n' : prefix,'');
  }
  function workflowReady() {
    if (workflow?.id==='pleadings') return drafts.ready();
    return !!(files.length || target?.scope || workflowNotes().trim());
  }
  function showCaseGuide() {
    const config = caseGuides[workflow.id];
    const first = !manualEntry && !target && !workflowReady() &&
      !['knowledge_match','case_research','pleadings'].includes(workflow.id);
    const recommend = workflow.diagramTemplates === null;
    guideTitle(recommend ? '先推荐图稿模板' : config.title, recommend ? '本次只交回模板选择建议和理由。' : config.hint);
    presets.hidden = get('public').hidden = true;
    if (first) {
      guide.classList.add('wb-guide-first');
      request.hidden = get('toolbar').hidden = get('after-compose').hidden = true;
      const row = node('div','','wb-filing-actions');
      guide.after(casePanel);
      relate.lastChild.textContent = '从案件选择';
      row.append(button('选择文件',()=>picker.click(),'btn-primary'), button('选择文件夹',chooseFolder), relate,
        button(config.document ? '粘贴文书' : '直接输入案情',()=>{
          manualEntry = true;
          closeCases();
          request.value += '\n';
          compose();
          focusComposer();
          request.setSelectionRange(request.value.length,request.value.length);
        }));
      guide.append(row);
    } else {
      request.hidden = get('extra-tools').hidden = false;
      moreTools.hidden = true;
      moreTools.setAttribute('aria-expanded','true');
      if(workflow.id!=='pleadings') guide.lastChild.append(node('small',
        target ? '可补充案情和问题，或选取本案材料、添加本地材料。' : '请补充案情、问题或材料后再发送。'));
    }
    checkReady();
  }
  function showCaseOptions() {
    if (workflow.id==='pleadings') return drafts.render(options);
    const {document:role, label, choices} = caseGuides[workflow.id];
    if (role) {
      const docs = files.filter(f=>!f.folder).map(f=>[f,'附件 · '+f.name]);
      for (const path of target?.scope?.paths || []) {
        if (path !== '__CASE_ROOT__' && !path.endsWith('/')) docs.push([path,'案件文件 · '+path]);
      }
      if (!docs.some(([key])=>key === workflow.doc)) workflow.doc = null;
      if (!docs.length || request.hidden) return;
      const select = button('',()=>pick(select,()=>({
        caption:role, choices:[[null,'按材料和要求识别'],...docs], selected:workflow.doc,
        onPick(value) { workflow.doc = value; update(); }
      }),false));
      function update() {
        const name = docs.find(([key])=>key === workflow.doc)?.[1] || '按材料和要求识别';
        select.title = name;
        select.replaceChildren(node('span',name),node('i','','wb-chevron'));
      }
      update();
      const group = node('div','','cx-pickers wb-document-picker');
      group.append(select);
      optionRow(role,[group]);
    } else if (request.hidden || workflow.diagramTemplates === null || workflow.diagramTemplates?.length) {
      // A handoff can include multiple native templates, including ones outside the shortcut list.
      return;
    } else {
      // Keep the open case picker and any unconfirmed selections intact.
      const buttons = choices.map((name,i)=>{
        const item = button(name,()=>{
          workflow.choice = i;
          buttons.forEach(b=>b.setAttribute('aria-pressed',String(b === item)));
        });
        item.setAttribute('aria-pressed',String(workflow.choice === i));
        return item;
      });
      optionRow(label,buttons,'single');
    }
    options.hidden = false;
  }
  function workflowRequest() {
    const config = caseGuides[workflow.id];
    let instruction = '';
    if (workflow.doc) {
      instruction = config.document+'：'+(typeof workflow.doc === 'string' ? '案件文件 '+workflow.doc : '附件 '+workflow.doc.name);
    } else if (workflow.choice && !config.templates) {
      instruction = config.label+'：'+config.choices[workflow.choice];
    }
    return [request.value.trim() || workflow.prompt,instruction].filter(Boolean).join('\n');
  }
  const quickPrompts = {
    create_case:['核对建案材料','识别后会生成草稿。选好委托人并确认后才会建案。'],
    pdf_split:['选择一份 PDF 合集','按内容识别每份文件的起止页和标题，在原件旁新建文件夹保存，保留原件。'],
    archive:['确认归档原件','请核对案件和文件。发送后，原件将保存到该案件的绑定目录。'],
    inventory:['要重点核对哪些材料？','不填也可以。会按类别清点已登记的材料，列出需要核实的缺口。'],
    save_article:['粘贴文章链接或正文','优先使用原文链接。收录时会保留来源，生成目录和摘要。'],
    add_todo:['要提醒你做什么？','写下事项和提醒时间。需要时可关联案件。'],
    research:['想在知识库里查什么？','从 Stella 知识库查找相关资料，附上原文片段和链接。'],
    notes:['粘贴要整理的讨论内容','整理为去标识的知识笔记，按问题、依据、结论和待核事项收录。'],
    recent:['核对要总结的文章','总结所选文章，可添加材料对照阅读。'],
    today:['检查今天的安排','核对今天的开庭和未完成待办，标出冲突和空档。'],
    deadlines:['核对未来七天的期限','仅核对已登记的保全、上诉和异议期限，包含今天。'],
    brief:['工作日早上 8:30','汇总当天开庭和未完成待办，优先列出时间冲突。请在 WorkBuddy 确认设置。'],
    digest:['每周五 17:00','按主题回顾近七天收录的文章，附上原文链接。请在 WorkBuddy 确认设置。']
  };
  let manualEntry = false;
  function focusComposer() {
    if(workflow?.id==='pleadings') {
      request.focus({preventScroll:true});
      return;
    }
    const first = guide.querySelector('button') || options.querySelector('input:not(:disabled),button:not(:disabled)');
    const field = !request.hidden ? request : first || send;
    if (!field.closest('[hidden]')) field.focus({preventScroll:true});
    else chips.querySelector('button')?.focus({preventScroll:true});
  }
  backToGrid.onclick = () => {
    if (busy) return;
    const previous = shortcut();
    closeCases();
    closePicker();
    clearChoice();
    if (workflow?.id==='pleadings') {
      // The general-purpose prompt must never inherit a case, instructions or originals from a pleading.
      drafts.pause();
      request.value='';
      files=[];
      target=null;
    }
    resetOptions();
    kind = 'custom';
    notice();
    compose();
    const trigger = get('grid').querySelector('[data-wb-start="'+previous+'"]');
    (trigger || request).focus({preventScroll:true});
    (trigger || request).scrollIntoView({block:'nearest'});
  };
  function showSteps(labels,index) {
    steps.hidden = !labels;
    steps.replaceChildren();
    labels?.forEach((label,i) => {
      const item = node('li');
      item.append(node('span',String(i+1)),label);
      if (i === index) item.setAttribute('aria-current','step');
      item.classList.toggle('done',i < index);
      steps.append(item);
    });
  }
  async function selectPDF(event) {
    const trigger = event.currentTarget;
    trigger.disabled = true;
    notice('正在选择 PDF…');
    try {
      const choice = await api('pdf-select',{});
      if (!trigger.isConnected) return;
      notice();
      if (!choice.cancelled) {
        splitPDF = choice;
        untouchedEntry = false;
        compose();
        send.focus({preventScroll:true});
      }
    } catch(error) { if (trigger.isConnected) notice(error.message); }
    finally { trigger.disabled = false; }
  }
  function showExtras(open) {
    const optional = ['pdf_split','filing','brief','digest'].includes(kind);
    const collapse = optional && !open;
    moreTools.firstChild.textContent = collapse && request.value.trim() ? '补充要求将一并发送' :
      optional ? '补充要求与设置' : '更多设置';
    moreTools.setAttribute('aria-expanded',String(open));
    get('extra-tools').hidden = !open;
    request.hidden = collapse;
    presets.hidden = !open || kind === 'filing' || kind === 'pdf_split';
    get('public').hidden = presets.hidden || isolated();
    relate.hidden = kind === 'pdf_split' || kind === 'create_case' || (!open && kind !== 'filing' && !target && kind !== 'add_todo');
    if (!open) wb.workspace.closeSheet();
  }
  moreTools.onclick = () => {
    const open = moreTools.getAttribute('aria-expanded') !== 'true';
    closeCases();
    closePicker();
    closeLibrary();
    showExtras(open);
    if (open) { fitRequest(); if (kind === 'filing') request.focus(); }
  };
  function guideTitle(title, hint) {
    const mark = node('span','','wb-icon');
    mark.append(icon(shortcut()));
    const text = node('div');
    text.append(node('h3',title),node('p',hint));
    guide.append(mark,text);
  }
  function checkReady() {
    if (guide.hidden) return;
    const content = !!request.value.trim() || !!files.length;
    if (workflow) {
      const ready = workflowReady();
      if (workflow.id==='pleadings') {
        send.disabled = get('copy-task').disabled = !ready;
        return;
      }
      const config = caseGuides[workflow.id];
      if (!steps.children[Number(ready)]?.hasAttribute('aria-current')) {
        showSteps([config.document ? '选择文书与证据' : '准备案情与材料','确认并发送',
          workflow.diagramTemplates === null ? '查看模板建议' : config.result], Number(ready));
      }
      const hint = guide.querySelector('small');
      if (hint) hint.hidden = ready;
      send.disabled = get('copy-task').disabled = !ready;
      return;
    }
    const ready = kind === 'pdf_split' ? !!splitPDF : kind === 'archive' ? target && (files.some(f=>!f.folder) || includeFolderOriginals()) :
      kind === 'inventory' ? target || content :
      kind === 'recent' ? recentArticles.length : optionalText.includes(kind) || content;
    send.disabled = get('copy-task').disabled = !ready;
  }
  function showGuide(action) {
    const filing = kind === 'filing';
    const prompt = kind === 'inventory' && !target && !files.length
      ? ['输入案件信息','提供案号或当事人名称，方便定位案件。'] : quickPrompts[kind];
    const guided = filing || !!prompt || !!workflow;
    const quick = get('quick');
    quick.classList.toggle('wb-guided',guided);
    quick.classList.toggle('wb-filing',filing);
    get('ask').textContent = guided ? workflow?.title || action?.title || prompt?.[0] || '一张网自动化立案' : defaultHeading;
    backToGrid.hidden = !guided;
    guide.replaceChildren();
    guide.hidden = !prompt && !workflow;
    guide.classList.remove('wb-guide-first');
    showSteps(null);
    if ([attach,relate,casePanel].some(el=>el.parentElement!==picker.parentElement))
      picker.after(attach,relate,casePanel);
    get('toolbar').hidden = get('after-compose').hidden = false;
    send.disabled = get('copy-task').disabled = false;
    moreTools.hidden = !guided;
    if (!guided) {
      request.hidden = get('extra-tools').hidden = false;
      return;
    }
    const open = moreTools.getAttribute('aria-expanded') === 'true';
    if (filing) {
      const review = !!folder?.items.length && !folder.pending && !folder.browse && !folder.scanError;
      showSteps(['选择材料','确认并发送','核对立案信息'], Number(review));
      options.after(casePanel);
      get('toolbar').hidden = get('after-compose').hidden = !review;
      send.disabled = get('copy-task').disabled = !folder?.keys.size;
      showExtras(review && (open || !!request.value.trim()));
      return;
    }
    guide.dataset.group = workflow?.group || action?.group || '日程';
    if (workflow) return showCaseGuide();
    if (kind === 'pdf_split') {
      showSteps(['选择合集','确认并发送','打开拆分目录'], splitPDF ? 1 : 0);
      showExtras(!!splitPDF && (open || !!request.value.trim()));
      if (!splitPDF) {
        guide.classList.add('wb-guide-first');
        get('toolbar').hidden = get('after-compose').hidden = true;
        guideTitle(...prompt);
        const row = node('div','','wb-filing-actions');
        row.append(button('选择 PDF',selectPDF,'btn-primary'),attach);
        guide.append(row);
      } else {
        guideTitle(splitPDF.name + ' · ' + splitPDF.pages + ' 页',
          (isolated() ? 'Stella 自动提供带页码的整卷预览，' + agentName() + ' 可按需复核高清原页。' :
            '发送后将整份 PDF 的临时副本交给 ' + agentName() + ' 分析。') +
          'Stella 按原页序编号并命名，保存到原件旁的新文件夹。');
        guide.lastChild.append(button('更换 PDF',selectPDF,'wb-link'));
      }
      checkReady();
      return;
    }
    const pickCase = !target && (kind === 'archive' || (kind === 'inventory' && !files.length && !manualEntry && !request.value.trim()));
    const pickFiles = !files.length && (kind === 'archive' || (kind === 'create_case' && !manualEntry && !request.value.trim()));
    if (kind === 'archive') showSteps(['选择案件','添加原件','确认归档'], !target ? 0 : !files.length ? 1 : 2);
    if (kind === 'create_case') showSteps(['添加材料','确认并发送','选定委托人'], pickFiles ? 0 : 1);
    if (pickCase || pickFiles) {
      guide.classList.add('wb-guide-first');
      request.hidden = get('toolbar').hidden = get('after-compose').hidden = true;
      wb.workspace.closeSheet();
      const row = node('div','','wb-filing-actions');
      if (pickCase) {
        guideTitle(kind === 'archive' ? '把材料归到哪个案件？' : '要清点哪个案件的材料？',
          kind === 'archive' ? '请确认接收原件的案件已绑定文件夹。' : '选择案件，或添加要清点的本地文件夹。');
        relate.lastChild.textContent = '选择案件';
        guide.after(casePanel);
        row.append(relate,attach);
      } else {
        guideTitle(kind === 'archive' ? '添加要归档的原件' : '添加建案材料',
          kind === 'archive' ? '选择或拖入文件和文件夹，每份归档原件不超过 4 MiB。' : '选择或拖入起诉状、合同或整个文件夹，稍后再选委托人。');
        row.append(attach);
      }
      if (kind !== 'archive') row.append(button(pickCase ? '输入案件信息' : '直接粘贴案情',()=>{
        manualEntry = true;
        closeCases();
        compose();
        request.focus();
      }));
      guide.append(row);
    } else {
      guideTitle(...prompt);
      showExtras(open || (['brief','digest'].includes(kind) && !!request.value.trim()));
      if (kind === 'recent' && !recentArticles.length) {
        request.hidden = get('toolbar').hidden = get('after-compose').hidden = true;
        guide.append(attach);
      }
    }
    checkReady();
  }
  function showFiling() {
    if (folder?.pending) {
      options.append(node('p',folder.path?'正在读取文件清单…':'正在选择材料来源…','wb-filing-loading'));
      return;
    }
    relate.lastChild.textContent = target ? '更换案件' : '从案件选择';
    if (!folder) {
      const intro = get('filing-start').content.firstElementChild.cloneNode(true);
      intro.querySelector('p').textContent = filingType === 'auto'
        ? '请选择包含起诉状或执行申请书的文件夹。立案类型会自动识别，也可在下一步更改。'
        : '已选「'+filingTypes[filingType]+'」，可在下一步更改。';
      intro.querySelector('.wb-filing-actions').append(
        button('选择本地文件夹',()=>selectFolder(false),'btn-primary'),relate,attach);
      options.append(intro);
      return;
    }
    const paths = [button('更换文件夹', () => selectFolder(false)),relate];
    if (get('toolbar').hidden) paths.push(attach);
    if (folder.choices.length) paths.push(button(folder.browse ? '使用整个文件夹' : '选择子文件夹', () => {
      if (folder.browse) { folder.selected.clear(); listMaterials(); }
      else { folder.browse = true; folder.keys.clear(); compose(); }
    }));
    if (!folder.browse) paths.push(button('重新扫描',()=>listMaterials(null,true)));
    const origin = node('div','','wb-option-row wb-filing-origin');
    const scope = !folder.browse && folder.selected.size
      ? [...folder.selected].map(path => path.split(/[\\/]/).pop()).join('、') : folder.name;
    origin.append(icon('archive'),node('strong',scope),...paths);
    options.append(origin);
    if (folder.detached) options.append(node('small','当前目录与原案件绑定不一致，已取消案件关联，请核对材料。'));
    const browse = folder.browse, keys = browse ? folder.selected : folder.keys;
    if (!browse && folder.scanError) {
      options.append(node('small','扫描未完成，请检查目录后重新扫描。','wb-filing-scope'));
      return;
    }
    if (browse) options.append(node('small',folder.path+'　勾选子文件夹后，点「查看所选目录」。如需包含本层文件，请点「使用整个文件夹」。','wb-filing-scope'));
    else options.append(filingScope());
    const rows = browse ? folder.choices : folder.items;
    const box = node('div','','wb-choices wb-file-list'), count = node('strong');
    const apply = button('查看所选目录', () => listMaterials(),'btn-primary');
    const toggleAll = button('', () => {
      folder.keys = new Set(keys.size === rows.length ? [] : rows.map(m => m.key));
      compose();
    },'wb-link');
    function updateCount() {
      toggleAll.textContent = keys.size === rows.length ? '取消全选' : '全选';
      count.textContent = '已选 ' + keys.size + ' / ' + rows.length + (browse ? ' 个子文件夹' : ' 份材料');
      apply.disabled = !keys.size;
      if (!browse) send.disabled = get('copy-task').disabled = !keys.size;
    }
    const head = node('div','','wb-option-row');
    head.append(count);
    if (!browse && rows.length) head.append(toggleAll);
    if (rows.length) options.append(head,box);
    function paint(query='') {
      box.replaceChildren();
      const matches = rows.filter(row => (row.relative_path || row.name).toLowerCase().includes(query.toLowerCase()));
      let shown = 0;
      function more() {
        box.querySelector('button')?.remove();
        for (const row of matches.slice(shown,shown+50)) {
          const label = node('label'), check = node('input'), key = browse ? row.path : row.key;
          check.type = 'checkbox';
          check.checked = keys.has(key);
          check.onchange = () => {
            if (check.checked) keys.add(key); else keys.delete(key);
            updateCount();
          };
          label.append(check,node('span',row.relative_path || row.name));
          box.append(label);
          shown++;
        }
        if (shown < matches.length) box.append(button('显示更多（还有 '+(matches.length-shown)+' 项）',more));
      }
      more();
    }
    if (rows.length > 10) {
      const search = node('input');
      search.type = 'search';
      search.placeholder = browse ? '筛选子文件夹' : '筛选材料';
      search.setAttribute('aria-label',search.placeholder);
      search.oninput = () => paint(search.value.trim());
      options.insertBefore(search,box);
    }
    updateCount();
    paint();
    if (!browse && folder.omitted?.length) {
      const info = node('details');
      const omitted=folder.omitted.map(path=>path+' · '+(folder.omittedReasons?.[path] || '文件不可用'));
      info.append(node('summary','未纳入 ' + omitted.length + ' 份 · '+(omitted.length===1?omitted[0]:'查看文件及原因')));
      if (omitted.length>1) for (const line of omitted) info.append(node('div',line));
      options.append(info);
    }
    if (browse) {
      options.append(apply);
    } else if (rows.length) {
      optionRow('立案类型',Object.entries(filingTypes).map(([id,name]) =>
        toggle(name,filingType === id, () => { filingType = id; })),'single');
    }
  }
  function showOptions() {
    options.replaceChildren();
    settings.hidden = !study;
    options.classList.toggle('wb-study-options',!!study);
    options.hidden = kind !== 'filing';
    if (kind === 'filing') showFiling();
    else if (kind === 'archive' && target && files.some(f=>f.folder)) {
      const label=node('label','','wb-archive-folder');
      const box=node('input');
      box.type='checkbox';
      box.checked=includeFolderOriginals();
      box.onchange=()=>{
        archiveChoice=box.checked ? {case:target, files} : null;
        checkReady();
      };
      const count=files.reduce((n,f)=>n+(f.folder?.names.length || 0),0);
      label.append(box,'将文件夹清单中的 '+count+' 份原件一并归档（按文件名保存，不保留目录层级）。不勾选时文件夹仅供参考。');
      options.hidden=false;
      options.append(label);
    }
    else if (study) showStudy();
    else if (workflow) showCaseOptions();
  }
  function hasProgress(task) {
    return window.frameElement && typeof parent.StellaOpenTaskProgress === 'function' &&
      ['create_case','filing'].includes(task.kind) && (running(task.state) || task.state === 'review');
  }
  function openProgress(task) {
    return hasProgress(task) && parent.StellaOpenTaskProgress(window.frameElement, task);
  }
  function openFiling(id) {
    if (window.frameElement && window.parent.openAutomatedFilingTab) window.parent.openAutomatedFilingTab(0,id);
    else window.location.assign('/automation-filing?job_id=' + encodeURIComponent(id));
  }

  // Browsers without field-sizing still need to fit pasted and prefilled text.
  const autoSize = CSS.supports('field-sizing','content');
  function fitRequest() {
    if (autoSize) return;
    request.style.height = 'auto';
    request.style.height = request.scrollHeight + 'px';
  }
  if (!autoSize) {
    request.addEventListener('input', fitRequest);
    new ResizeObserver(fitRequest).observe(get('toolbar'));
  }
  modeButton.onclick = () => pick(modeButton, () => ({
    caption:agentName() + ' 执行模式',
    choices:Object.entries(modeNames).map(([key,name])=>[key,name,
      activeAgent==='harness' && key==='native' ? '可读取工作区外的文件。使用本机命令、联网需按授权范围执行。不加载个人插件。' : modeHints[key]]),
    selected:executionMode,
    onPick(value) {
      if (busy || !selectableMode() || value === executionMode) return;
      executionMode = value;
      closeLibrary();
      compose();
    }
  }),false);

  function agentHint(workbuddyText, directText) {
    // Reserve the taller hint to keep the card steady when switching agents.
    const cx = document.getElementById('cx-guidance'), wbHint = get('hint');
    cx.toggleAttribute('inert',!embedded());
    wbHint.toggleAttribute('inert',embedded());
    wbHint.textContent = workbuddyText;
    modeButton.querySelector('span').textContent = modeNames[executionMode];
    modeButton.setAttribute('aria-label',agentName() + ' 执行模式，当前为' + modeNames[executionMode]);
    modeButton.dataset.mode = executionMode;
    modeButton.parentElement.hidden = activeAgent === 'kimi';
    modeButton.disabled = !selectableMode() || busy;
    document.getElementById('cx-hint').textContent = (activeAgent === 'harness' ? wb.harness.authLabel() + ' · ' : '') + directText;
  }
  // Recommendations stay on-device. Only an explicit choice can change the task or recipient.
  const ideas = get('suggestions');
  function suggest() {
    ideas.replaceChildren();
    const text=request.value.trim();
    const names=files.map(f=>f.name).join(' ');
    const paths = target?.scope?.paths || [];
    const count = files.reduce((n,f)=>n+(f.folder?.names?.length || f.folder?.count || 1),paths.length);
    wb.harness.suggest(activeAgent==='harness' && active,text,count,shortcut(),names + ' ' + paths.join(' '));
    if (!active || workflow || !wb.workspace.read('suggest',true) || !text && !names && !study) {ideas.hidden=true;return;}
    const external = /类案|搜[索一]|联网|外部检索|裁判文书网|专业案例库|最新案例|搜集.*判决|检索.*(法院|案例|判例)|定时|每天早|每周[一二三四五六日]|手机分享|MCP/i.test(text)
      || ['publicweb','database'].some(k=>study?.sources.has(k));
    const long = /起草|修改|逐条|审查|分析|梳理|整理证据|追问/.test(text);
    const center = window.StellaTaskCenter;
    const agent = embedded() && /定时|每天早|每周[一二三四五六日]|手机分享/.test(text) ? 'workbuddy' :
      !embedded() && !external && long ? center.connected.find(wb.direct) : '';
    if (agent && center.display.visible.includes(agent)) {
      ideas.append(node('small',embedded() ? '定时和手机分享可用 WorkBuddy' : '需要在此连续追问？'),
        button('切换至 '+wb.agentName(agent)+' 并保留草稿',()=>wb.switchAgent(agent),'wb-link'));
    }
    const matter = text.match(/[（(]\d{4}[）)][\u4e00-\u9fa5\d]{1,24}号|《([^》]{2,60})》(?:一案|案件)|(?:归档到|保存到|放到|关联|总结一下)(.{2,40}?)(?:一案|案件)/);
    const add=(name,handler)=>ideas.append(button(name,handler));
    const chooseTask = id=>{
      if (wb.action(id)) add(wb.action(id).title,()=>{
        choose(id);
        if (kind===id && !target && ['archive','inventory'].includes(id)) matchCase();
      });
    };
    function matchCase() {
      if (casePanel.hidden) relate.click();
      if (matter) {
        find.value=matter[1]||matter[2]||matter[0];
        casePicker.open(true);
      }
    }
    if (kind==='custom') {
      const action = window.StellaPleadingGoals.recommend('','',[],text).some(r=>r.why==='本次要求') ? 'pleadings' :
        /不要|不必|禁止|暂不|先不|无需/.test(text) ? '' :
        /建[个新]?案|新建案件|收案/.test(text) ? 'create_case' :
        /(?:申请|强制)执行|立案/.test(text) ? 'filing' :
        /归档|放到.*案件|存到.*案件/.test(text) ? 'archive' :
        /提醒我|待办|记一下|到时提醒/.test(text) ? 'add_todo' :
        /收录|存入知识库|https?:\/\/mp\.weixin\.qq\.com/.test(text) ? 'save_article' :
        /今日安排|今天.*(日程|开庭|安排)/.test(text) ? 'today' :
        /最近收录|最新入库/.test(text) ? 'recent' :
        /清点材料|材料清单/.test(text) ? 'inventory' : '';
      if (action) {
        const time = action==='add_todo' && text.match(/(?:今天|明天|后天|下?周[一二三四五六日]|\d{1,2}月\d{1,2}日)?(?:早上|上午|下午|晚上)?(?:[\d一二三四五六七八九十两]+点(?:半|[一二三四五六七八九十\d]+分)?|\d{1,2}[:：]\d{2})/);
        ideas.append(node('small',time ? '识别到提醒时间 · '+time[0] : '建议操作'));
        if (['today','recent'].includes(action)) add('本机查看'+wb.action(action).title,()=>wb.workspace.preview(action));
        else if (action==='filing') add('准备立案材料',()=>{
          choose('filing');
          if(kind==='filing' && /执行/.test(text) && !/执行异议/.test(text) && !folder) {
            filingType='execution'; showOptions();
          }
        });
        else chooseTask(action);
      } else if (names) {
        ideas.append(node('small','根据文件名推荐'));
        const prompts = /判决|裁定/.test(names) ? ['提取裁判观点','分析上诉理由','整理案件时间线'] :
          /合同|协议/.test(names) ? ['审查合同风险','提取履行期限','列出修改建议'] :
          /证据|清单/.test(names) ? ['整理证据目录','核对证明目的','整理案件时间线'] :
          /申请书|起诉|答辩/.test(names) ? ['提取当事人和请求','梳理争议焦点'] : ['概括材料要点','提取关键日期'];
        if (/判决|起诉|裁定|申请书|答辩/.test(names) && !target) chooseTask('create_case');
        for (const line of prompts) add(line,()=>{
          const next=[text,line+'，标明依据和待核事项。'].filter(Boolean).join('\n');
          request.value=next; ideas.hidden=true; fitRequest(); request.focus();
        });
        chooseTask('archive');
      }
    }
    if (!target && matter && kind!=='create_case') add('匹配案件',matchCase);
    ideas.hidden=!ideas.childElementCount;
  }
  request.addEventListener('input',e=>{
    if(!e.isComposing && workflow?.id==='pleadings') drafts.changed();
    checkReady();
    if(!e.isComposing) suggest();
  });
  request.addEventListener('compositionend',()=>{if(workflow?.id==='pleadings') {drafts.changed();checkReady();}suggest();});
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape' && !openPicker && !e.isComposing && detail.classList.contains('wb-focus')) {
      detail.querySelector('.wb-fullscreen')?.click();
    }
  });
  const questionScope=window.StellaTaskCasePicker(get('scope'),{
    node,button,icon,api,localData,
    check:element=>wb.check({scopes:['case_materials']},element),
    commit(value) {
      target.defaultFolder=false;
      target.scopeError='';
      target.scope=value;
      study?.sources.delete('files');
      compose();
      request.focus({preventScroll:true});
    }
  });
  // Only a fresh case link gets the default. A redraw must never enlarge a manual selection.
  function selectCaseFolder(linked) {
    linked.defaultFolder=true;
    linked.scopeError='';
    study?.sources.delete('files');
    if (!materialAccess) {
      delete linked.scope;
      return;
    }
    const scope=linked.scope={paths:['__CASE_ROOT__']};
    const recipient=activeAgent;
    questionScope.bindingFor(linked.case_id).then(binding=>{
      if (linked.scope===scope && recipient===activeAgent && !scope.binding) Object.assign(scope,binding);
    },error=>{
      if (target!==linked || linked.scope!==scope || recipient!==activeAgent || scope.binding || questionScope.editing()) return;
      linked.scope=null;
      linked.scopeError=error.message;
      compose();
    });
  }
  const slots={context:chips.closest('.wb-context'),material:materials,scope:get('scope')};
  const draftActions=get('draft-actions'), requestLine=request.parentElement, toolbar=get('toolbar');
  const draftContext=node('div','','pl-context'), feedback=node('div','','pl-feedback');
  const draftRole=node('div','','pl-role');
  const dispatchNotes=[get('after-compose'),get('draft-panel'),status];
  // Keep the same textarea and toolbar through live recommendations and IME input.
  function draftingLayout(drafting) {
    if (drafting && toolbar.parentElement!==requestLine) {
      requestLine.prepend(draftContext);
      requestLine.append(toolbar,feedback);
      requestLine.after(...dispatchNotes,options);
    } else if (!drafting && toolbar.parentElement===requestLine) {
      draftRole.remove();
      draftRole.replaceChildren();
      draftContext.replaceChildren();
      feedback.replaceChildren();
      draftContext.remove();
      feedback.remove();
      requestLine.before(options);
      requestLine.after(toolbar);
      get('suggestions').after(...dispatchNotes);
    }
  }
  const draftHub=get('draft-hub');
  draftHub.prepend(icon('arrow'));
  draftHub.onclick=()=>parent.StellaOpenPleadingCase(target.case_id,target.title,workflow.hubTab);
  const drafts=window.StellaPleadings({node,button,icon,pick,slots,relate,draftContext,draftRole,feedback,api,apiBase,compose,checkReady,notice,prefill,isolated,
    onDraftStarted:task=>{if(activeAgent==='harness' && selected===task.id){renderDetail(task);void refresh(true);}},
    getCurrent:()=>({flow:workflow,target,files,notes:request.value,agent:agentName(),agentKey:activeAgent})});
  let layout='auto', recentArticles=[];
  function setLayout(value) {
    layout=value || 'auto';
    const selected=ASK_WORD_LAYOUT_OPTIONS.find(l=>l.id===layout)?.title || askWordCustomLayouts.find(l=>l.id===layout)?.name;
    const layoutButton = get('layout');
    layoutButton.querySelector('span').textContent = selected || '文书版式';
    layoutButton.title = selected ? '文书版式 · ' + selected : '选择版式或上传 Word 范本';
    layoutButton.classList.toggle('has-layout',!!selected);
  }
  get('layout').prepend(icon('notes'));
  get('layout').onclick=()=>openAskWordExportModal(null,get('layout'),{manage:true,layout,onExport:value=>{
    setLayout(value);
    get('draft-panel').updateLayouts?.(value);
  }});
  function compose() {
    // The drafting view groups the existing case controls with their summaries.
    // Return the same nodes before rebuilding options or switching workflows.
    const drafting=workflow?.id==='pleadings';
    draftingLayout(drafting);
    if(Object.values(slots).some(el=>el.parentElement!==composer)) options.before(slots.context,materials,slots.scope);
    drafts.sync();
    draftActions.hidden=!drafting;
    get('layout').hidden=drafting;
    get('keep').querySelector('span').textContent=drafting?'对话保存':'结果保存';
    composer.classList.toggle('wb-drafting',drafting);
    wb.updateWorkspaceNav?.();
    const action = wb.action(kind);
    const filing = kind === 'filing';
    chips.replaceChildren();
    materials.replaceChildren();
    const taskName = (study ? study.preset?.title || (study.sources.has('publicweb') ? '类案检索' : study.article ? '文章问答' : '法律研究') : action?.title);
    if (taskName && !workflow && !filing && !quickPrompts[kind]) chip('task',taskName, () => { resetOptions(); kind = 'custom'; });
    if (study?.article) chip('article', '《' + study.article.title + '》', removeArticle);
    if (kind==='recent') {
      for (const item of recentArticles) chip('article','正文 · '+item.title,()=>{
        recentArticles=recentArticles.filter(a=>item!==a);
      });
      if(!recentArticles.length) chips.append(button('重新选择文章',()=>wb.workspace.preview('recent'),'wb-link'));
    }
    const linkedCase = target && chip('case',target.title, () => {
      if (drafting) {
        if (drafts.hasEdits()) {
          clearChoice();
          const keep=button('保留当前草稿',()=>{clearChoice();focusComposer();});
          conflict.append(node('span','移除案件将清空本次的写作要求、选材和文书设置。'),keep,
            button('移除并清空',()=>{if(!busy) applyDraft({kind:'case_workflow',workflow:'pleadings',paths:[]});}));
          conflict.hidden=false;
          keep.focus();
          return false;
        }
        workflow.priority=[]; workflow.hubTab=null;
      }
      target = null;
      if (kind === 'filing') clearFolder();
      study?.sources.delete('files');
    });
    const caseMaterials = linkedCase && ['custom','study'].includes(kind) && !drafting;
    questionScope.render(['custom','study'].includes(kind) ? target : null,materialAccess);
    files.forEach(file => chip(file.folder?'folder':'file',file.name, () => { files = files.filter(item => item !== file); },file.folder));
    const reference = kind==='pdf_split' || filing;
    attach.title = reference ? '添加仅供参考的文件夹，操作对象仍需单独选择' : '选择文件或本地文件夹，也可直接拖入';
    attach.childNodes[1].textContent = reference ? '添加参考材料' : caseMaterials ? '添加本地材料' : '添加材料';
    picker.accept = '.pdf,.doc,.docx,.jpeg,.jpg,.png,.txt,.md,.csv' + (drafting && !isolated() ? ',.eml,.msg,.xlsx' : kind === 'archive' ? ',.xlsx' : '');
    request.placeholder = drafting ? drafts.placeholder() :
      kind === 'inventory' && !target ? '输入案号或当事人，说明要清点的材料…' : study?.article ? '针对这篇文章提问…' :
      (workflow?.prompt || examples[kind] || action?.subtitle || baseHint).replace('WorkBuddy',agentName());
    send.textContent = drafting ? (embedded()?'':'去 WorkBuddy ')+drafts.label() : '交给 ' + agentName();
    request.setAttribute('aria-label', workflow?.rewrite ? '文稿修改要求' : drafting ? '文书名称、案情和写作要求' : send.textContent + ' 的任务');
    get('copy-task').hidden = embedded();
    applyDefault();
    showWorkBuddyModel();
    attach.hidden = !!workflow?.rewrite;
    relate.hidden = kind === 'create_case' || !!workflow?.rewrite;
    relate.lastChild.textContent = target ? '更换案件' : '关联案件';
    presets.hidden = filing;
    get('public').hidden = isolated() || filing;
    get('public').setAttribute('aria-pressed', String(!!study?.sources.has('publicweb')));
    showGuide(action);
    // The first material-selection step has no send toolbar. Keep the same back control available.
    if (drafting) {
      draftHub.hidden=!target || !window.frameElement || !parent.StellaOpenPleadingCase;
      backToGrid.hidden=!draftHub.hidden;
      draftHub.lastChild.textContent=workflow.hubTab?'返回案件中台':'案件中台';
      draftActions.append(backToGrid);
    } else if (get('toolbar').hidden) {
      if (backToGrid.parentElement !== composer) composer.append(backToGrid);
    } else if (backToGrid.nextElementSibling !== send) send.before(backToGrid);
    showOptions();
    if (caseMaterials) {
      const remove = linkedCase.querySelector('.wb-remove');
      const paths = target.scope?.paths;
      let state='已关联案件 · 未选本案原件';
      if (target.scopeError) state=target.scopeError;
      else if (!materialAccess) state='未开启「材料与归档」权限';
      else if (paths?.[0]==='__CASE_ROOT__') state='授权后 '+agentName()+' 可按需调阅本案原件';
      else if (paths) state='已选材料 · '+paths.map(path=>path.replace(/\/$/,'').split('/').pop()).join('、');
      else if (study?.sources.has('files')) state='已启用本案索引 · 未选原件';
      linkedCase.classList.add('wb-linked-case');
      const description=node('small',state);
      description.title=state;
      linkedCase.querySelector('span').replaceChildren(node('b',target.title),description);
      remove.title = '解除关联'+(paths?'并移除所选本案材料':'');
      remove.setAttribute('aria-label',remove.title+' · '+target.title);
      remove.before(slots.scope,relate);
      linkedCase.after(casePanel);
    }
    fitRequest();
    const workbuddyHint = filing ? '仅将勾选且需要识别的材料以整份临时副本交给 WorkBuddy。核对后由你写入官网草稿。' :
      kind === 'archive' ? '每份原件最多 4 MiB。' :
      kind === 'create_case' ? '支持 PDF、DOC、DOCX、图片或文本，原件不会自动归档。' :
      '所选内容交给 WorkBuddy 处理。';
    suggest();
    const folderHint = files.some(f=>f.folder) ? '文件夹含子目录，发送后按需调阅。' : '';
    const attachmentHint = files.some(f=>!f.folder) ? (isolated()?'附件按图文提供。':'附件以整份副本提供。') : '';
    const deliveryHint = kind === 'archive' ? folderHint : folderHint + attachmentHint +
      (filing ? (isolated()?'附件图文批量提供。':'所选材料通过整份临时副本提供。') : '');
    const workflowHint = workflow ? (
      target ? '成果将在本案「'+workflow.title+'」和任务中心显示，不改写中台记录。' :
        '关联案件后，成果也会在案件中台显示。') : '';
    const permission = isolated() ? '仅限已授权工具' : executionMode === 'full' ?
      '可联网、读写任务目录外文件，发送前需确认' : '可读取任务目录外文件';
    if(drafting) {
      if(workflow.rewrite) {
        const scopeHint='本次只附上所选版本的正文和修改要求，内容可能发送至云端。';
        agentHint('请到 WorkBuddy 确认发送。'+scopeHint,permission+' · '+scopeHint);
        return;
      }
      const materialsHint = (target?.scope?'按需调阅所选范围内的案件原件。':'')+
        folderHint+attachmentHint+'文件名和内容可能发送至云端模型。';
      agentHint('请在 30 分钟内到 WorkBuddy 确认发送。'+materialsHint,
        permission+' · 材料调阅最长 2 小时。'+materialsHint);
      return;
    }
    const details = workflowHint + deliveryHint +
      (filing ? '回填后请在 Stella 核对，由你写入官网草稿。' : kind === 'archive' ? '每件最多 4 MiB。' : '');
    agentHint(workflowHint + (filing ? folderHint : deliveryHint) + workbuddyHint + '请在 30 分钟内到 WorkBuddy 核对模型、思考强度和上下文窗口并发送。',
      permission + ' · 内容可能发送至云端 · 材料调阅最长 2 小时' + (details ? '。' + details : ''));
  }
  // Opening a Stella page shortcut only populates the composer, including for one-click tasks.
  let untouchedEntry = false;
  const conflict = get('draft-choice');
  function clearChoice() {
    conflict.hidden = true;
    conflict.replaceChildren();
  }
  composer.addEventListener('input', () => { untouchedEntry = false; });
  composer.addEventListener('click', e => {
    if (e.target.closest('button')) untouchedEntry = false;
  }, true);
  function prefill(draft) {
    if (!active) return;
    if (busy) return notice('正在准备上一项任务，请稍后从原页面重新打开。');
    if (draft.kind === 'organize_folder') return select('organize_folder');
    if (draft.kind === 'case_workflow' && !wb.action(draft.workflow)?.workflow) return notice('未找到对应的案件操作，请刷新任务中心。');
    if (draft.workflow==='pleadings' && detail.classList.contains('wb-focus')) detail.querySelector('.wb-fullscreen')?.click();
    if (draft.rewrite && workflow?.rewrite?.base===draft.rewrite.base && workflow.rewrite.kind===draft.rewrite.kind &&
        workflow.rewrite.base_sha256===draft.rewrite.base_sha256) {
      focusComposer();
      get('ask').scrollIntoView({block:'nearest'});
      return;
    }
    if (draft.workflow==='pleadings' && !draft.resume && !draft.savedInstruction && !draft.rewrite) {
      if (workflow?.id==='pleadings' && (!draft.caseId || target?.case_id===draft.caseId)) {
        clearChoice();
        if(draft.hubTab) {
          workflow.hubTab=draft.hubTab;
          draftHub.lastChild.textContent='返回案件中台';
        }
        focusComposer();
        get('ask').scrollIntoView({block:'nearest'});
        return;
      }
      const paused=drafts.paused(draft.caseId);
      if (paused) draft={...paused,hubTab:draft.hubTab||paused.hubTab};
      else if (!draft.caseId && kind==='custom' && !workflow && !study) return choose('pleadings');
    }
    if (workflow?.id==='pleadings' && draft.workflow==='pleadings' && !draft.resume &&
        (drafts.empty() || (draft.rewrite && !drafts.hasEdits()))) {
      return applyDraft(draft);
    }
    clearChoice();
    closeLibrary();
    closeCases();
    const parked=draft.workflow==='pleadings' && drafts.paused();
    const replacesPaused=parked && parked.resume!==draft.resume;
    if (replacesPaused || request.value || files.length || (workflow?.id==='pleadings' && !draft.resume) || (!untouchedEntry && (target || kind !== 'custom'))) {
      const label = draft.rewrite ? '续改 '+draft.rewrite.name+' · 版本 '+draft.rewrite.version : draft.article ? '文章问答《' + draft.article.title + '》' :
        draft.kind === 'study' ? '法律研究' : wb.action(draft.workflow || draft.kind)?.title || '新任务';
      const next = draft.caseId ? label + ' · ' + (draft.caseTitle || '案件 #' + draft.caseId) : label;
      const keep = button('保留当前草稿', () => {
        clearChoice();
        if(replacesPaused && !busy && !target && !request.value && !files.length && !workflow && !study && kind==='custom')
          return applyDraft(parked);
        focusComposer();
      });
      const previous=replacesPaused?'有未发送的文书草稿'+(parked.caseTitle?'「'+parked.caseTitle+'」':''):'有未发送的草稿';
      conflict.append(node('span',previous+'。切换到「' + next + '」将替换当前内容和选材。'),
        keep, button('替换草稿', () => { if (!busy) applyDraft(draft); }));
      conflict.hidden = false;
      keep.focus();
      return;
    }
    applyDraft(draft);
  }
  function useWorkflow(action, text = '', draft = {}) {
    const {diagramTemplates = [], savedInstruction, choice} = draft;
    const config = caseGuides[action.id];
    const prefill = diagramTemplates === null || action.id==='pleadings' ? '' : action.prompt;
    workflow = {...action,prefill,choice:savedInstruction && config.choices?.[choice] ? choice : 0};
    if(action.id==='pleadings') {
      if(draft.rewrite) {
        workflow.title='续改文稿';
        workflow.rewrite=draft.rewrite;
      }
      workflow.priority=draft.paths||[];
      workflow.hubTab=draft.hubTab;
      workflow.resume=draft.resume;
      if(draft.resume && draft.files) files=draft.files;
      if(draft.resume && target && draft.scope!==undefined) target.scope=draft.scope;
    }
    if (action.id === 'case_visualization') {
      workflow.diagramTemplates = diagramTemplates;
      // The hub supplies its own template list. Do not carry it into another task.
      const title = text.split('\n',1)[0];
      if ((diagramTemplates === null && title.startsWith('本次先推荐')) || (diagramTemplates?.length && title.startsWith('已选模板：'))) {
        workflow.prefill = [prefill,title].filter(Boolean).join('\n');
      }
    }
    if (config.document && draft.caseId) {
      // The hub puts its selected draft first. Keep a single, editable designation.
      if (draft.paths.length && text === config.document+'：'+draft.paths[0]) {
        workflow.doc = draft.paths[0];
        text = '';
      } else if (draft.attachment?.name === config.document+'.txt') workflow.doc = files[files.length-1];
    }
    kind = 'custom';
    request.value = savedInstruction ? text : [prefill,text].filter(Boolean).join('\n');
  }
  function applyDraft(draft) {
    clearChoice();
    resetOptions();
    closeCases();
    notice();
    files = [];
    if (draft.answer) files=[new File([draft.answer],draft.conversation?'上次对话.md':'上一轮回答.md',{type:'text/markdown'})];
    kind = draft.kind;
    if (kind==='recent') recentArticles=draft.articles || [];
    setLayout(draft.layout);
    request.value = draft.text || '';
    target = draft.caseId ? {case_id:draft.caseId, title:draft.caseTitle || '案件 #' + draft.caseId} : null;
    if (kind === 'case_workflow') {
      if (draft.attachment) files.push(new File([draft.attachment.text], draft.attachment.name, {type:'text/plain'}));
      useWorkflow(wb.action(draft.workflow), draft.text, draft);
    }
    if (target && draft.paths?.length && ((draft.kind === 'case_workflow' && workflow.id !== 'pleadings') ||
        (draft.kind === 'custom' && draft.limited))) {
      const scope = target.scope = {paths:draft.paths};
      if (draft.kind === 'custom' && draft.limited) {
        target.onlySelected = true;
        if (selectableMode()) executionMode = 'isolated';
      }
      questionScope.bindingFor(target.case_id).then(binding => {
        if (!scope.binding) Object.assign(scope,binding);
      }, error => {
        if (target?.scope === scope && !scope.binding) notice(error.message);
      });
    }
    if (target && !draft.caseTitle) {
      const linked = target;
      localData('case-workflows/cases/' + linked.case_id).then(item => {
        if (target !== linked) return;
        linked.title = ApexCasePicker.caseName(item);
        compose();
      }, () => {
        if (target === linked) notice('未能读取案名，请核对关联案件。');
      });
    }
    if (draft.kind === 'study') {
      study = studyOptions(null, new Set(draft.sources), draft.article);
      study.limited = draft.limited;
      if (draft.settings) {
        study.format = draft.settings.format;
        study.filters = new Set(draft.settings.filters);
        study.side = draft.settings.side;
        study.open = true;
      }
      if (study.limited) study.open = true;
    }
    // Preserve restricted handoffs, explicit selections, conversation copies and saved drafts.
    if (target && !draft.limited && !draft.answer && !draft.resume && !draft.attachment &&
        ((draft.kind==='case_workflow' && !['pleadings','timeline'].includes(workflow.id) && !draft.paths.length) ||
         (draft.kind==='study' && study.sources.has('files')) || draft.kind==='custom')) {
      selectCaseFolder(target);
    }
    if (kind === 'filing' && draft.filingType) filingType = draft.filingType;
    untouchedEntry = true;
    applyDefault(draft.modelChoice);
    compose();
    focusComposer();
    get('ask').scrollIntoView({block:'nearest'});
    if (kind === 'filing' && (target || draft.path)) void selectFolder(!!target, draft);
  }
  function choose(id) {
    clearChoice();
    untouchedEntry = false;
    if (!wb.check(wb.action(id), send)) return;
    if (id==='pleadings') {
      const paused=drafts.paused();
      if (paused) return prefill(paused);
    }
    if (id === 'pdf_split' && (files.some(f=>!f.folder) || target)) return prefill({kind:id});
    if (id === 'filing' && files.some(f=>!f.folder)) return notice('立案使用文件夹原件，请先移除已添加的单份附件。');
    if (id === 'create_case' && target) {
      notice('请先移除关联的已有案件，再从材料新建案件。');
    } else {
      const action = wb.action(id);
      resetOptions();
      if (action?.workflow) useWorkflow(action,request.value);
      else kind = id;
      if (target && !['custom','study'].includes(kind)) {
        delete target.scope;
        target.defaultFolder=false;
      }
      closeCases();
      notice();
      compose();
      if (kind === 'filing' && target) useCaseFolder();
    }
    focusComposer();
    (backToGrid.hidden ? composer : get('ask')).scrollIntoView({block:'nearest'});
  }
  function select(id,fromWorkspace=false) {
    if (!active || busy) return;
    if (id === 'organize_folder') {
      if (wb.check(wb.action(id),send)) window.StellaFolderTasks.pickCase(activeAgent);
      return;
    }
    if (fromWorkspace) {
      if (id===shortcut()) {
        clearChoice();
        focusComposer();
        return;
      }
      if (workflow?.id==='pleadings') backToGrid.click();
      if (!localLists.includes(id) && (workflow || kind!=='custom' || study) &&
          ((workflow ? workflowNotes() : request.value).trim() || target || files.length || folder || splitPDF || study || workflow?.doc)) {
        untouchedEntry=false;
        return prefill(wb.action(id)?.workflow ? {kind:'case_workflow',workflow:id,paths:[]} : {kind:id});
      }
      if (id==='pleadings') {
        // Leave an empty guided form without asking the user to discard its built-in prompt.
        if (workflow || kind!=='custom') backToGrid.click();
        return prefill({kind:'case_workflow',workflow:id,paths:[]});
      }
    }
    if (localLists.includes(id)) return wb.workspace.preview(id,0,{focused:true});
    choose(id);
  }
  // Keep a folder as a single draft item. Only ordinary files count against
  // the attachment budget or receive attachment IDs.
  const dropLimit = '拖入文件夹最多 1000 份、合计 512 MiB。大目录请用「选择文件夹」按需调阅。';
  let readingMaterials = false, materialDraft = 0;
  function addFiles(items) {
    if (busy) return;
    if (workflow?.rewrite) return notice('续改只使用所选文稿和修改要求，未添加其他材料。');
    const next = [...files, ...items];
    const regular = next.filter(f=>!f.folder), folders=next.filter(f=>f.folder);
    if (regular.length && kind === 'pdf_split') return notice('请点「选择 PDF」或「更换 PDF」，以便在原件旁保存拆分结果。可另拖入文件夹供参考。');
    if (regular.length && kind === 'filing') return notice('立案需要保留原件位置，请选择文件夹或关联案件。可另拖入文件夹供参考。');
    if (regular.length > 1000 || regular.reduce((sum,f) => sum + f.size, 0) > 64 * 1024 ** 2) return notice('最多添加 1000 份材料，合计不超过 64 MiB。');
    if (folders.length>12) return notice('每次最多添加 12 个本地文件夹。');
    const dropped = folders.flatMap(f=>f.folder.members || []);
    if (dropped.length+regular.length>1000 || dropped.reduce((sum,f)=>sum+f.size,0)>512*1024**2) return notice(dropLimit);
    // Distinct dropped directories can have identical names, sizes and timestamps.
    const keys = next.map(f=>f.folder ? f.folder.selection || f.folder : [f.name,f.size,f.lastModified].join('/'));
    if (new Set(keys).size !== next.length) return notice('包含已添加的材料，请检查后再添加。');
    files = next;
    untouchedEntry = false;
    compose();
    notice();
    focusComposer();
  }
  async function readMaterials(load, message) {
    if (busy || readingMaterials) return;
    // Merge into the latest attachment list, but never into another draft.
    const draft=materialDraft, flow=workflow, recipient=activeAgent, taskKind=kind, linked=target;
    const current=()=>active && draft===materialDraft && flow===workflow && recipient===activeAgent && taskKind===kind && linked===target;
    readingMaterials = attach.disabled = true;
    notice(message);
    try {
      const items=await load();
      if (!current()) return;
      if (items.length) addFiles(items);
      else notice();
    } catch(error) {
      if (current()) notice(error instanceof DOMException ? '无法读取拖入的目录，请改用「选择文件夹」。' : error.message);
    } finally {
      if (!current() && status.textContent===message) notice('任务或案件已切换，本次文件夹未添加，请重新选择。');
      readingMaterials = attach.disabled = false;
    }
  }
  function chooseFolder() {
    return readMaterials(async()=>{
      const folder=await api('folder-select',{});
      if (folder.cancelled) return [];
      folder.recipient=activeAgent;
      return [{folder,name:folder.name,size:0}];
    },'正在选择本地文件夹…');
  }
  async function readDrop(entries) {
    const result=[];
    let count=0, bytes=0;
    for (const root of entries) {
      if (!root.isDirectory) { result.push(root); continue; }
      const folder={name:root.name,names:[],members:[],unsupported:0,unreadable:0};
      const queue=[[root,'']];
      while (queue.length) {
        const [directory,prefix]=queue.pop();
        const reader=directory.createReader();
        for (;;) {
          // Chromium can return only the first 100 children in a single call.
          const batch=await new Promise((resolve,reject)=>reader.readEntries(resolve,reject));
          if (!batch.length) break;
          for (const entry of batch) {
            const name=entry.name;
            if (name.startsWith('.') || name.startsWith('~$')) continue;
            if (entry.isDirectory) { queue.push([entry,prefix+name+'/']); continue; }
            if (!entry.isFile || (name.includes('.') && !/\.(pdf|docx?|xlsx?|png|jpe?g|txt|md|csv|msg|eml)$/i.test(name))) {
              folder.unsupported++;
              continue;
            }
            const file=await new Promise((resolve,reject)=>entry.file(resolve,reject));
            if (!file.size) { folder.unreadable++; continue; }
            bytes+=file.size;
            if (++count>1000 || bytes>512*1024**2) throw new Error(dropLimit);
            folder.names.push(prefix+name);
            folder.members.push(file);
          }
        }
      }
      if (!folder.names.length) throw new Error('「'+root.name+'」中没有可用材料，请检查文件格式或改用「选择文件夹」。');
      result.push({folder,name:root.name,size:0});
    }
    return result;
  }
  attach.prepend(icon('add'));
  attach.append(node('i','','wb-chevron'));
  relate.prepend(icon('link'));
  attach.onclick = () => {
    closeCases();
    closeLibrary();
    const reference=kind==='pdf_split' || kind==='filing';
    const choices=reference ? [['folder','选择文件夹']] : [['file','选择文件'],['folder','选择文件夹']];
    pick(attach,()=>({caption:reference?'仅供本次参考':'从本机添加',choices,
      onPick:value=>value==='file' ? picker.click() : chooseFolder()}),false);
  };
  picker.onchange = () => { addFiles(picker.files); picker.value = ''; };
  composer.ondragover = e => {
    if (!Array.from(e.dataTransfer.types).includes('Files')) return;
    e.preventDefault();
    composer.classList.add('wb-dropping');
  };
  composer.ondragleave = e => { if (!composer.contains(e.relatedTarget)) composer.classList.remove('wb-dropping'); };
  composer.ondrop = e => {
    composer.classList.remove('wb-dropping');
    const transfer=e.dataTransfer;
    const items=Array.from(transfer.items || []).filter(i=>i.kind==='file');
    if (!items.length && !transfer.files.length) return;
    e.preventDefault();
    if (busy || readingMaterials) return;
    // Capture every item before leaving the protected drop event.
    const entries=items.map(item=>{
      const entry=item.webkitGetAsEntry?.();
      return entry?.isDirectory ? entry : item.getAsFile();
    });
    if (entries.some(item=>!item)) return notice('无法读取部分材料，请通过「'+attach.textContent+'」重新选择。');
    if (entries.some(item=>item.isDirectory)) return readMaterials(()=>readDrop(entries),'正在读取文件夹清单…');
    addFiles(transfer.files);
  };
  const casePicker = ApexCasePicker.attach({
    input:find, menu:get('case-options'), inline:true, detailed:true, layout:'association',
    onSelect(item) {
      if (target?.case_id===Number(item.id) && ['custom','study'].includes(kind)) {
        closeCases();
        return focusComposer();
      }
      if(workflow?.id==='pleadings' && target) {
        closeCases();
        const next={kind:'case_workflow',workflow:'pleadings',caseId:Number(item.id),caseTitle:item.title,paths:[]};
        return drafts.hasEdits()?prefill(next):applyDraft(next);
      }
      target = {case_id:Number(item.id), title:ApexCasePicker.caseName(item)};
      if (['custom','study'].includes(kind) && workflow?.id!=='pleadings') {
        if (item.folder_bound===false) {
          study?.sources.delete('files');
          target.scopeError='尚未绑定案件文件夹，可添加本地材料';
        } else selectCaseFolder(target);
      }
      closeCases();
      compose();
      notice();
      if (kind === 'filing') useCaseFolder();
      else focusComposer();
    }
  });
  function closeCases() {
    casePicker.close();
    find.value = '';
    casePanel.hidden = true;
    relate.setAttribute('aria-expanded','false');
  }
  function positionCases() {
    if (!casePanel.offsetParent || getComputedStyle(casePanel).position==='static') return;
    const anchor=relate.getBoundingClientRect();
    casePanel.style.setProperty('--wb-case-anchor',(anchor.left-casePanel.offsetParent.getBoundingClientRect().left)+'px');
    const available=innerHeight-casePanel.getBoundingClientRect().top-12;
    casePanel.style.setProperty('--wb-case-height',Math.max(440,available)+'px');
  }
  relate.onclick = () => {
    if (!casePanel.hidden) return closeCases();
    closeLibrary();
    casePanel.hidden = false;
    relate.setAttribute('aria-expanded','true');
    positionCases();
    casePicker.setValue(target?.case_id || 0);
    find.focus({preventScroll:true});
    casePicker.open(true);
    casePanel.scrollIntoView({block:'nearest'});
  };
  window.addEventListener('resize',positionCases);
  find.addEventListener('apex:case-open', () => casePanel.scrollIntoView({block:'nearest'}));
  casePanel.onkeydown = e => {
    if (e.key === 'Escape' && !e.isComposing) { e.stopPropagation(); closeCases(); relate.focus(); }
  };
  function dismissFlyouts(e) {
    if (openPicker && !openPicker.trigger.contains(e.target) && !openPicker.menu.contains(e.target)) closePicker();
    if (!library.hidden && !presets.contains(e.target) && !library.contains(e.target)) closeLibrary();
    if (!casePanel.hidden && !relate.contains(e.target) && !casePanel.contains(e.target)) closeCases();
  }
  document.addEventListener('pointerdown', dismissFlyouts);
  document.addEventListener('focusin', dismissFlyouts);
  function selectPrompt(el) {
    const range = document.createRange();
    range.selectNodeContents(el);
    window.getSelection().removeAllRanges();
    window.getSelection().addRange(range);
  }
  function pasteHint(task) {
    return task.requested_model ? '粘贴指令不会切换模型，请在 WorkBuddy 选择「' + task.requested_model + '」后发送。' :
      '请在 WorkBuddy 粘贴并发送，无需再传材料。';
  }
  function retryActions(task, out) {
    const bar = node('div','','wb-compose-tools'), msg = node('p');
    msg.setAttribute('role','status');
    const text = node('p',task.prompt,'wb-prompt');
    text.hidden = true;
    bar.append(button('重新打开 WorkBuddy ↗', async e => {
      const b = e.currentTarget;
      b.disabled = true;
      try {
        await api('open',{id:task.id});
        msg.textContent = '请在 WorkBuddy 里核对并发送。';
        openProgress(task);
      } catch (error) { msg.textContent = error.message; }
      finally { b.disabled = false; }
    }), button('复制本次任务指令',async () => {
      try {
        await navigator.clipboard.writeText(task.prompt);
        msg.textContent = '已复制。' + pasteHint(task);
      } catch {
        text.hidden = false;
        selectPrompt(text);
        msg.textContent = '请按复制快捷键。' + pasteHint(task);
      }
    }));
    bar.append(button('检查连接',()=>wb.showPage('wb-connect-title')));
    out.append(bar,msg,text);
  }
  async function prepare(open, keepOnce) {
    if (!active || busy) return;
    if (readingMaterials) return notice('正在读取材料清单，请稍后发送。');
    const folders = files.filter(f=>f.folder).map(f=>f.folder);
    if (folders.some(f=>f.selection && f.recipient!==activeAgent)) return notice('所选本地文件夹仅对原智能体有效。请切回原智能体，或移除后重新选择。');
    clearChoice();
    const requested = !embedded() && wbSelection();
    if (requested && !wbCatalog.some(item => item.model === requested)) {
      if (!moreTools.hidden) showExtras(true);
      return notice('上次预选的模型已不在 WorkBuddy 目录中，请重新选择或改为「跟随 WorkBuddy」。');
    }
    if (embedded() && pendingChoice.model && !catalog.some(item=>item.model === pendingChoice.model)) {
      if (!moreTools.hidden) showExtras(true);
      return notice('未找到上次选择的 ' + agentName() + ' 模型，请重新获取或选择其他模型。');
    }
    if (embedded() && ['brief','digest'].includes(kind)) return notice('定时任务请切换到 WorkBuddy。');
    if (!wb.check(wb.action(kind),send)) return;
    if (kind === 'pdf_split' && !splitPDF) return notice('请先选择一份 PDF 合集。');
    if (kind === 'archive' && !target) {
      notice('请选择原件要归档到的案件。');
      if (casePanel.hidden) relate.click();
      return;
    }
    if (kind === 'archive' && !files.some(f=>!f.folder) && !includeFolderOriginals()) return notice('请添加需要归档的原件，或勾选将文件夹内的原件归档。');
    if (kind === 'filing' && (!folder?.keys.size || folder.pending || folder.browse)) return notice('请选择立案材料文件夹，核对并勾选要处理的文件。');
    if (questionScope.editing()) {
      if(workflow?.id==='pleadings') {
        const panel=slots.scope.closest('details');
        if(panel) panel.open=true;
        return notice('请先确认用于起草的材料范围，或取消选材。');
      }
      return notice('请先确认提问范围或取消选材。');
    }
    const scope=['custom','study'].includes(kind) && target?.scope;
    if (workflow && !wb.check(workflow,send)) return;
    if (workflow && !workflowReady()) return notice(workflow.id==='pleadings'?drafts.pending():'请先提供材料，或补充具体案情和问题。');
    if (scope && !wb.check({scopes:['case_materials']},send)) return;
    if (study && !checkStudy()) return;
    if (!workflow && kind !== 'filing' && !request.value.trim() && !files.length && !optionalText.includes(kind) && !(target && ['inventory','find_case'].includes(kind))) {
      notice('请写下任务要求，或添加需要处理的材料。');
      request.focus();
      return;
    }
    const drafting=workflow?.id==='pleadings';
    const retentionNote = workflow && !drafting && target && keepOnce === undefined && !wb.workspace.hasPreference()
      ? '成果会在案件中台显示。'+(embedded()?'临时成果在会话到期或服务重启后清除。':'临时成果从创建任务起保留 30 分钟。')+
        '保存内容包括要求、回答、材料名称和对话，不含原件。' : '';
    if (retentionNote && !scope) {
      const action = workflow, linked = target, recipient = activeAgent;
      const proceed = value => {
        if (workflow !== action || target !== linked || recipient !== activeAgent || busy || !visible)
          return notice('案件或任务已变更，请重新提交。');
        void prepare(open,value);
      };
      notice(retentionNote);
      const save = button('长期保留并继续',()=>proceed('always'));
      const back = button('返回调整',()=>{notice();focusComposer();},'wb-link');
      status.append(save,button('本次保存 7 天并继续',()=>proceed('7')),button('仅临时使用',()=>proceed('')),back);
      back.focus();
      return;
    }
    const data = new FormData();
    data.append('kind', kind);
    data.append('text', drafting ? request.value.trim()||'按本次选择起草文书和整理证据。' : workflow ? workflowRequest() : request.value);
    if (drafting) {
      data.append('options',JSON.stringify(drafts.payload(data)));
    } else if (workflow) {
      const options = {workflow:workflow.id};
      if (workflow.diagramTemplates === null) options.recommend_templates = true;
      else if (workflow.diagramTemplates) options.diagram_templates = workflow.choice
        ? [caseGuides[workflow.id].templates[workflow.choice]] : workflow.diagramTemplates;
      data.append('options',JSON.stringify(options));
    }
    if (kind === 'recent') {
      if (!recentArticles.length) return notice('请从「最近收录」选择需要分析的文章。');
      data.append('options',JSON.stringify({article_ids:recentArticles.map(a=>a.article_id)}));
    }
    if (kind === 'pdf_split') data.append('options', JSON.stringify({selection:splitPDF.selection}));
    if (kind === 'filing') data.append('options', JSON.stringify({...folderSource(),keys:[...folder.keys]}));
    if (study) data.append('options', JSON.stringify({sources:[...study.sources], article_id:study.article?.id,
      filters:[...study.filters], side:study.side, format:study.format}));
    if (target) data.append('case_id', String(target.case_id));
    for (const file of files) if (!file.folder) data.append('file', file, file.name);
    if (folders.length) {
      const config=JSON.parse(data.get('options') || '{}');
      if (includeFolderOriginals()) config.archive_folders=true;
      config.local_folders=folders.map(f=>{
        if (f.selection) return {selection:f.selection};
        for (const file of f.members) data.append('folder_file',file,file.name);
        return {name:f.name,paths:f.names};
      });
      if (data.getAll('folder_file').length+data.getAll('file').length+data.getAll('sample').length>1000)
        return notice('拖入材料和范本合计超过 1000 份。请改用「选择文件夹」。');
      data.set('options',JSON.stringify(config));
    }
    closeCases();
    const recipientKey = activeAgent, sentMode = taskMode();
    let submitMode=sentMode;
    busy = composer.inert = get('grid').inert = get('pinned').inert = true;
    modeButton.disabled = true;
    document.getElementById('harness-goal').inert = true;
    notice(scope && !drafting ? '请确认这次允许谁读取哪些原件。' : '正在准备本次任务…');
    try {
      if (scope) {
        const recipient=agentName();
        const access={fullAccess:sentMode==='full',mode:sentMode,caseOption:kind==='custom'&&workflow?.id!=='knowledge_match'};
        const review=drafting?{scope:await drafts.approve(target,recipient,async draftScope=>
          (await questionScope.approve(target,recipient,open,{...access,draftScope,caseOption:isolated()||!embedded()}))?.scope)}:
          await questionScope.approve(target,recipient,open,{retentionNote,...access});
        if (!review?.scope || !active || !visible || target?.scope!==scope || recipient!==agentName()) {
          notice('任务未发送。已保留输入内容和选材。');
          return;
        }
        if (review.scope.case_only && embedded()) submitMode='isolated';
        if (retentionNote) keepOnce=review.keepOnce;
        notice('正在准备本次任务…');
        data.append('case_scope',JSON.stringify(review.scope));
      }
      let confirmation = '';
      const unchanged = () => active && visible && recipientKey === activeAgent && sentMode === taskMode();
      if (sentMode === 'full') {
        if (!unchanged() || !await confirmFullAccess() || !unchanged()) return notice('未确认完全访问，任务未发送。可调整执行模式后再发送。');
        const grant = await api('full-access', {confirmed:true,kind:data.get('kind'),text:data.get('text'),
          case_id:data.get('case_id') || '',options:data.get('options') || '',case_scope:data.get('case_scope') || '',
          names:[...data.getAll('file'),...data.getAll('sample')].map(f=>f.name)});
        confirmation = grant.confirmation;
      }
      if (!unchanged()) return notice('接收方或执行模式已改变，任务未发送。');
      const submitting = api('', data, submitMode, confirmation, requested, keepOnce);
      const early = open && kind === 'filing' && window.frameElement &&
        parent.StellaBeginFiling?.(window.frameElement, recipientKey, filingType,
          folder.items.filter(item => folder.keys.has(item.key)).map(item => item.name), submitting);
      const task = await submitting;
      wb.ima?.sent(recipientKey, task.id);
      wb.workspace.sent(recipientKey);
      if(drafting) drafts.remember(task);
      if (task.workflow && task.case_id && window.BroadcastChannel) {
        const channel = new BroadcastChannel('apex:case-task-refresh');
        channel.postMessage('refresh');
        channel.close();
      }
      if (sentMode === 'full' || wb.workspace.read('mode',null)) executionMode = defaultMode();
      if (recipientKey === 'harness') wb.harness.resetGoal();
      if (recipientKey !== activeAgent) return;
      if (!active) return;
      // A successful handoff replaces the open detail, including while
      // WorkBuddy still waits for confirmation in its own client.
      if (selected && selected !== task.id && !pendingJump) closeDetail();
      const filingNotice = task.filing_type ? '已按「' + task.filing_type + '」准备材料。' : '';
      request.value = '';
      files = [];
      target = null;
      resetOptions();
      kind = 'custom';
      setLayout('auto');
      wb.workspace.closeSheet();
      compose();
      preparedId = task.id;
      prepared.replaceChildren();
      prepared.hidden = true;
      tracking()?.(task);
      if (embedded()) {
        preparedId = '';
        notice(filingNotice + '已交给 ' + agentName() + '，可在「任务与历史」查看进度。');
        if (early || openProgress(task)) { void refresh(); return; }
        await refresh();
        await openDetail(task.id);
        return;
      }
      void refresh();
      if (open) {
        try {
          await api('open',{id:task.id});
          notice(filingNotice + (task.requested_model ? '请在 WorkBuddy 核对预选模型「' + task.requested_model + '」并发送。' :
            '请在 WorkBuddy 点击发送。') + '领取后将自动返回 Stella 查看进度。' +
            (task.recovery_error ? '本机未能暂存任务，服务重启可能中断，请保持 Stella 运行。' : ''));
          if (!early) openProgress(task);
        } catch (error) {
          if (early) early.launchError = error.message;
          notice(error.message);
          prepared.hidden = false;
          retryActions(task,prepared);
        }
      } else {
        try {
          await navigator.clipboard.writeText(task.prompt);
          notice(filingNotice + '任务短句已复制。' + pasteHint(task));
        } catch {
          prepared.textContent = task.prompt;
          prepared.hidden = false;
          selectPrompt(prepared);
          notice('请按复制快捷键。' + pasteHint(task));
        }
      }
    } catch (error) { notice(error.message); }
    finally {
      busy = composer.inert = get('grid').inert = get('pinned').inert = false;
      modeButton.disabled = !selectableMode();
      document.getElementById('harness-goal').inert = false;
    }
  }
  send.onclick = () => prepare(true);
  get('copy-task').onclick = () => prepare(false);
  request.onkeydown = e => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !e.isComposing) { e.preventDefault(); void prepare(true); }
  };

  // Render only text from WorkBuddy. Navigation comes exclusively from verified Stella receipts.
  async function change(task, op, fields, message) {
    detail.inert = true;
    message.textContent = op === 'confirm' ? '正在建案…' : '正在取消…';
    try {
      const updated = await api(op,{id:task.id,...fields});
      if (selected === task.id) renderDetail(updated);
      void refresh();
    } catch (error) { message.textContent = error.message; }
    finally { detail.inert = false; }
  }
  // Restore only a row returned for the current grant. Never store live task IDs or content.
  const detailKey = () => 'stella.tasks.'+activeAgent+'.detail';
  let restoreDetail = true;
  function rememberDetail(record) {
    try {
      if (/^[0-9a-f]{32}$/.test(record)) sessionStorage.setItem(detailKey(),record);
      else sessionStorage.removeItem(detailKey());
    } catch {}
  }
  // Keep unsent replies only in this tab, and only for the current agent's live tasks.
  const replyDrafts = new Map();
  function rememberReply(task,input,files) {
    if (task.past) return;
    if (input.value || files?.length) replyDrafts.set(task.id,{text:input.value,files,quote:input.closest('.cx-reply').quoteDraft});
    else replyDrafts.delete(task.id);
  }
  function closeDetail() {
    pendingJump = null;
    if (selected) rememberDetail();
    if (openPicker && detail.contains(openPicker.trigger)) closePicker();
    ++detailSeq;
    detail.classList.remove('wb-focus','cx-detail','wb-conversation');
    selected = mode = '';
    detailRevision = -1;
    detail.hidden = true;
    detail.replaceChildren();
    markCurrent();
  }
  function stateLabel(task) {
    if (task.interrupted) return '已中断';
    if (task.draft_status && !task.running) return task.draft_status;
    if (!embedded()) return labels[task.state];
    if (task.state === 'review') return labels.review;
    return task.running || running(task.state) ? task.phase : labels[task.state];
  }
  function chatLines(task) {
    const chat = task.chat || [];
    const rows = [];
    // A failed Kimi or Harness checkpoint stores the failure reason in result. Partial replies stay in chat.
    const failure = ['kimi','harness'].includes(activeAgent) && task.interrupted && task.result;
    const result = !failure && (task.state === 'done' || task.interrupted) && !task.draft_result &&
      !task.draft_version && !task.draft_temporary && task.result;
    // Keep the original chat index for revision-checked exports, even after grouping tools.
    const marker = result ? chat.findIndex(line=>line.result_ready) : -1;
    const anchor = marker >= 0 ? marker + 1 : task.result_position;
    // A later turn may deliberately repeat the submitted answer.
    const followup = anchor == null ? -1 : chat.findIndex((line,i)=>i >= anchor && line.who === 'user');
    const match = result ? chat.findIndex((line,i)=>(followup < 0 || i < followup) &&
      line.who === activeAgent && line.text === result) : -1;
    const resultAt = anchor ?? (match !== -1 ? match : chat.length);
    // Archived operations use message positions, never indices in the exportable chat.
    const process = task.process || [];
    let cursor = 0;
    function addTool(line,index) {
      const prior = rows.at(-1);
      if (prior?.tools) prior.tools.push(line);
      else rows.push({who:'status',tools:[line],index});
    }
    for (let index=0; index<=chat.length; index++) {
      while (process[cursor]?.position === index && !process[cursor].after_result) addTool(process[cursor++],index);
      if (result && index === resultAt) rows.push({who:activeAgent,text:result,index:null});
      while (process[cursor]?.position === index) addTool(process[cursor++],index);
      if (index === chat.length) break;
      const line = chat[index];
      const {who,text} = line;
      const prior = rows.at(-1);
      if (who === 'status' && line.kind) addTool(line,index);
      else if (who === 'status' && prior?.who === who && prior.text === text) prior.count++;
      else if (index !== match) rows.push({...line,count:1,index});
    }
    if (failure) {
      // Older versions mapped every ACP authorization denial to this one string.
      const text = failure === 'Kimi 尚未登录或登录已失效，请在连接管理中重新登录。'
        ? '旧版未能区分登录和订阅问题。请在连接管理中测试默认模型，核对当前使用权限。' : failure;
      rows.push({who:'status',phase:'failure',text});
    }
    return rows;
  }
  const outcomes = {completed:'已完成', failed:'失败', declined:'已拒绝', interrupted:'已中断', running:'执行中'};
  const toolIcon = line => ({read:'notes',listFiles:'folder',search:'research'})[line.action] ||
    ({commandExecution:'terminal',fileChange:'notes',webSearch:'research',mcpToolCall:'link'})[line.kind]
    || (/检索|查询/.test(line.text) ? 'research' : 'notes');
  let disclosureId = 0;
  function disclosure(content,cls,open=false) {
    const toggle = button('',()=>{
      content.hidden = !content.hidden;
      toggle.setAttribute('aria-expanded',String(!content.hidden));
      toggle.dataset.chosen = String(!content.hidden);
      toggle.closest('.cx-lines')?.onscroll?.();
    },cls);
    content.hidden = !open;
    content.id = 'wb-process-'+(++disclosureId);
    toggle.setAttribute('aria-expanded',String(open));
    toggle.setAttribute('aria-controls',content.id);
    return toggle;
  }
  function toolTime(ms) {
    return ms < 1000 ? ms + ' 毫秒' : (ms / 1000).toFixed(1) + ' 秒';
  }
  function toolSteps(row, tools, approval) {
    const active = tools.findLast(line=>line.outcome === 'running');
    const failed = tools.filter(t=>['failed','declined','interrupted'].includes(t.outcome));
    const current = active || tools.at(-1);
    const counts = new Map();
    for (const line of tools) counts.set(line.text,(counts.get(line.text) || 0) + 1);
    const labels = [...counts.keys()];
    const shown = active ? [active.text,...labels.filter(t=>t !== active.text)] : labels;
    const summary = shown.slice(0,2).map(text=>text + (counts.get(text) > 1 ? ' ' + counts.get(text) + ' 次' : '')).join('、')
      + (shown.length > 2 ? '等 ' + shown.length + ' 项操作' : '');
    const issue = failed.length ? (tools.length === 1 ? outcomes[failed[0].outcome] :
      failed.length + ' 次' + (failed.every(t=>t.outcome === failed[0].outcome) ? outcomes[failed[0].outcome] : '未完成')) : '';
    const steps = row.querySelector(':scope > ol') || node('ol');
    const toggle = row.querySelector('.cx-tool-summary') || disclosure(steps,'cx-tool-summary');
    if (!toggle.parentNode) row.replaceChildren(toggle,steps);
    const running = active && !approval;
    toggle.classList.toggle('cx-running',!!running);
    const prefix = running ? '正在' : active ? '等待确认 · ' : '';
    const outcome = active || issue ? '' : tools.every(t=>t.outcome==='completed') ? '已完成' : '结果未知';
    const info = tools.length === 1 && current.duration_ms != null ? toolTime(current.duration_ms) : '';
    toggle.replaceChildren(icon(toolIcon(current)),node('span',prefix+summary),
      node('small',[outcome,info].filter(Boolean).join(' · ')),node('span',issue,'cx-issue'),node('i','','wb-row-chevron'));
    steps.replaceChildren(...tools.map(line=>{
      const step = node('li');
      step.dataset.status = line.outcome || 'unknown';
      const time = line.duration_ms == null ? '' : toolTime(line.duration_ms);
      const status = approval && line.outcome === 'running' ? '等待确认' : outcomes[line.outcome] || '结果未知';
      step.append(icon(toolIcon(line)),node('span',line.text),node('small',[status,time].filter(Boolean).join(' · ')));
      return step;
    }));
  }
  function openingMessage(task) {
    const text = task.opening_request ?? task.request;
    const opening = node('div',text,'cx-user');
    if (!text && !task.case?.title && !task.case_scope) opening.classList.add('cx-file-only');
    opening.setAttribute('aria-label','我的要求');
    if (task.case?.title) opening.append(node('small',task.case.title));
    if (task.names?.length) {
      const files = node('div','','cx-materials');
      files.setAttribute('aria-label','材料清单');
      for (const name of task.names) {
        const file = node('span');
        file.append(icon('notes'),node('span',name));
        files.append(file);
      }
      if (task.names.length > 3) {
        const reveal = disclosure(files,'cx-tool-summary');
        reveal.append(icon('folder'),node('span','材料清单 · '+task.names.length+' 份'),node('i','','wb-row-chevron'));
        opening.append(reveal);
      }
      opening.append(files);
    }
    if (task.case_scope) opening.append(scopeDetail(task));
    return opening;
  }
  function assistantLabel() {
    const label = node('div','','wb-assistant');
    const logo = node('img');
    logo.src = window.StellaTaskCenter.agents[activeAgent].icon;
    logo.alt = '';
    label.append(logo,node('span',agentName()));
    return label;
  }
  function renderLine(row,line,item) {
    const {who,text,count,index,tools,phase,draft_label} = line;
    const previous = row.chatLine;
    const canExport = who === activeAgent && !item.running && item.state !== 'cancelled' && phase !== 'commentary' &&
      !(item.kind === 'filing' && item.state === 'reading') && !!text.trim() && text !== item.result;
    const toolKey = tools && JSON.stringify([tools,!!item.approval]);
    if (previous?.who === who && previous.text === text && previous.count === count &&
        previous.index === index && previous.toolKey === toolKey && previous.phase === phase && previous.draft_label === draft_label &&
        previous.canExport === canExport && (!canExport || previous.revision === item.revision)) return;
    row.chatLine = {who,text,count,index,canExport,revision:item.revision,toolKey,phase,draft_label};
    row.className = who === activeAgent ? 'cx-codex' : 'cx-' + who;
    if (tools) {
      toolSteps(row,tools,item.approval);
    } else if (who === activeAgent) {
      row.classList.toggle('cx-commentary',phase === 'commentary');
      row.replaceChildren(resultBody(text,index === null ? item : null,true));
      if (!wb.harness.readOnly() && (canExport || index === null)) {
        const actions = resultActions(item,text,index);
        if (canExport && item.kind === 'pdf_split' && item.result) {
          const toggle = disclosure(actions,'cx-secondary-actions');
          toggle.append(icon('copy'),node('span','复制与导出'),node('i','','wb-row-chevron'));
          row.append(toggle);
        }
        row.append(actions);
      }
    } else {
      row.classList.toggle('cx-issue',phase === 'failure');
      row.textContent = text + (count > 1 ? ' · ' + count + ' 次' : '');
      if (who==='user' && draft_label) row.append(node('small',draft_label));
    }
  }
  function renderTurnOutput(row,group,item,downloadFile) {
    row.dataset.turn = group.outputTurn;
    row.className = 'cx-turn-output';
    if (group.documents && !row.draftHost) {
      const host = row.draftHost = node('div','','cx-turn-draft');
      row.append(host);
      if (!wb.harness.readOnly()) drafts.delivery(host,item);
      else if (item.draft_result?.plan) host.append(node('strong','起草方案 · 只读'),node('p',item.draft_result.plan));
      else if (item.draft_version) host.append(node('small',item.draft_version.case_id?
        '已另存的文稿仍可在本案中查看。':'已另存的文稿仍可在本机文稿中查看。'));
      else host.append(node('small','这条对话未保存文书文件。'));
    }
    if (group.files && row.dataset.files !== JSON.stringify(group.files)) {
      row.dataset.files = JSON.stringify(group.files);
      const links = row.fileLinks ||= node('div','','wb-compose-tools');
      const repeated=new Set(group.files.filter(file=>file.file_version>1).map(file=>file.filename));
      links.replaceChildren(node('small','临时文件 · 请在会话到期前下载'),...group.files.map(file=>{
        const version=repeated.has(file.filename)?' · 版本 '+file.file_version:'';
        return button('下载 '+file.filename+version,()=>downloadFile(file),'wb-link');
      }));
      row.append(links);
    } else if (!group.files && row.fileLinks) {
      row.fileLinks.remove();
      delete row.dataset.files;
    }
  }
  function renderTranscript(transcript,item,downloadFile) {
    // Keep progress between the surrounding turns. A new delta must not reset earlier disclosures.
    const groups = [];
    const files = new Map();
    if (downloadFile) {
      const versions = item.file_versions || (item.files_ready || []).map(filename=>({filename}));
      for (const file of versions) {
        const turn = file.turn ?? 0;
        if (!files.has(turn)) files.set(turn,[]);
        files.get(turn).push(file);
      }
    }
    // The opening request is separate. Old draft records predate the turn
    // marker and belonged to the initial task, before any follow-up.
    const draft = item.draft_result || item.draft_version || item.draft_temporary || item.draft_source_id;
    const draftTurn = item.draft_turn ?? 0;
    let turn = 0;
    function endTurn() {
      const documents = draft && draftTurn === turn;
      if (documents || files.has(turn)) groups.push({outputTurn:turn,documents,files:files.get(turn)});
      turn++;
    }
    for (const line of chatLines(item)) {
      if (line.who === 'user') endTurn();
      const progress = line.phase === 'commentary' || (line.who === 'status' && line.phase !== 'failure');
      if (progress && groups.at(-1)?.progress) groups.at(-1).progress.push(line);
      else groups.push(progress ? {progress:[line]} : line);
    }
    endTurn();
    // Keep the actual version picker and its selection mounted when a stream
    // adds a final message or the progress feed drops an old step.
    const rows = [], outputs = new Map();
    for (const row of transcript.children) {
      if (row.dataset.turn != null) outputs.set(Number(row.dataset.turn),row);
      else rows.push(row);
    }
    let message = 0;
    transcript.draftHost = null;
    groups.forEach((group,i)=>{
      const output = group.outputTurn != null;
      const row = (output ? outputs.get(group.outputTurn) : rows[message++]) || node('div');
      if (transcript.children[i] !== row) transcript.insertBefore(row,transcript.children[i] || null);
      if (output) {
        renderTurnOutput(row,group,item,downloadFile);
        if (group.documents) transcript.draftHost = row.draftHost;
        return;
      }
      const progress = group.progress;
      if (!progress) return renderLine(row,group,item);
      if (!row.classList.contains('cx-progress')) {
        const body = node('div','','cx-progress-body');
        const toggle = disclosure(body,'cx-progress-toggle',item.running || (!item.drafting && progress.length <= 5));
        row.className = 'cx-progress';
        row.chatLine = null;
        row.replaceChildren(toggle,body);
      }
      const [toggle,body] = row.children;
      const tools = progress.flatMap(line=>line.tools || []);
      const issues = tools.filter(t=>['failed','declined','interrupted'].includes(t.outcome)).length;
      const messages = progress.filter(line=>line.phase === 'commentary').length;
      const summary = [messages && messages+' 条进展',tools.length && tools.length+' 次工具调用'].filter(Boolean).join(' · ');
      toggle.hidden = progress.length === 1 && !messages;
      if (toggle.hidden) { body.hidden=false; toggle.setAttribute('aria-expanded','true'); }
      const key = summary+'|'+issues;
      if (toggle.dataset.summary !== key) {
        toggle.dataset.summary = key;
        toggle.replaceChildren(node('span','处理过程'),node('small',summary),
          node('span',issues ? issues+' 次未完成' : '','cx-issue'),node('i','','wb-row-chevron'));
      }
      while (body.children.length > progress.length) body.lastChild.remove();
      progress.forEach((line,j)=>{
        const step = body.children[j] || node('div');
        if (!step.parentNode) body.append(step);
        renderLine(step,line,item);
      });
    });
    while (transcript.children.length > groups.length) transcript.lastChild.remove();
  }
  function updateElapsed(item) {
    const elapsed = detail.querySelector('.cx-elapsed');
    if (!elapsed) return;
    const seconds = item.run_seconds;
    const text = seconds == null ? '' : '本轮 ' + (seconds >= 60 ? Math.floor(seconds / 60) + ' 分 ' : '') + seconds % 60 + ' 秒';
    if (elapsed.textContent !== text) elapsed.textContent = text;
  }
  function renderChat(task, header, msg) {
    const chat = node('div','','cx-chat');
    const phase = node('small','','cx-phase');
    header.firstChild.after(phase,node('small','','cx-elapsed'));
    const view = node('div','','cx-view');
    const lines = node('div','','cx-lines');
    lines.tabIndex = 0;
    lines.setAttribute('role','region');
    lines.setAttribute('aria-label','任务对话');
    const jump = button('回到最新消息',()=>{ lines.scrollTop = lines.scrollHeight; lines.focus({preventScroll:true}); },'cx-jump');
    jump.prepend(icon('send'));
    jump.hidden = true;
    const atEnd = () => lines.scrollHeight - lines.clientHeight - lines.scrollTop < 40;
    lines.onscroll = () => { jump.hidden = atEnd(); };
    view.append(lines,jump);
    if (task.request || task.names?.length || task.case || task.case_scope) lines.append(openingMessage(task));
    if (task.archived) lines.append(receiptProcess(task));
    const transcript = node('div','','cx-transcript');
    const working = node('div','','cx-working cx-running');
    working.setAttribute('aria-live','polite');
    const footer = node('div','','cx-footer');
    lines.append(transcript,working,footer);
    const progress = node('div','','wb-compose-tools harness-progress');
    progress.hidden = true;
    chat.append(view,progress,node('div','','cx-action'));
    async function downloadFile({filename,turn,file_version}) {
      const endpoint = apiBase() + '/download';
      const downloads = window.frameElement && window.parent.ApexDownloads;
      const options = {method:'POST', headers:{'Content-Type':'application/json','X-Stella-Tasks':'1'},
        body:JSON.stringify({id:task.id,filename,turn,file_version})};
      try {
        const response = downloads ? await downloads.fetch(endpoint,options,{
          name:filename,category:'ai',source:agentName(),purpose:'other'
        }) : await fetch(endpoint,options);
        if (!response.ok) throw new Error('临时文件不可用，可能已到期。');
        const blob = await response.blob();
        const a = node('a');
        a.download = filename;
        a.href = downloads ? downloads.objectURL(blob) : URL.createObjectURL(blob);
        document.body.append(a);
        a.click();
        a.remove();
        if (a.href.startsWith('blob:')) setTimeout(() => URL.revokeObjectURL(a.href),60000);
      } catch (error) { msg.textContent = error.message; }
    }
    detail.append(chat);
    async function control(operation,fields) {
      if (detail.inert) return;
      detail.inert = true;
      ++detailSeq;
      msg.textContent = '';
      try {
        let updated;
        const quote=operation==='reply' && !last.running ? reply.quoteFields?.() : null;
        if (operation==='reply' && extra.files.length) {
          const data=new FormData();
          data.append('kind','supplement');
          data.append('text',JSON.stringify({id:task.id,text:fields.text,revision:last.revision,...quote}));
          if (fields.model) {data.append('model',fields.model); data.append('effort',fields.effort||'');}
          for (const file of extra.files) data.append('file',file,file.name);
          updated=await api('',data);
        } else updated=await api(operation,{id:task.id,...fields,...quote});
        if (operation === 'reply') replyDrafts.delete(task.id);
        if (updated.running) tracking()?.(updated);
        if (selected === task.id) {
          if (operation==='reply' && reply.quoteFields && updated.state===mode) {
            input.value=extra.value='';
            added.replaceChildren();
            updateChat(updated);
            fitReply();
          } else if (operation === 'approve' && updated.state === mode) updateChat(updated);
          else renderDetail(updated);
        }
        void refresh();
      } catch (error) { msg.textContent = error.message; }
      finally {
        detail.inert = false;
        if (selected === task.id && operation === 'reply' && onScreen() &&
            (document.activeElement === document.body || detail.contains(document.activeElement))) {
          detail.querySelector('.cx-reply textarea')?.focus({preventScroll:true});
        }
      }
    }
    const reply = node('div','','cx-reply');
    const controls = node('div','','wb-compose-tools cx-controls');
    const input = node('textarea');
    input.rows = 1;
    input.placeholder = '继续追问，或补充本次任务要求…';
    input.setAttribute('aria-label','补充要求');
    input.title = (task.mode==='full'?'追问沿用本次完全访问权限。':'')+'Enter 发送，Shift+Enter 换行';
    const pickers = node('div','','cx-pickers');
    const choice = {};
    let last;
    pickers.refresh = () => {
      pickers.hidden = !last?.can_reply || last.running || !!last.approval || !!last.question || !!last.draft_result?.review_key || !catalog.length;
      if (pickers.hidden) return;
      Object.assign(choice,{model:last.model, effort:last.effort});
      setupPickers(pickers,choice,true);
    };
    const extra=node('input'), added=node('div','','wb-chips');
    extra.type='file'; extra.multiple=true; extra.hidden=true; extra.accept='.pdf,.doc,.docx,.jpg,.jpeg,.png,.txt,.md,.csv';
    extra.onchange=()=>{
      rememberReply(task,input,extra.files);
      added.replaceChildren();
      if(extra.files.length) added.append(node('span','本轮新增材料可能发往云端 · '+[...extra.files].map(f=>f.name).join('、')),
        button('移除',()=>{extra.value=''; extra.onchange();},'wb-link'));
      fitReply();
    };
    const attach=button('追加材料',()=>extra.click(),'wb-tool cx-attach');
    attach.prepend(icon('add'));
    const submit = button('',() => {
      const changed = !pickers.hidden && (choice.model !== last.model || choice.effort !== last.effort);
      if (changed && !catalog.some(item=>item.model === choice.model)) {
        msg.textContent = '未找到所选 ' + agentName() + ' 模型，请重新选择。';
        return;
      }
      if (input.hidden) return;
      if (input.value.trim() || extra.files.length) void control('reply',{text:input.value.trim() ? input.value : '请结合本轮新增材料继续。', ...(changed ? choice : {})});
      else input.focus();
    },'cx-send');
    const sendLabel = node('span');
    submit.append(icon('send'),sendLabel);
    function fitReply() {
      submit.disabled = !last?.can_reply || (!input.value.trim() && !extra.files.length);
      if (!autoSize && !reply.hidden) {
        input.style.height = 'auto';
        input.style.height = input.scrollHeight + 'px';
      }
    }
    input.oninput = ()=>{ rememberReply(task,input,extra.files); fitReply(); };
    input.addEventListener('keydown',e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.altKey && !e.isComposing && e.keyCode !== 229) {
        e.preventDefault(); submit.click();
      }
    });
    const stop = button('',() => control('interrupt',{}),'cx-stop');
    stop.title = '停止执行并结束会话，临时文件将清理。已完成的操作不会撤销。';
    stop.append(icon('stop'),node('span','停止执行'));
    controls.append(attach,pickers,submit,stop);
    reply.append(added,extra,input,controls);
    if (!task.archived) chat.append(reply);
    chat.update = item => {
      const first = !last;
      const follow = first || atEnd();
      const keepReplyVisible = !first && follow && onScreen() && !detail.classList.contains('wb-focus') &&
        (document.activeElement === document.body || detail.contains(document.activeElement)) &&
        chat.getBoundingClientRect().bottom <= innerHeight + 1;
      renderTranscript(transcript,item,downloadFile);
      working.hidden = !item.running || !!item.approval || !!item.question || !!item.goal?.paused || !!transcript.querySelector('.cx-progress-body:not([hidden]) .cx-running');
      if (!working.hidden && working.textContent !== item.phase) working.textContent = item.phase || '正在处理';
      const model = catalog.find(m=>m.model === item.model)?.name || item.model;
      phase.textContent = item.archived ? '' : [modeNames[item.mode || 'isolated'],model,strengths[item.effort] || item.effort].filter(Boolean).join(' · ');
      if (activeAgent === 'harness' || item.context_only) {
        const {goal,usage} = item;
        const details = [];
        if (item.context_only) details.push((item.draft_version?'沿用已保存问答':'仅沿用已保存问答') +
          (item.clipped ? '（最近 60000 字符）' : '') + ' · 如需原始材料请重新追加');
        if (goal?.limit) details.push((goal.paused ? '已暂停' : '连续执行') + ' · 第 ' + goal.round + ' / ' + goal.limit + ' 轮');
        if (goal?.reason) details.push(goal.reason);
        if (item.queued) details.push('补充要求已排队，等待处理');
        if (Number.isFinite(usage?.input_tokens)) details.push('输入 ' + usage.input_tokens + ' tokens');
        if (Number.isFinite(usage?.output_tokens)) details.push('输出 ' + usage.output_tokens + ' tokens');
        const pausable = goal?.limit && item.running && !item.archived && !item.approval && !item.question;
        const key = JSON.stringify([details,!!pausable]);
        if (progress.dataset.state !== key) {
          progress.dataset.state = key;
          progress.hidden = !details.length;
          progress.replaceChildren(node('small',details.join(' · ')));
          if (pausable) progress.append(button(goal.paused ? '继续执行' : '暂停执行',
            ()=>control(goal.paused ? 'resume' : 'pause',{}),'wb-link'));
        }
      }
      updateElapsed(item);
      if (activeAgent !== 'harness' && !item.context_only) progress.hidden = true;
      const refresh = first || last.running !== item.running || last.can_reply !== item.can_reply ||
        last.model !== item.model || last.effort !== item.effort || !!last.approval !== !!item.approval ||
        !!last.question !== !!item.question || !!last.draft_result?.review_key !== !!item.draft_result?.review_key;
      last = item;
      if (refresh) pickers.refresh();
      const action = chat.querySelector('.cx-action');
      const approval = item.approval;
      const retry = item.kind === 'filing' && item.phase === '未收到草稿';
      const question = item.question;
      const actionKey = approval?.key || (question && 'question-'+question.key) || (retry ? 'retry-'+item.revision : '');
      if (action.dataset.key !== actionKey) {
        action.dataset.key = actionKey;
        action.replaceChildren();
        if (approval) {
          const info = StellaTaskProgress.approvalInfo(item);
          const description = StellaTaskProgress.approvalPreview(item,info);
          const buttons = node('div','','wb-compose-tools');
          const decide = allow => control('approve',{key:approval.key,allow});
          buttons.append(button('拒绝',() => decide(false)),button(info.button,() => decide(true),'btn-primary'));
          action.append(node('strong',info.title),description,buttons);
        } else if (question) {
          action.append(StellaTaskProgress.questionCard(question,fields=>control('answer',fields)));
        } else if (retry) {
          action.append(node('strong','本轮结束，Stella 尚未收到可核对的草稿。可沿用本次材料重试，或在下方补充信息。'),
            button('重新交回草稿',()=>control('reply',StellaTaskProgress.retryFiling(item)),'btn-primary'));
        }
      }
      input.hidden = submit.hidden = !!item.organizer_id || (!item.can_reply && !item.running) || !!approval || !!question || !!item.draft_result?.review_key;
      if (item.mode==='full') input.placeholder = '追问仍使用完全访问权限…';
      else if (item.draft_result?.saved || item.draft_version) input.placeholder =
        '在这里追问。如需修改已保存的文稿，请点文稿旁的「让 '+agentName()+' 续改」。';
      else if (item.draft_result && !item.draft_result.plan) input.placeholder = '在这里追问。要续改临时文稿，请先在 Stella 编辑并保存。';
      else if (item.case_scope) input.placeholder = '可继续调阅原范围内的案件材料…';
      attach.hidden = added.hidden = input.hidden || (activeAgent === 'harness' && item.running) || ['filing','archive','pdf_split'].includes(item.kind);
      sendLabel.textContent = item.running ? '补充要求' : '继续对话';
      submit.title = sendLabel.textContent + ' (Enter)';
      stop.hidden = (!item.running && !question) || !!approval?.fields?.filing_draft;
      reply.hidden = stop.hidden && input.hidden;
      reply.classList.toggle('cx-steering',!!item.running);
      if (refresh) fitReply();
      if (follow) {
        const result = first && !item.running && !item.chat?.some(line=>line.who==='user') &&
          [...transcript.children].find(row=>row.chatLine?.index === null);
        lines.scrollTop = result ? result.getBoundingClientRect().top - lines.getBoundingClientRect().top : lines.scrollHeight;
      }
      lines.onscroll();
      if (keepReplyVisible && chat.getBoundingClientRect().bottom > innerHeight) chat.scrollIntoView({block:'end'});
    };
    return footer;
  }
  function scopeDetail(task,previous) {
    const names = task.case_names;
    if (!names?.length) return node('small',task.case_scope,'wb-scope-summary');
    const line = node('details','','wb-scope-summary');
    const summary=node('summary',task.case_scope);
    summary.append(node('i','','wb-row-chevron'));
    line.append(summary,node('small',names.join('\n')));
    line.open=!!previous?.open;
    return line;
  }
  function updateScope(task) {
    const previous=detail.querySelector('.wb-scope-summary');
    if (previous && task.case_scope) previous.replaceWith(scopeDetail(task,previous));
  }
  function updateChat(task) {
    updateScope(task);
    detailRevision = task.revision;
    const title = detail.querySelector('.workbuddy-access-head strong');
    title.textContent = task.running && !task.approval ? task.title : task.title + ' · ' + stateLabel(task);
    title.classList.toggle('cx-live-title',!task.approval && task.state !== 'review');
    const actions = detail.querySelector('.wb-task-actions');
    if (actions && !task.past) wb.workspace.actions(actions,task);
    detail.querySelector('.cx-chat').update(task);
  }
  function workBuddyTime(task) {
    const seconds = task.run_seconds;
    return seconds == null ? '' : (seconds >= 60 ? Math.floor(seconds/60)+' 分 ' : '') + seconds%60+' 秒';
  }
  function receiptProcess(task) {
    const status = node('div','','wb-process');
    const steps = node('ol');
    const toggle = disclosure(steps,'cx-tool-summary');
    const label = node('span');
    const elapsed = node('span','','wb-duration');
    const issue = node('span','','cx-issue');
    const stamps = node('span','','wb-receipt-time');
    const chevron = node('i','','wb-row-chevron');
    toggle.append(label,stamps,elapsed,issue,chevron);
    status.append(assistantLabel(),toggle,steps);
    let previous;
    status.update = item => {
      const history = item.steps || [];
      const last = history.at(-1);
      const working = item.state === 'reading';
      const lastStep = last?.label.startsWith('领取 · ') ? '已领取任务' : last?.label;
      const progress = working && lastStep ? ' · '+lastStep : '';
      const count = history.length ? (history.length === 48 ? '最近 ' : '')+history.length+' 条操作记录' : '';
      label.textContent = item.archived && embedded() && count ? 'Stella 回执 · '+count :
        item.archived ? count : [stateLabel(item)+progress,count].filter(Boolean).join(' · ');
      if (item.archived && last) {
        const sameDay = history[0].at.slice(0,10) === last.at.slice(0,10);
        const clock = at=>sameDay ? at.slice(11,19) : at.slice(0,19).replace('T',' ');
        stamps.textContent = [...new Set([clock(history[0].at),clock(last.at)])].join(' – ');
      }
      elapsed.textContent = workBuddyTime(item);
      toggle.classList.toggle('cx-running',working);
      toggle.disabled = chevron.hidden = !history.length;
      toggle.hidden = !label.textContent;
      const key = JSON.stringify(history);
      if (key === previous) return;
      previous = key;
      const failed = history.filter(step=>step.status === 'failed').length;
      issue.textContent = failed ? failed+' 次未完成' : '';
      steps.replaceChildren(...history.map(event=>{
        const li = node('li');
        li.dataset.status = event.status;
        const time = node('time',event.at.slice(11,19));
        time.dateTime = event.at;
        time.title = event.at.replace('T',' ');
        const result = {failed:'未完成',running:'处理中',success:event.count || '已完成'}[event.status] || '结果未知';
        li.append(time,node('span',event.label),node('small',result));
        return li;
      }));
    };
    status.update(task);
    return status;
  }
  function savedConversation(task,host) {
    const turns = node('div','','wb-history-turns');
    if (task.request || task.names?.length || task.case?.title) turns.append(openingMessage(task));
    const transcript = node('div','','cx-transcript');
    turns.append(receiptProcess(task),transcript);
    host.append(turns);
    renderTranscript(transcript,task);
    host.draftHost = transcript.draftHost;
  }
  function receiptChat(task,header) {
    const agent = agentName();
    const chat = node('div','','cx-chat');
    const view = node('div','','cx-view');
    const lines = node('div','','cx-lines');
    lines.tabIndex = 0;
    lines.setAttribute('role','region');
    lines.setAttribute('aria-label',agent+' 任务对话');
    header.firstChild.classList.add('cx-live-title');
    header.firstChild.after(node('small',task.requested_model ? '预选模型 · '+task.requested_model : '', 'cx-phase'));
    if (task.state !== 'cancelled' && (!task.past || task.request || task.names?.length)) {
      lines.append(openingMessage({...task,request:task.request || (task.names?.length ? '' : task.title)}));
    }
    const status = receiptProcess(task);
    lines.append(status);
    chat.update = status.update;
    if (task.recovery_error) lines.append(node('small','本机未能暂存任务，服务重启可能中断，请保持 Stella 运行。'));
    if (task.state === 'waiting') {
      lines.append(node('p','请在 WorkBuddy 核对并发送。已发送时，请等待客户端领取任务。'));
      retryActions(task, lines);
    } else if (task.state === 'reading') {
      lines.append(node('small','在此显示 Stella 收到的操作和结果。如需补充信息或授权，请在 WorkBuddy 中确认。'));
    } else if (task.state === 'expired') {
      lines.append(node('small',task.steps?.length ? '当前只能查看操作记录。可在「任务与历史」核对本机保存的对话。' : '暂无可回看的操作记录。'));
    }
    view.append(lines);
    chat.append(view);
    detail.append(chat);
    return lines;
  }
  function renderDetail(task) {
    // A state transition can rebuild the panel while someone is reading an earlier step.
    const old = detail.querySelector('.cx-chat');
    const toggles = root=>root.querySelectorAll('.cx-lines button[aria-controls^="wb-process-"]');
    const choices = old?.taskId === task.id ? Array.from(toggles(old),b=>b.dataset.chosen) : [];
    mode = task.state;
    detailRevision = task.revision ?? -1;
    const bar = node('div','','wb-compose-tools'), msg = node('p');
    msg.setAttribute('role','status');
    const header = node('div','','workbuddy-access-head');
    header.append(node('strong',task.title + ' · ' + stateLabel(task)),button('收起', () => {
      const old = selected;
      closeDetail();
      (list.querySelector('[data-id="' + old + '"]') || list.querySelector('.wb-record-toggle'))?.focus();
    },'wb-link'));
    detail.hidden = false;
    detail.classList.add('cx-detail');
    const thread = embedded() && task.state !== 'expired';
    detail.classList.toggle('wb-conversation',!thread);
    detail.replaceChildren(header);
    const screen = button(detail.classList.contains('wb-focus') ? '退出全屏' : '全屏对话',()=>{
      const lines = detail.querySelector('.cx-lines');
      const pinned = lines.scrollHeight - lines.scrollTop - lines.clientHeight < 40;
      const full = detail.classList.toggle('wb-focus');
      screen.replaceChildren(icon('expand'),full ? '退出全屏' : '全屏对话');
      if (pinned) lines.scrollTop = lines.scrollHeight;
      lines.onscroll?.();
      screen.focus({preventScroll:true});
      if (!full) detail.scrollIntoView({block:'nearest'});
    },'wb-link');
    screen.prepend(icon('expand'));
    screen.classList.add('wb-fullscreen');
    header.lastChild.before(screen);
    if (wb.ima && !task.organizer_id && !task.past && !task.archived)
      header.insertBefore(button('ima 检索',()=>openIma(task.id),'wb-link'),screen);
    wb.workspace.historyBack(header,task);
    if (task.organizer_id && task.state !== 'done') header.insertBefore(resultLink(task,'wb-link'),screen);
    if (hasProgress(task)) header.append(button(task.kind === 'filing' ? '在自动化立案中查看' : '在新建案件中查看',
      () => openProgress(task),'wb-link'));
    const output = thread ? renderChat(task,header,msg) : receiptChat(task,header);
    const hasDraft = task.draft_result || task.draft_version || task.draft_temporary || task.draft_source_id;
    if(!thread && (task.chat?.length || hasDraft)) {
      const transcript=node('div','','cx-transcript');
      output.append(transcript);
      renderTranscript(transcript,task);
    }
    if (!hasDraft && !embedded() && !task.chat?.length && task.result && (mode === 'done' || task.interrupted)) {
      const report = caseRecord(task) ? document.createDocumentFragment() : node('section','','wb-report');
      report.append(resultBody(task.result,task,true),resultActions(task,task.result));
      output.append(report);
    } else if (!hasDraft && task.result && mode !== 'done' && !task.interrupted) output.append(node('p',task.result));
    const actions=node('div','','wb-task-actions');
    output.append(actions);
    if(task.archived && (task.interrupted || task.drafting)) wb.workspace.reuseConversation(actions,task);
    else if(!embedded() && !task.past) wb.workspace.actions(actions,task);
    if (task.study && mode === 'done') {
      if (task.study.searched.length) output.append(node('small','已检索本地来源 · ' + task.study.searched.join('、')));
    }
    if (task.receipt) {
      const counts = Object.entries(task.receipt.saved_fields || {}).filter(([,n]) => n).map(([key,n]) => key + ' ' + n);
      output.append(node('p',(task.kind === 'archive' ? '已归档 ' + task.saved + ' 份原件' : '已保存') + (counts.length ? ' · ' + counts.join(' · ') : '')));
      if (task.kind === 'create_case') output.append(node('p','材料原件未自动归档。'));
      if (task.receipt.vector_message) output.append(node('p',task.receipt.vector_message));
      if (task.receipt.filing_id) {
        output.append(node('p','已回填本地表单和材料清单，尚未写入一张网。'));
        bar.append(button('打开自动化立案核对', () => openFiling(task.receipt.filing_id), 'btn-primary'));
      }
      const link = wb.activityLink(task.receipt.open_in_stella,task.title);
      if (link) bar.append(link);
    }
    if (task.draft && mode === 'review') {
      if (hasProgress(task)) {
        // Do not offer a second submit button backed by the unedited original.
        detail.append(node('strong',task.draft.title),node('p','在新建案件页选择委托人、调整识别结果并确认建案。'));
        bar.append(button('核对建案草稿',()=>openProgress(task),'btn-primary'));
      } else StellaTaskProgress.renderReview(task,detail,bar,fields => change(task,'confirm',fields,msg));
    }
    if ((!task.running && running(mode) && !task.approval && !task.question && !task.goal?.paused) || mode === 'review') {
      const cancel = button('取消任务', () => {
        const keep = button('保留任务', () => {
          bar.onkeydown = null;
          bar.replaceChildren(...original);
          msg.textContent = '';
          cancel.focus();
        });
        bar.replaceChildren(keep,button('确认取消任务', () => change(task,'cancel',{},msg)));
        bar.onkeydown = e => {
          if (e.key === 'Escape' && !e.isComposing) { e.stopPropagation(); keep.click(); }
        };
        msg.textContent = mode === 'review' ? '取消会放弃这份建案草稿，不会创建案件。' :
          '取消后无法继续本次任务。已发送的内容无法收回，已保存的记录保留。';
        keep.focus();
      });
      bar.append(cancel);
      const original = Array.from(bar.children);
    }
    output.append(bar);
    detail.append(msg);
    if (thread) updateChat(task);
    const chat = detail.querySelector('.cx-chat');
    const draft = !task.past && replyDrafts.get(task.id);
    chat.taskId = task.id;
    chat.draftHost = chat.querySelector('.cx-transcript')?.draftHost;
    if (chat.draftHost && (task.draft_result?.documents || task.draft_version)) {
      const reply=chat.querySelector('.cx-reply');
      if(thread && reply && !task.archived) drafts.quote(reply,chat.draftHost,draft?.quote);
    }
    const savedOnly=!task.past && !task.running && !task.approval && !task.question && !task.draft_result?.review_key &&
      (task.interrupted || (embedded() && mode==='done' && !task.can_reply && task.saved_id));
    if(task.archived || savedOnly || (!embedded() && !task.past && mode==='done')) wb.workspace.continueSaved(chat,task,detail);
    if (choices.length) toggles(chat).forEach((b,i)=>{
      if (choices[i] == null || b.hidden || b.disabled) return;
      if (choices[i] !== b.getAttribute('aria-expanded')) b.click();
      else b.dataset.chosen = choices[i];
    });
    if (draft) {
      const input = detail.querySelector('.cx-reply textarea');
      const picker = detail.querySelector('.cx-reply input[type=file]');
      if (input) {
        input.value = draft.text;
        if (picker && draft.files?.length) {
          picker.files = draft.files;
          picker.onchange();
        }
        input.oninput();
      }
    }
  }
  async function openDetail(id, intent='open', jump=null) {
    const version = ++detailSeq;
    const refresh = intent==='refresh';
    const scroll = jump?.scroll ?? window.scrollY;
    const row = rows.find(item=>item.id===id);
    if (row) rememberDetail(row.record_id);
    selected = id;
    markCurrent();
    if (!refresh) {
      detail.hidden = false;
      detail.textContent = '正在读取任务…';
      // A progress update can replace the activated row while details are loading.
      const focused=document.activeElement;
      if (intent==='open' && onScreen() && focused?.dataset.id===id && focused.matches('.wb-task-row:focus-visible')) {
        detail.focus({preventScroll:true});
        if (jump) jump.origin = detail;
      }
    }
    const origin = jump?.origin || document.activeElement;
    try {
      const task = row?.past ? {...row,...await (row.archived ? api('saved',{id,process:true}) :
        api('details',{id,past:true}))} : await api('details',{id});
      if (version !== detailSeq || !active || selected !== id) return;
      if (embedded() && !task.past && refresh && mode === task.state && detail.querySelector('.cx-chat')) {
        updateChat(task);
      } else if (!embedded() && refresh && mode === 'reading' && task.state === mode && detail.querySelector('.cx-chat')) {
        updateScope(task);
        detail.querySelector('.cx-chat').update(task);
      } else {
        const lines = refresh && detail.querySelector('.cx-lines');
        const position = lines && lines.scrollHeight - lines.clientHeight - lines.scrollTop >= 40 ? lines.scrollTop : null;
        const input = refresh && detail.querySelector('.cx-reply textarea');
        const focused = input && document.activeElement === input && onScreen();
        renderDetail(task);
        const next = detail.querySelector('.cx-reply textarea');
        if (focused && next) {
          next.focus({preventScroll:true});
          next.setSelectionRange(input.selectionStart,input.selectionEnd,input.selectionDirection);
        }
        if (position !== null) {
          const view = detail.querySelector('.cx-lines');
          view.scrollTop = position;
          view.onscroll?.();
        }
      }
      if (intent==='restore' && !task.past && !task.archived && onScreen()) wb.ima?.resume(activeAgent,id,openIma);
    } catch (error) {
      if (version !== detailSeq) return;
      detail.hidden = false;
      detail.textContent = error.message;
    }
    // A restored row may reveal its details without taking focus. Respect
    // any input or scrolling that started while the request was in flight.
    if (!onScreen() || (refresh && !jump) || (jump && jump !== pendingJump)) return;
    if (jump?.fromHistory && refresh) {
      const header=detail.querySelector('.workbuddy-access-head');
      if(header) wb.workspace.historyBack(header,row);
    }
    const current = document.activeElement;
    if (current !== document.body && (intent === 'restore' || current !== origin)) return;
    const input = jump?.fromHistory && detail.querySelector('.cx-reply:not([hidden]) textarea:not([hidden])');
    if (intent !== 'restore') (input || detail).focus({preventScroll:true});
    if (window.scrollY === scroll) {
      (input || detail).scrollIntoView({block:!input && detail.offsetHeight > innerHeight ? 'start' : 'nearest'});
    }
  }
  function markCurrent() {
    const journal = list.closest('.workbuddy-activity');
    if (journal.classList.contains('wb-latest-only')) {
      // An older conversation opened from history takes the whole preview.
      const other = !!(visible && selected && list.querySelector('.wb-record-toggle')?.dataset.id !== selected);
      journal.classList.toggle('wb-other-detail',other);
      journal.querySelector('h2').textContent = other ? '当前对话' : '最近对话';
    }
    for (const b of list.querySelectorAll('.wb-task-row[aria-controls="wb-detail"]')) {
      b.setAttribute('aria-expanded', String(visible && selected === b.dataset.id));
    }
  }
  function latestConversation(items) {
    // Results use the same local ISO timestamps. The live turn wins a tie.
    let latest;
    for (const task of items) {
      if (task.state === 'cancelled' || (task.past && !task.archived)) continue;
      if (!latest || task.created_at > latest.created_at) latest = task;
    }
    return latest;
  }
  // The short-lived feed drives progress, desktop handoffs and recovery only.
  // All browsable rows, including on the quick page, belong to the journal.
  function update(items,past=[]) {
    if (!active) return;
    for (const id of replyDrafts.keys()) {
      if (!items.some(t=>t.id===id && !['cancelled','expired','failed'].includes(t.state))) replyDrafts.delete(id);
    }
    items = [...items,...past.filter(item=>item.archived)];
    const previous = rows.find(t => t.id === selected);
    let current = items.find(t => t.id === selected);
    let restore = previous?.record_id;
    if (!selected && restoreDetail) {
      try { restore = sessionStorage.getItem(detailKey()); } catch {}
      if (restore && restore !== latestConversation(items)?.record_id) {
        restore = null;
        rememberDetail();
      }
    }
    restoreDetail = false;
    const replacement = !current && items.find(t => (!t.past || t.archived) &&
      ((restore && t.record_id === restore) || (t.archived && t.id === (previous?.saved_id || previous?.snapshot_id))));
    if (selected && !current) closeDetail();
    if (replacement) {
      selected = replacement.id;
      current = replacement;
    } else if (!current && restore) rememberDetail();
    if (preparedId && !items.some(t => t.id === preparedId && t.state === 'waiting')) {
      preparedId = '';
      prepared.hidden = true;
      prepared.replaceChildren();
      if (!busy) notice();
    }
    const fingerprint = data => data.map(t => [t.id,t.state,t.phase,t.draft_status,t.running,t.pdf_read,t.case_opened,t.saved,t.saved_id,t.snapshot_id,t.interrupted,t.save_error,t.recovery_error,t.question?.key,t.goal?.paused,Math.ceil(t.remaining / 60)].join(':')).join(',');
    const saveChanged = current && previous && (previous.saved_id !== current.saved_id || previous.keep !== current.keep);
    const dirty = fingerprint(items) !== fingerprint(rows);
    rows = items;
    if (dirty || replacement) {
      wb.workspace.attention(items.filter(wb.workspace.needsMe));
      wb.workspace.liveChanged();
    }
    if (embedded() && current) updateElapsed(current);
    if (!embedded() && current) {
      const duration = detail.querySelector('.wb-duration');
      if (duration) duration.textContent = workBuddyTime(current);
    }
    if (onScreen() && !pendingJump) wb.ima?.resume(activeAgent,'',openIma);
    if (replacement) void openDetail(current.id,'restore');
    else if (current && !pendingJump && (saveChanged || current.state !== mode || current.case_opened !== previous?.case_opened ||
        (!embedded() && current.state === 'reading' && current.step_version !== previous?.step_version) ||
        (embedded() && !current.past && current.revision !== detailRevision)) && !detail.inert) void openDetail(current.id,'refresh');
    const track = tracking();
    if (track) for (const t of rows.filter(t => embedded() ? t.running : running(t.state))) track(t);
    if (!embedded() && !pendingJump && onScreen()) {
      const target = handoff()?.takeClaim(items);
      if (target && !target.receipt?.filing_id && target.id !== selected) {
        void openDetail(target.id,'restore');
      }
    }
    schedule();
  }
  function schedule() {
    clearTimeout(timer);
    if (!active || !visible || document.hidden) return;
    const next = Math.min(...rows.map(t => t.past ? t.expires ? Math.max(1000,t.expires*1000-Date.now()+1000) : Infinity : t.remaining*1000+1000),60000);
    if (embedded() && window.frameElement?.closest('.tab-page:not(.active)')) return;
    if (embedded() && rows.some(t => t.running)) {
      timer = setTimeout(refresh, rows.some(t => t.running && t.id === selected) ? 600 : 2200);
    } else if (rows.length) timer = setTimeout(refresh, !tracking() && rows.some(t => running(t.state)) ? 3500 : next);
  }
  async function refresh(explicit = false) {
    // A desktop web view may still report hidden when it switches agents.
    // Load the selected list once. Only a visible page may keep polling.
    if (!active || !visible || (document.hidden && !explicit)) return;
    const version = ++updateSeq;
    clearTimeout(timer);
    try {
      const data = await api('recent');
      if (version === updateSeq) update(data.items,data.past);
    } catch {
      if (version !== updateSeq) return;
      if (selected) notice('暂时无法更新任务进度，正在重试…');
      if (active && visible && !document.hidden) timer = setTimeout(refresh,3500);
    }
  }
  const hostTab = window.frameElement?.closest('.tab-page');
  const onScreen = () => visible && !document.hidden && (!hostTab || hostTab.classList.contains('active'));
  if (hostTab) new MutationObserver(() => {
    if (hostTab.classList.contains('active')) void refresh();
    else clearTimeout(timer);
  }).observe(hostTab,{attributes:true,attributeFilter:['class']});
  document.addEventListener('visibilitychange', () => document.hidden ? clearTimeout(timer) : refresh());
  window.addEventListener('focus', () => { if (rows.length && !detail.inert) void refresh(); });
  window.addEventListener('apex:workbuddy-tasks', e => {
    if (!embedded() && active && visible) { ++updateSeq; update(e.detail.items || e.detail,e.detail.past); }
  });
  // The side search never changes the active agent or submits the target draft.
  function openIma(id='',view) {
    const agent = activeAgent;
    const current = () => active && visible && !busy && agent === activeAgent &&
      (!id || (selected === id && !detail.hidden && detail.querySelector('.cx-chat')?.taskId === id));
    if (!current()) return;
    wb.ima.open({
      agent,id,current,
      append(text) {
        if (!current()) return false;
        const field = id ? detail.querySelector('.cx-reply:not([hidden]) textarea:not([hidden])') : request;
        if (!field || field.readOnly || field.disabled || field.closest('[inert],[hidden]')) return false;
        field.value += (field.value.trim() ? '\n\n' : '') + text;
        field.dispatchEvent(new Event('input',{bubbles:true}));
        return field;
      },
      workbuddy(op,body,signal) {
        const headers = {'X-Stella-Tasks':'1'};
        if (!op) {
          headers['X-Stella-Retention']='always';
          headers['X-Stella-Ima']='1';
        }
        else headers['Content-Type']='application/json';
        return taskRequest('/api/workbuddy/tasks',op,{method:'POST',cache:'no-store',headers,signal,
          body:op ? JSON.stringify(body) : body});
      }
    },view);
  }
  get('ima')?.addEventListener('click',()=>openIma());
  function hasDraft() {
    return !!(request.value.trim() || files.length || folder || target || workflow || study || kind!=='custom' ||
      drafts.paused() || wb.workspace.hasReply() || replyDrafts.size || detail.querySelector('textarea')?.value);
  }
  window.addEventListener('apex:task-display',suggest);
  window.addEventListener('storage',event=>{
    if (event.key==='stella.tasks.'+activeAgent+'.suggest') suggest();
    if (event.key==='stella.tasks.'+activeAgent+'.mode' && !busy && !hasDraft() && selectableMode()) {
      executionMode=defaultMode();
      if (active) compose();
    }
  });
  wb.tasks = {
    hasDraft, select, shortcut, prefill, models, defaultPicker, api, resultBody, resultActions, resultLink, chatLines, savedConversation, choose, refresh, stateLabel,
    draftDelivery:drafts.delivery, draftQuote:drafts.quote, markCurrent, closeDetail, readJournal, latestConversation, openFiling, hasReplyDraft:()=>replyDrafts.size>0,
    caseKinds:Object.keys(caseGuides),
    draft:()=>({text:request.value,kind,layout,
      ...(workflow ? {kind:'case_workflow',workflow:workflow.id,savedInstruction:true,
        choice:workflow.choice,diagramTemplates:workflow.diagramTemplates} : {}),
      modelChoice:embedded() ? {...pendingChoice} : null,
      sources:study ? [...study.sources].filter(k=>k!=='article') : [],
      settings:study ? {format:study.format,side:study.side,filters:[...study.filters]} : null}),
    setLayout,
    async jump(id, fromHistory=false) {
      // A different conversation must never flash while the quick page refreshes.
      if (selected && selected !== id) closeDetail();
      restoreDetail = false;
      const jump = pendingJump = {fromHistory};
      try {
        const loading = !visible ? wb.showPage('wb-quick-title') : !rows.some(t=>t.id===id) && refresh(true);
        jump.origin = document.activeElement;
        jump.scroll = window.scrollY;
        if (loading) await loading;
        if (pendingJump !== jump || !visible) return;
        const row=rows.find(t=>t.id===id);
        if (!row) {
          wb.workspace.liveChanged();
          return window.showToast('任务状态已变化，请刷新「任务与历史」后重试。','error');
        }
        if (!embedded() && row.claimed_at) handoff()?.takeClaim([row]);
        if (!fromHistory && !embedded() && row.receipt?.filing_id) return openFiling(row.receipt.filing_id);
        const reuse=fromHistory && selected===id && !detail.hidden && detail.querySelector('.cx-chat');
        await openDetail(id,reuse?'refresh':'open',jump);
      } finally {
        if(pendingJump===jump) pendingJump=null;
      }
    },
    busy:() => busy || savingDefault || detail.inert,
    page(show) {
      // An explicit history jump may open any conversation. Plain navigation
      // back to Quick must not reopen an older detail next to the latest row.
      if (show && !pendingJump && selected && selected !== latestConversation(rows)?.id) closeDetail();
      visible = show;
      if (show) return refresh(true);
      pendingJump = null;
      if (fullDialog.open) fullDialog.close('cancel');
      questionScope.cancel(); closePicker(); closeLibrary(); closeCases(); clearTimeout(timer);
    },
    configure(enable,agent='workbuddy',choices=[],saved={},canReadMaterials=false) {
      const switching = agent !== activeAgent;
      if (!enable || switching) wb.ima?.reset();
      const cx = wb.direct(agent);
      const permissionChanged=materialAccess!==canReadMaterials;
      materialAccess=canReadMaterials;
      if (!enable || switching) replyDrafts.clear();
      if (!enable) drafts.discardPaused();
      else if (switching) drafts.switchPausedAgent();
      const changed = defaults[shortcut()] !== saved[shortcut()];
      defaults = saved;
      if (!cx) wbCatalog = choices;
      if (active === enable && !switching) {
        if (enable && permissionChanged && target && ['custom','study'].includes(kind) && workflow?.id!=='pleadings') {
          if (target.defaultFolder) selectCaseFolder(target);
          compose();
        }
        if (changed) { selectedShortcut = null; applyDefault(); }
        return showWorkBuddyModel();
      }
      selectedShortcut = null;
      wb.workspace.attention([]);
      if (folder?.pending) clearFolder();
      ++materialDraft;
      if (switching) closeDetail();
      activeAgent = agent;
      if (switching) {
        // A model preview, effort and pending refresh all belong to one recipient.
        ++modelRequest;
        catalog = [];
        previewCatalog = false;
        modelList.replaceChildren();
        modelList.syncChoice = null;
        modelList.setAttribute('aria-label','本次 ' + agentName() + ' 设置');
        generalChoice = cx ? modelSettings.readChoice(activeAgent) : {};
        pendingChoice = generalChoice;
        splitPDF = null;
        if (fullDialog.open) fullDialog.close('cancel');
        executionMode = defaultMode();
        wb.harness.resetGoal();
        questionScope.render(null);
        ++updateSeq;
        clearTimeout(timer);
        closeCases();
        closeLibrary();
        clearChoice();
        rows = [];
        prepared.hidden = true;
        prepared.replaceChildren();
        preparedId = '';
        notice();
        group = 'views';
        groups.querySelector('[data-group=cases]').hidden = cx;
        closePicker();
      }
      active = enable;
      wbModels.hidden = cx || !enable;
      modelList.hidden = !cx || !enable;
      if (cx && enable) {
        applyDefault();
        if (!catalog.length && choices.length) models(choices,true);
        void loadModels();
      }
      if (!enable) closePicker();
      if (!cx || !enable) {
        ++modelRequest;
        catalog = [];
      }
      get('quick').classList.toggle('wb-enhanced',enable);
      get('task-home').hidden = get('recent').hidden = get('category-slot').hidden = !enable;
      get('note').hidden = enable;
      if (enable) {
        get('category-slot').append(get('categories'));
        if (target?.defaultFolder && workflow?.id!=='pleadings') selectCaseFolder(target);
        compose();
      } else {
        ++updateSeq;
        clearChoice();
        clearTimeout(timer);
        closeCases();
        closeDetail();
        rows = [];
        if (!switching) {
          files = [];
          target = null;
          resetOptions();
          kind = 'custom';
          request.value = '';
        }
        prepared.hidden = true;
        prepared.replaceChildren();
        chips.replaceChildren();
        materials.replaceChildren();
        notice();
        get('note').after(get('categories'));
      }
    }
  };
})();
