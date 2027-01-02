// Use fixed templates or a scoped handoff. Never inspect the case form or clipboard.
(() => {
  if (!['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)) return;
  const center = document.getElementById('wb-quick');
  const categories = document.getElementById('wb-categories');
  const grid = document.getElementById('wb-grid');
  const phone = document.getElementById('wb-phone');
  const search = document.getElementById('wb-search');
  const clear = document.getElementById('wb-clear');
  const results = document.getElementById('wb-results');
  const defaultsButton = document.getElementById('wb-defaults');
  const defaultsStatus = document.getElementById('wb-defaults-status');
  let editingModels = false;
  const setup = document.getElementById('wb-embedding');
  const install = document.getElementById('wb-install-model');
  const progress = document.getElementById('wb-embedding-status');
  const setupLinks = document.querySelectorAll('a[href="#wb-embedding-title"]');
  const titles = { knowledge:'知识库', cases:'案件概况', schedule:'开庭和待办', article_details:'文章全文与笔记',
    case_materials:'材料与归档', deadlines:'案件期限与历史待办', create_case:'新建案件', create_article:'新增知识库文章',
    create_todo:'新增待办', add_material:'添加案件材料' };
  const icons = {
    filing: 'M4 20h16M2 8l10-5 10 5H2Zm4 3v6m4-6v6m4-6v6m4-6v6',
    presets: 'M8 6h12M8 12h12M8 18h12M3 6h.5M3 12h.5M3 18h.5',
    add: 'M12 4v16M4 12h16',
    folder: 'M3 7V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Zm0 2h18',
    minus: 'M5 12h14',
    pin: 'm14 3 7 7m-8-6-3 5-5 2 8 8 2-5 5-3M9 15l-6 6',
    grip: 'M9 5h.1M15 5h.1M9 12h.1M15 12h.1M9 19h.1M15 19h.1',
    send: 'M12 20V4M5 11l7-7 7 7',
    stop: 'M7 6h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1Z',
    expand: 'M14 4h6v6m0-6-6 6M10 20H4v-6m0 6 6-6',
    terminal: 'm4 6 6 6-6 6m9 0h7',
    link: 'M9 15l6-6M10 6l2-2a5.66 5.66 0 0 1 8 8l-2 2M14 18l-2 2a5.66 5.66 0 0 1-8-8l2-2',
    create_case: 'M4 7h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2ZM8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M9 14h6m-3-3v6',
    save_article: 'M6 3h12a1 1 0 0 1 1 1v17l-7-5-7 5V4a1 1 0 0 1 1-1ZM9 9h6m-3-3v6',
    add_todo: 'M20 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h10M8 11l4 4L22 4',
    archive: 'M3 8h18v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2ZM2 4h20v4H2ZM9 12h6',
    recent: 'M12 6v6l4 2M3 11a9 9 0 1 1 2 7M3 5v6h6',
    today: 'M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM3 10h18M8 3v4m8-4v4M8 15h4',
    find_case: 'M18 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM16 15l6 6',
    pdf_split: 'M4 10V3h16v7M4 14v7h16v-7M2 12h3m3 0h3m3 0h3m3 0h2',
    inventory: 'M8 5h13M8 12h13M8 19h13M3 5h.5M3 12h.5M3 19h.5',
    notes: 'M5 4h10l4 4v12H5ZM9 11h6M9 15h4',
    copied: 'M4 12l5 5L20 6',
    copy: 'M9 9h9a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2h-7a2 2 0 0 1-2-2ZM15 6V3H4v12h2',
    lock: 'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3m-4 5v1',
    arrow: 'M6 18 18 6M7 6h11v11'
  };
  Object.assign(icons, { organize_folder:icons.folder, research:icons.find_case, deadlines:icons.recent, brief:icons.today, digest:icons.notes });
  // These are composer templates, never direct desktop launch commands.
  const workflows = [
    ['timeline','案件时间轴','按日期梳理事件、当事人与出处','recent',
      '请整理案件时间轴，标明关键事件的时间、主体和出处，区分当事人主张与已认定事实，指出冲突和待核日期。'],
    ['case_visualization','诉讼可视化','整理关系、资金流向与争议节点','link',
      '请交回 Stella 原生诉讼图稿，每份只回答一个问题。图上突出关键关系或对照事项，出处和待核说明单独列示。'],
    ['material_analysis','材料分析','比对材料，提炼争点与证据缺口','notes',
      '请分析案件材料，围绕办案目标指出关键事实、证据之间的联系与矛盾，以及值得追查的线索，注明依据。'],
    ['knowledge_match','案件关联知识','按案情与立场检索本地知识库','research',
      '请围绕本案问题检索 Stella 本地知识库，列出相关文章、出处、核心观点、与案情的对应关系及适用限制。区分支持和相反观点。'],
    ['pleadings','起草文书','诉讼与仲裁文书、证据清单和合集','notes',
      '可补充办理目标、请求、争点或行文要求…'],
    ['fact_check','核对文书事实','逐句比对文书与证据原文','add_todo',
      '请对照证据核对文书中的事实，指出有误、缺乏依据或需要澄清的表述，标明原句、证据出处并给出修改建议。'],
    ['evidence_book','按文书编排证据','拟定证据顺序、对应事实和证明目的','inventory',
      '请按文书的请求和待证事实编排证据目录草稿。逐项列明序号、证据名称、来源文件、页码、对应事实与具体证明目的，另列证据缺口。'],
    ['case_research','案件研究','起草案件要点，梳理双方观点','find_case',
      '请起草或完善案件要点，整理基本事实、双方主张和依据、争议焦点、证据及待核事项。注明材料出处，不确定的信息保留待核。']
  ].map(([id,title,subtitle,icon,prompt]) => {
    icons[id] = icons[icon];
    return {id,title,subtitle,prompt,workflow:true,group:'案件',scopes:id==='knowledge_match' ? ['knowledge'] : []};
  });
  const spacious = window.matchMedia('(min-width: 1091px) and (min-height: 720px)');
  if (center) spacious.addEventListener('change', () => {
    if (activeGroup === '常用' && !search.value && latest) render();
  });
  const agentName = (agent='workbuddy') => window.StellaTaskCenter.agents[agent].name;
  const direct = agent => ['codex','kimi','harness'].includes(agent);
  let latest;
  let actions = [], activeGroup = '常用', enabled = false, permissions = {}, opening = false;
  function icon(id) {
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    const path = document.createElementNS(svg.namespaceURI, 'path');
    svg.setAttribute('viewBox','0 0 24 24');
    svg.setAttribute('aria-hidden','true');
    path.setAttribute('d', icons[id] || icons.arrow);
    svg.append(path);
    return svg;
  }
  function node(tag, text, className) {
    const el = document.createElement(tag);
    if (tag === 'button') el.type = 'button';
    if (className) el.className = className;
    if (text) el.textContent = text;
    return el;
  }
  function feedback(button, message) {
    const out = (button.closest('[data-wb-quick]') || center)?.querySelector('[data-wb-feedback]');
    if (!out) return node('span');
    out.replaceChildren(message);
    out.hidden = !message;
    return out;
  }
  function missing(action,data=latest) {
    if (!data?.enabled || data.registered === false) return '连接 ' + agentName(data?.agent);
    const key = action.scopes.find(scope => !data.permissions?.[scope]);
    return key && (titles[key] || '相关权限');
  }
  function showPermission(action, button) {
    const scope = action.scopes.find(s => !permissions[s]) || action.scopes[0] || 'knowledge';
    if (center) {
      feedback(button, '');
      center.dispatchEvent(new CustomEvent('apex:workbuddy-access', {bubbles:true, detail:{scope, data:latest}}));
      return;
    }
    const name = titles[scope];
    const out = feedback(button, enabled ? '请开启「' + name + '」并保存权限，再回来使用。' : '请先连接 ' + agentName(latest?.agent) + ' 并保存所需权限。');
    const link = node('a', '去权限设置 →');
    link.href = '/workbuddy-manager#workbuddy-access-title';
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.addEventListener('click', event => {
      if (!window.frameElement || !window.parent.openWorkbuddyFromSettings) return;
      event.preventDefault();
      window.parent.openWorkbuddyFromSettings();
    });
    out.append(' ', link);
  }
  function handoffActions(source) {
    const items = [...source.filter(item => !item.workflow), ...workflows];
    if (!items.some(a => a.id === 'organize_folder')) {
      items.push({id:'organize_folder', group:'案件', title:'整理案件文件夹',
        subtitle:'按阶段、来源或材料性质生成整理预览', scopes:['case_materials']});
    }
    if (!items.some(a => a.id === 'filing')) {
      items.push({id:'filing', group:'案件', title:'一张网自动化立案',
        subtitle:'从文件夹或案件准备申请执行、民事一审材料', scopes:['case_materials']});
    }
    if (!items.some(a => a.id === 'pdf_split')) {
      items.push({id:'pdf_split', group:'案件', title:'智能拆分 PDF',
        subtitle:'按内容拆分扫描合集，逐份重命名', scopes:[]});
    }
    return items;
  }
  function configure(data) {
    const embedded = direct(data.agent);
    if (latest?.agent !== data.agent) {
      activeGroup = '常用';
      if (search) search.value = '';
    }
    latest = data;
    enabled = Boolean(data.enabled && data.registered !== false);
    permissions = data.permissions || {};
    if (Array.isArray(data.shortcuts)) actions = data.shortcuts;
    if (!center) return;
    if (data.task_handoff) actions = handoffActions(actions);
    window.StellaWorkBuddy.workspacePins.configure(enabled && data.task_handoff && !data.welcome ? desktopActions() : [],data.agent);
    window.StellaWorkBuddy.tasks?.configure(enabled && !!data.task_handoff, data.agent, embedded ? data.model_preview : data.handoff_models,
      data.model_defaults, !!permissions.case_materials);
    if (setup) {
      const state = data.embedding_model;
      setup.hidden = !(enabled && permissions.create_article &&
        ['model_required','disabled'].includes(state));
      for (const link of setupLinks) link.hidden = setup.hidden;
      if (!install.disabled) {
        install.hidden = state !== 'model_required';
        progress.textContent = state === 'disabled'
          ? '这台电脑已停用向量索引。原文、摘要和关联知识仍可保存。'
          : '下载一次即可自动处理新文章，并补齐已收录的文章。下载时只获取模型文件，不上传文章。';
      }
    }
    if (!categories.childElementCount) {
      for (const name of ['常用', '案件', '知识', '日程', '定时任务', '全部']) {
        const button = node('button', name);
        button.dataset.group = name;
        button.addEventListener('click', () => {
          customization = null;
          activeGroup = name;
          search.value = '';
          render();
        });
        categories.append(button);
      }
    }
    categories.querySelector('[data-group="定时任务"]').hidden = embedded;
    defaultsButton.hidden = !data.task_handoff || !enabled || !!data.welcome;
    editModels(false);
    render();
    if (!embedded) renderPhone();
  }
  function renderPhone() {
    const examples = document.getElementById('wb-examples');
    examples.replaceChildren();
    for (const [key, sentence] of [['create_article','转发法律文章或公开案例链接，自动收录原文、摘要和关联知识。'],
      ['create_case','发送非公开起诉状或判决书，选好委托人即可建案。'], ['create_todo','记待办，明天下午三点提醒我核对原件。']]) {
      const line = node('p', sentence);
      const granted = enabled && permissions[key];
      const status = node('span', granted ? '已开启' : '需开启');
      status.dataset.ready = String(!!granted);
      line.prepend(status);
      if (!granted) {
        const button = node('button', titles[key] + ' ↗');
        button.addEventListener('click', () => showPermission({scopes:[key]},button));
        line.append(button);
      }
      examples.append(line);
    }
  }
  const arrange = document.getElementById('wb-arrange');
  const customize = document.getElementById('wb-customize');
  const organize = document.getElementById('wb-organize-folder');
  if (organize) {
    organize.prepend(icon('organize_folder'));
    organize.onclick = () => start('organize_folder', organize);
  }
  let customization = null;
  function editModels(editing) {
    editingModels = editing;
    defaultsButton.setAttribute('aria-pressed', String(editing));
    defaultsButton.textContent = editing ? '完成设置' : '默认模型';
    customize.hidden = defaultsButton.hidden || editing;
    customization = null;
    defaultsStatus.hidden = !editing;
    if (editing) {
      const agent = agentName(latest.agent);
      defaultsStatus.textContent = agent + ' · 点选快捷操作设置默认模型，选择后自动保存到本机。';
    }
  }
  defaultsButton?.addEventListener('click', () => {
    editModels(!editingModels);
    render();
  });
  // Keep legacy task IDs available for history and case-page handoffs only.
  const desktopActions = (items=actions) => items.filter(item => item.group !== '手机' && item.id !== 'find_case');
  const pinsKey = (data=latest) => 'stella.taskPins.' + (data.agent || 'workbuddy');
  if (center) window.addEventListener('storage', e => {
    if (!latest || (e.key && e.key !== pinsKey()) || activeGroup !== '常用' || search.value) return;
    customization = null;
    render();
  });
  function pins(items,data=latest) {
    try {
      const saved = JSON.parse(localStorage.getItem(pinsKey(data)));
      if (Array.isArray(saved)) {
        const kept = [...new Set(saved)].map(k => items.find(i => i.id === k)).filter(Boolean).slice(0,6);
        if (kept.length || !saved.includes('find_case')) return kept;
      }
    } catch {}
    const priority = ['create_case','save_article','add_todo','filing','research','archive'];
    const ordered = [...new Set([...priority.map(k => items.find(i => i.id === k)).filter(Boolean), ...items])];
    return [...ordered.filter(i => !missing(i,data)), ...ordered.filter(i => missing(i,data))].slice(0,6);
  }
  const storageError = '未能保存常用操作，请检查本机存储权限。';
  function savePins(value,data=latest,output=results) {
    try {
      if (value === null) localStorage.removeItem(pinsKey(data));
      else localStorage.setItem(pinsKey(data), value);
    } catch {
      output.hidden = false;
      output.textContent = storageError;
      return false;
    }
    return true;
  }
  function beginCustomization() {
    try {
      customization = {saved:localStorage.getItem(pinsKey()), group:activeGroup, query:search.value};
    } catch { return feedback(customize, storageError); }
    activeGroup = '常用';
    search.value = '';
    if (grid.classList.contains('wb-favorites')) {
      // Keep the pressed button mounted so a hold can continue into a drag.
      showPinEditor(desktopActions());
    } else {
      render();
      grid.scrollIntoView({block:'nearest'});
    }
  }
  customize?.addEventListener('click', () => {
    if (!customization) return beginCustomization();
    customization = null;
    render();
  });
  function exitCustomization(cancel) {
    if (!savePins(cancel ? customization.saved : null)) return;
    if (cancel) {
      activeGroup = customization.group;
      search.value = customization.query;
    }
    customization = null;
    render();
    customize.focus();
  }
  document.getElementById('wb-reset-pins')?.addEventListener('click', () => exitCustomization(false));
  document.getElementById('wb-cancel-pins')?.addEventListener('click', () => exitCustomization(true));

  function showPinEditor(desktop) {
    customize.setAttribute('aria-expanded', 'true');
    customize.textContent = '完成';
    arrange.hidden = false;
    const chosen = Array.from(grid.children, card => desktop.find(item => item.id === card.dataset.pin));
    grid.classList.toggle('wb-sortable', chosen.length > 1);
    results.textContent = chosen.length > 1 ? sortHint() : chosen.length ? '点减号移除，下方可添加操作' : '从下方选择常用操作';
    for (const [i, card] of Array.from(grid.children).entries()) {
      const launch = card.querySelector('.wb-launch');
      delete launch.dataset.wbStart;
      launch.tabIndex = -1;
      launch.setAttribute('aria-disabled','true');
      card.querySelector('.wb-copy')?.remove();
      card.querySelector('.wb-card-pin')?.remove();
      pinControls(card, chosen[i], chosen);
    }
    const choices = document.getElementById('wb-pin-choices');
    const full = chosen.length >= 6;
    document.getElementById('wb-pin-count').textContent = full ? '已满 6 项，移除一项后可添加' : '已选 ' + chosen.length + ' / 6';
    choices.replaceChildren();
    for (const item of desktop) {
      if (chosen.includes(item)) continue;
      const add = node('button',item.title,'wb-add-pin');
      add.prepend(icon('add'));
      add.disabled = full;
      add.onclick = () => {
        if (!savePins(JSON.stringify([...chosen, item].map(i => i.id)))) return;
        render();
        grid.lastElementChild.querySelector('.wb-grip, .wb-unpin').focus();
      };
      choices.append(add);
    }
  }
  function pinControls(card, item, chosen) {
    if (chosen.length > 1) {
      const grip = node('button','','wb-grip');
      grip.append(icon('grip'));
      grip.title = '拖动排序，也可用方向键移动';
      grip.setAttribute('aria-label', '移动' + item.title + '，' + grip.title);
      grip.onclick = () => { results.textContent = grip.title; };
      card.prepend(grip);
    }
    const remove = node('button','','wb-unpin');
    remove.append(icon('minus'));
    remove.title = '从常用移除「' + item.title + '」';
    remove.setAttribute('aria-label', remove.title);
    remove.onclick = () => {
      const index = chosen.indexOf(item);
      if (!savePins(JSON.stringify(chosen.filter(i => i !== item).map(i => i.id)))) return;
      render();
      ((grid.children[index] || grid.lastElementChild)?.querySelector('.wb-unpin') ||
        arrange.querySelector('.wb-add-pin')).focus();
    };
    card.append(remove);
  }
  function movePin(from, to) {
    const order = Array.from(grid.children, card => card.dataset.pin);
    if (to === from || to < 0 || to >= order.length) return;
    order.splice(to, 0, order.splice(from, 1)[0]);
    if (!savePins(JSON.stringify(order))) return;
    render();
    const card = grid.children[to];
    card.querySelector('.wb-grip').focus({preventScroll:true});
    card.scrollIntoView({block:'nearest'});
    results.textContent = '「' + card.querySelector('strong').textContent + '」已移至第 ' + (to+1) + ' 位';
  }

  // Use the original grid cells for hit testing, even while their contents move.
  let drag = null, suppressClick = false;
  function sortHint() {
    return matchMedia('(pointer: coarse)').matches
      ? '拖动左侧六个点排序，松手自动保存' : '拖动卡片排序，松手自动保存';
  }
  function columns() {
    return getComputedStyle(grid).gridTemplateColumns.split(' ').length;
  }
  function previewDrag() {
    const g = drag;
    g.frame = 0;
    const bounds = grid.getBoundingClientRect();
    const x = g.x - bounds.left, y = g.y - bounds.top;
    const origin = g.slots[g.from];
    const inside = x >= -12 && x <= bounds.width+12 && y >= -12 && y <= bounds.height+12;
    // Dragging by the left grip must not widen the page at the right edge.
    const dx = Math.max(-origin.x, Math.min(x-g.startX, bounds.width-origin.x-origin.width));
    g.card.style.transform = inside ? 'translate(' + dx + 'px,' + (y-g.startY) + 'px)' : '';
    const col = Math.min(g.cols-1, Math.max(0, Math.floor((x+g.gap/2)/(origin.width+g.gap))));
    const row = Math.max(0, Math.floor((y+g.gap/2)/(origin.height+g.gap)));
    const to = inside ? Math.min(row*g.cols+col, g.slots.length-1) : g.from;
    if (to !== g.to || inside !== g.inside) {
      g.to = to;
      g.inside = inside;
      results.textContent = inside ? '松手放到第 ' + (to+1) + ' 位' + (g.touch ? '' : '，按 Esc 取消') : '松手取消排序';
      grid.style.setProperty('--wb-slot', (Math.floor(to/g.cols)+1) + ' / ' + (to%g.cols+1));
      const order = g.slots.slice();
      order.splice(to, 0, order.splice(g.from, 1)[0]);
      order.forEach((slot, index) => {
        if (slot === origin) return;
        const dest = g.slots[index];
        slot.card.style.transform = 'translate(' + (dest.x-slot.x) + 'px,' + (dest.y-slot.y) + 'px)';
      });
    }
    if (!inside) return;
    const step = g.y < 42 && bounds.top < 0 ? -10 : g.y > innerHeight-42 && bounds.bottom > innerHeight ? 10 : 0;
    if (step) {
      const before = scrollY;
      window.scrollBy(0,step);
      if (before !== scrollY) g.frame = requestAnimationFrame(previewDrag);
    }
  }
  function finishDrag(commit = false) {
    const g = drag;
    if (!g) return;
    drag = null;
    clearTimeout(g.timer);
    if (g.capture.hasPointerCapture(g.id)) g.capture.releasePointerCapture(g.id);
    suppressClick = !commit || g.held || !!g.slots;
    if (!g.slots) return;
    results.textContent = sortHint();
    cancelAnimationFrame(g.frame);
    grid.classList.remove('wb-sorting');
    grid.style.removeProperty('--wb-slot');
    g.card.classList.remove('wb-lifted');
    for (const slot of g.slots) slot.card.style.removeProperty('transform');
    if (commit) movePin(g.from, g.to);
  }
  grid?.addEventListener('pointerdown', e => {
    if (!e.isPrimary || e.button !== 0 || drag) return;
    suppressClick = false;
    const card = e.target.closest('.wb-card');
    if (!card || customize.hidden || e.target.closest('.wb-copy, .wb-unpin, .wb-card-pin')) return;
    if (customization && (grid.childElementCount < 2 || (e.pointerType === 'touch' && !e.target.closest('.wb-grip')))) return;
    const capture = e.target.closest('button') || card;
    capture.setPointerCapture(e.pointerId);
    const g = drag = {card, capture, id:e.pointerId, x:e.clientX, y:e.clientY, touch:e.pointerType === 'touch'};
    if (!customization) {
      g.timer = setTimeout(() => {
        if (!card.getClientRects().length) return finishDrag();
        g.held = true;
        beginCustomization();
      }, 450);
    }
  });
  // Let a normal swipe scroll. Only take over after the long press has fired.
  grid?.addEventListener('touchmove', e => {
    if (drag?.held && e.cancelable) e.preventDefault();
  }, {passive:false});
  grid?.addEventListener('contextmenu', e => {
    if (drag?.touch) e.preventDefault();
  });
  grid?.addEventListener('pointermove', e => {
    const g = drag;
    if (g?.id !== e.pointerId) return;
    if (!g.slots) {
      if (Math.hypot(e.clientX-g.x,e.clientY-g.y) < (g.touch ? 9 : 5)) return;
      if (!customization || grid.childElementCount < 2) return finishDrag();
      const bounds = grid.getBoundingClientRect();
      g.startX = g.x - bounds.left;
      g.startY = g.y - bounds.top;
      g.slots = Array.from(grid.children, card => ({card, x:card.offsetLeft, y:card.offsetTop,
        width:card.offsetWidth, height:card.offsetHeight}));
      g.from = g.slots.findIndex(slot => slot.card === g.card);
      g.cols = columns();
      g.gap = parseFloat(getComputedStyle(grid).columnGap);
      grid.classList.add('wb-sorting');
      g.card.classList.add('wb-lifted');
    }
    g.x = e.clientX;
    g.y = e.clientY;
    if (!g.frame) g.frame = requestAnimationFrame(previewDrag);
  });
  grid?.addEventListener('pointerup', e => {
    if (drag?.id !== e.pointerId) return;
    if (drag.slots) {
      cancelAnimationFrame(drag.frame);
      drag.x = e.clientX;
      drag.y = e.clientY;
      previewDrag();
    }
    finishDrag(true);
  });
  for (const type of ['lostpointercapture','pointercancel']) {
    grid?.addEventListener(type, e => { if (drag?.id === e.pointerId) finishDrag(); });
  }
  grid?.addEventListener('click', e => {
    if (suppressClick && e.detail) {
      e.preventDefault();
      e.stopPropagation();
    }
  }, true);
  grid?.addEventListener('keydown', e => {
    const grip = e.target.closest('.wb-grip');
    if (!grip || drag || e.metaKey || e.ctrlKey || e.altKey) return;
    const from = Array.from(grid.children).indexOf(grip.parentElement);
    const cols = columns();
    const to = {ArrowLeft:from-1, ArrowRight:from+1, ArrowUp:from-cols, ArrowDown:from+cols,
      Home:0, End:grid.childElementCount-1}[e.key];
    if (to === undefined) return;
    e.preventDefault();
    movePin(from, to);
  });
  if (grid) {
    window.addEventListener('blur', () => finishDrag());
    window.addEventListener('resize', () => finishDrag());
    window.addEventListener('keydown', e => {
      if (!drag || e.key !== 'Escape') return;
      e.preventDefault();
      e.stopPropagation();
      finishDrag();
    }, true);
  }
  function render() {
    finishDrag();
    const query = search.value.trim().toLowerCase();
    const favorites = !customize.hidden && !query && activeGroup === '常用';
    arrange.hidden = true;
    customize.setAttribute('aria-expanded', 'false');
    customize.textContent = '自定义常用';
    feedback(search, '');
    clear.hidden = !search.value;
    for (const button of categories.children) button.setAttribute('aria-pressed', String(!query && button.dataset.group === activeGroup));
    document.getElementById('wb-article-note').hidden = direct(latest.agent) || !!query || activeGroup !== '知识';
    grid.replaceChildren();
    const desktop = desktopActions();
    let visible;
    if (query) {
      visible = desktop.filter(item => [item.title, item.group, item.subtitle, ...item.scopes.map(key => titles[key])]
        .join(' ').toLowerCase().includes(query));
    } else if (activeGroup === '常用' && latest.task_handoff) {
      visible = pins(desktop);
    } else if (activeGroup === '常用') {
      const available = desktop.filter(item => !missing(item));
      if (spacious.matches && available.length >= 9) {
        // Keep the third row aligned with the case, knowledge and calendar columns.
        const priority = ['create_case','save_article','add_todo','archive','recent','today','inventory','research','deadlines'];
        const ordered = priority.map(id => available.find(item => item.id === id)).filter(Boolean);
        visible = [...new Set([...ordered, ...available])].slice(0, 9);
      } else {
        visible = [...available, ...desktop.filter(item => missing(item))].slice(0, 6);
      }
      const filing = desktop.find(item => item.id === 'filing');
      if (filing && !visible.includes(filing)) visible[3] = filing;
    } else {
      visible = activeGroup === '全部' ? desktop : desktop.filter(item => item.group === activeGroup);
    }
    // Keep the six user-customizable cards intact and show a direct entry on the default page.
    if (organize) organize.hidden = !favorites || !!customization || visible.some(item => item.id === 'organize_folder');
    results.hidden = !query && !!visible.length;
    results.textContent = query ? visible.length ? '找到 ' + visible.length + ' 个操作' : '没有匹配的操作，试试「建案」或「待办」。'
      : visible.length ? '' : '当前分类暂无操作。';
    grid.classList.toggle('wb-favorites', favorites);
    grid.classList.remove('wb-sortable');
    if (favorites) {
      results.hidden = false;
      results.textContent = visible.length ? '点图钉添加到工作区，长按卡片可编辑常用操作' : '点「自定义常用」添加操作';
    }
    for (const item of visible) {
      const card = node('div', '', 'wb-card');
      card.dataset.group = item.group;
      if (favorites) card.dataset.pin = item.id;
      const mark = node('span','','wb-icon');
      mark.append(icon(item.id));
      const heading = node('strong', item.title);
      const launch = node('button', '', 'wb-launch');
      launch.dataset.wbStart = item.id;
      launch.setAttribute('aria-label', '在 WorkBuddy 预填' + item.title);
      if (latest.task_handoff) launch.setAttribute('aria-label', item.title);
      launch.setAttribute('aria-describedby','wb-note');
      if (editingModels) {
        delete launch.dataset.wbStart;
        launch.removeAttribute('aria-describedby');
        launch.append(mark, heading, node('small'), node('i','','wb-chevron'));
        card.classList.add('cx-pickers');
        card.append(launch);
        window.StellaWorkBuddy.tasks.defaultPicker(launch,item,defaultsStatus);
        grid.append(card);
        continue;
      }
      const needed = missing(item);
      heading.append(icon(needed ? 'lock' : 'arrow'));
      if (latest.welcome) {
        launch.setAttribute('aria-label',item.title + '，请先选择智能体');
        launch.append(mark,heading,node('small',item.group === '定时任务' ? '连接 WorkBuddy 后使用' : item.subtitle));
        launch.title = '请先选择智能体';
        card.append(launch);
        grid.append(card);
        continue;
      }
      if (needed) {
        card.dataset.locked = 'true';
        launch.setAttribute('aria-label', item.title + '，需先' + (enabled ? '开启' : '') + needed);
      }
      launch.append(mark, heading, node('small', needed ? (enabled ? '去开启「' + needed + '」' : '请先' + needed) : item.subtitle));
      launch.title = needed || (latest.task_handoff ? item.subtitle : item.prompt);
      const copyBtn = node('button', '', 'wb-copy');
      copyBtn.setAttribute('aria-label','复制通用提示词 · ' + item.title);
      copyBtn.title = '复制通用提示词，不含本次材料';
      copyBtn.append(icon('copy'));
      copyBtn.addEventListener('click', () => copy(item.id, copyBtn));
      card.append(launch);
      if (!customization) window.StellaWorkBuddy.workspacePins.addControl(card,item);
      if (!['filing','pdf_split','organize_folder'].includes(item.id) && !direct(latest.agent)) card.append(copyBtn);
      grid.append(card);
    }
    if (customization) showPinEditor(desktop);
  }
  async function loadAction(id) {
    const res = await fetch('/api/workbuddy/settings', {cache:'no-store'});
    if (!res.ok) throw new Error();
    // The WorkBuddy settings response omits the agent ID. Keep the active filter on refresh.
    configure({...await res.json(), agent:'workbuddy'});
    const action = actions.find(item => item.id === id);
    if (!action) throw new Error();
    return action;
  }
  async function copy(id, button) {
    let draft;
    try {
      draft = actions.find(item => item.id === id) || await loadAction(id);
      await navigator.clipboard.writeText(draft.prompt);
      if (center && button.classList.contains('wb-copy')) {
        button.replaceChildren(icon('copied'));
        button.classList.add('wb-copied');
        clearTimeout(button.resetCopy);
        button.resetCopy = setTimeout(() => {
          button.replaceChildren(icon('copy'));
          button.classList.remove('wb-copied');
        }, 1800);
      }
      feedback(button, '已复制「' + draft.title + '」指令，粘贴到想使用的 WorkBuddy 对话即可。');
    } catch {
      if (!draft) return feedback(button, '读取指令失败，请检查本机 Stella 连接。');
      const out = feedback(button, '请按复制快捷键复制以下指令。 ');
      const text = node('span',draft.prompt);
      out.append(text);
      out.scrollIntoView({block:'nearest'});
      const range = document.createRange();
      range.selectNodeContents(text);
      window.getSelection().removeAllRanges();
      window.getSelection().addRange(range);
    }
  }
  async function start(id, button) {
    if (opening) return;
    if (center && latest?.welcome) {
      const item = actions.find(a => a.id === id);
      if (item.group === '定时任务') document.querySelector('[data-setup="workbuddy"]').click();
      else document.getElementById('ai-welcome').dispatchEvent(new CustomEvent('apex:choose-agent',{detail:item}));
      return;
    }
    opening = true;
    button.disabled = true;
    if (center && direct(latest?.agent)) {
      try {
        const action = actions.find(a => a.id === id);
        if (!action) return;
        if (missing(action)) return showPermission(action,button);
        return await window.StellaWorkBuddy.tasks.select(id,button.hasAttribute('data-workspace-action'));
      } finally {
        opening = false;
        button.disabled = false;
      }
    }
    if (!center && id === 'create_case') {
      opening = false;
      button.disabled = false;
      if (window.frameElement && window.parent.StellaOpenWorkBuddyDraft) {
        return window.parent.StellaOpenWorkBuddyDraft({kind:id});
      }
      const link = node('a','在任务中心选择材料 ↗');
      link.href = '/workbuddy-manager?compose=create_case';
      link.target = '_blank';
      link.rel = 'noopener';
      feedback(button, '请在任务中心选择材料。').append(link);
      link.click();
      return;
    }
    feedback(button, '正在打开 WorkBuddy…');
    try {
      // The server checks the saved scope again, including after a revoke in another tab.
      const action = center && actions.find(item => item.id === id) || await loadAction(id);
      if (missing(action)) {
        const next = center ? await loadAction(id) : action;
        if (missing(next)) return showPermission(next, button);
      }
      if (id !== 'phone' && latest.task_handoff && center && window.StellaWorkBuddy.tasks) {
        feedback(button, '');
        return await window.StellaWorkBuddy.tasks.select(id,button.hasAttribute('data-workspace-action'));
      }
      const result = await fetch('/api/workbuddy/open?shortcut=' + encodeURIComponent(id),
        {method:'POST', cache:'no-store'});
      if (result.status === 403) {
        const fresh = await loadAction(id);
        if (missing(fresh)) return showPermission(fresh, button);
      }
      if (!result.ok || !(await result.json()).opened) throw new Error();
      feedback(button, '已请求预填「' + action.title + '」，请在 WorkBuddy 里发送。若输入框为空，请用复制按钮粘贴指令。');
    } catch {
      feedback(button, '未能预填。请检查电脑上的 WorkBuddy 是否已安装且已登录，或选择仅复制指令。');
    } finally {
      opening = false;
      button.disabled = false;
      if (center) center.dispatchEvent(new Event('apex:workbuddy-activity', {bubbles:true}));
    }
  }
  install?.addEventListener('click', async () => {
    if (install.disabled) return;
    install.disabled = true;
    progress.textContent = '正在下载并校验本机模型，已收录的文章不受影响。';
    try {
      const response = await fetch('/api/workbuddy/embedding-model', {method:'POST', cache:'no-store'});
      const result = await response.json();
      if (!response.ok || result.embedding_model !== 'installed') {
        progress.textContent = result.detail || '模型尚未就绪，请稍后重试。';
        return;
      }
      progress.textContent = '模型已就绪，正在后台补齐向量。可在操作记录中刷新查看进度。';
      install.hidden = true;
      for (const link of setupLinks) link.hidden = true;
      center.dispatchEvent(new Event('apex:workbuddy-activity', {bubbles:true}));
    } catch {
      progress.textContent = '暂时无法确认安装结果，请刷新页面查看或重试。';
    } finally {
      install.disabled = false;
    }
  });
  search?.addEventListener('input', () => {
    customization = null;
    render();
  });
  function resetSearch() {
    search.value = '';
    render();
    search.focus();
  }
  clear?.addEventListener('click', resetSearch);
  search?.addEventListener('keydown', event => {
    if (event.key === 'Escape' && search.value) {
      event.stopPropagation();
      resetSearch();
    }
  });
  for (const section of [center, phone]) section?.addEventListener('click', event => {
    const button = event.target.closest('button[data-wb-start]');
    if (button) void start(button.dataset.wbStart, button);
  });
  document.getElementById('wb-copy-phone')?.addEventListener('click', event => copy('phone', event.currentTarget));
  function leavePreview() {
    latest.welcome = false;
    render();
  }
  window.StellaWorkBuddy = { agentName, direct, start, copy, configure, leavePreview, opening:() => opening, node, icon, action: id => actions.find(a => a.id === id),
    workspaceActions: shortcuts => desktopActions(handoffActions(shortcuts)),
    favoriteCards: {key:pinsKey,pins,savePins},
    check(action, button) {
      if (!action || !missing(action)) return true;
      showPermission(action, button);
      return false;
    }
  };
})();
