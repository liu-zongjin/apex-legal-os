// One view for the online workspace and the small, cached phone entry.
(() => {
  'use strict';
  // The case workspace is usually embedded. Only the top document owns data.
  function openOfflineCase(id, section) {
    const top = window.top;
    if (!top.StellaOffline?.offline && navigator.onLine !== false) return false;
    return top.StellaOfflineView?.openCase(id, section) || false;
  }
  if (window !== window.top) {
    window.StellaOfflineView = {openOfflineCase};
    return;
  }
  const names = {rename: '修改案件名称', case: '新建案件', todo: '添加待办', case_note: '追加记录', article: '收录正文', link: '收录链接'};
  const labels = {title: '标题', case_number: '案号', client: '委托人', opponent: '对方当事人', court: '法院或仲裁机构', notes: '记录', due_date: '截止日期', content: '正文', url: '链接'};
  const paths = {
    cloud: 'M6 18a4.5 4.5 0 0 1-.2-9A6.5 6.5 0 0 1 18.5 10a4 4 0 0 1-.5 8H6ZM9 13l2 2 4-4',
    search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15 15l6 6',
    plus: 'M12 5v14M5 12h14', back: 'M15 5l-7 7 7 7', next: 'M9 5l7 7-7 7',
    folder: 'M3 8V6a2 2 0 0 1 2-2h5l2 3h7a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8ZM3 10h18',
    note: 'M6 3h9l4 4v14H5V3h1ZM9 12h6M9 16h5M14 3v5h5',
    link: 'M10 14l4-4M10 8l3-3a4.2 4.2 0 0 1 6 6l-3 3M8 10l-3 3a4.2 4.2 0 0 0 6 6l3-3',
    tick: 'M4 12l5 5L20 6'
  };
  const icon = key => '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="' + paths[key] + '"/></svg>';
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const update = (el, value) => { if (el.textContent !== value) el.textContent = value; };
  const date = ms => ms ? new Date(ms).toLocaleString('zh-CN', {month:'numeric', day:'numeric', hour:'2-digit', minute:'2-digit'}) : '';
  let model, view, entry, current = 'cases', limit = 40, selected, saving = false, listTop = 0;
  let autoOpened = false;
  const $ = selector => view.querySelector(selector);
  const findCase = id => model.cases.find(c => String(c.id) === String(id) || (c.localId != null && String(c.localId) === String(id)));

  function mount() {
    entry = node('button');
    entry.id = 'phone-offline-entry';
    entry.type = 'button';
    entry.className = 'tab-bar-action-btn';
    entry.setAttribute('aria-haspopup', 'dialog');
    entry.innerHTML = icon('cloud') + '<span hidden></span>';
    entry.onclick = () => open();
    const actions = document.querySelector('#tab-bar .tab-bar-actions');
    if (!model.standalone) {
      if (actions) actions.insertBefore(entry, actions.querySelector('#download-center-btn'));
      else if (document.querySelector('.shell .top-actions')) document.querySelector('.shell .top-actions').prepend(entry);
      else document.body.append(entry);
    }
    view = node('dialog');
    view.id = 'phone-offline-view';
    view.setAttribute('aria-labelledby', 'po-title');
    view.innerHTML = `
      <header class="po-head">
        <div class="po-headline">
          <button data-action="back" aria-label="返回" hidden>${icon('back')}</button>
          <div class="po-heading"><h1 id="po-title" tabindex="-1" autofocus>离线工作台</h1><div id="po-status" role="status"></div></div>
          <button data-action="close" aria-label="关闭离线工作台"><i class="apex-close-icon" aria-hidden="true"></i></button>
          <button data-action="online" hidden>返回 Stella</button>
        </div>
        <nav aria-label="离线工作台">
          <button data-tab="cases">案件</button>
          <button data-tab="collect">收录</button>
          <button data-tab="pending">待同步 <span id="po-count"></span></button>
        </nav>
      </header>
      <div class="po-scroll">
        <div id="po-message" role="status"></div>
        <p id="po-warning" hidden>请保留此页面，当前浏览器尚不能断网重开。</p>
        <section data-page="cases">
          <p id="po-address" class="po-help" hidden></p>
          <div class="po-tools">
            <label class="po-search">${icon('search')}<input type="search" autocomplete="off" placeholder="案名、案号、联系人" aria-label="查找案件" /></label>
            <button class="po-primary" data-action="new-case">${icon('plus')}新建案件</button>
          </div>
          <div class="po-between po-caption"><strong id="po-total"></strong><span id="po-saved"></span></div>
          <div id="po-cases"></div>
          <button class="po-more" data-action="more">显示更多</button>
        </section>
        <section data-page="detail" hidden></section>
        <section data-page="collect" hidden>
          <div class="po-collect">
            <button data-action="link">${icon('link')}收录链接</button>
            <button data-action="article">${icon('note')}粘贴正文</button>
          </div>
          <div id="po-collect-form"></div>
        </section>
        <section data-page="edit" hidden></section>
        <section data-page="pending" hidden>
          <div class="po-between"><strong>本机待同步</strong><button data-action="retry">重试同步</button></div>
          <p class="po-help">连接电脑后自动回传。同步成功的内容会从这里移除。</p>
          <p id="po-connection" class="po-help" hidden>正在重连 <strong></strong>。<a href="/?phone-check=1" rel="noopener noreferrer" target="_blank">检查连接</a><br>待同步内容保存在当前入口，请勿删除图标或清除网站数据。</p>
          <div id="po-queue"></div>
        </section>
        <p id="po-install" class="po-help" hidden>离线启动已就绪。断网后可用此浏览器从同一地址重新打开。</p>
      </div>`;
    document.body.append(view);
    $('#po-connection strong').textContent = location.host;
    $('[data-action=close]').hidden = model.standalone;
    $('[data-action=online]').hidden = !model.standalone;
    view.addEventListener('cancel', event => { event.preventDefault(); back(); });
    view.addEventListener('click', handleClick);
    for (const type of ['pointerdown', 'keydown', 'input', 'click']) {
      view.addEventListener(type, () => { autoOpened = false; });
    }
    view.addEventListener('submit', save);
    view.addEventListener('keydown', event => event.stopPropagation());
    $('.po-search input').oninput = () => { limit = 40; listCases(); };
    $('#po-collect-form').append(makeForm('link'), makeForm('article'));
    collect('link');
  }

  function open(tab, automatic = false) {
    if (!view) return;
    autoOpened = automatic;
    const wasOpen = view.open;
    if (!wasOpen) view.showModal();
    if (tab && current !== 'edit') {
      if (tab === 'article' || tab === 'link') { collect(tab); go('collect'); }
      else if (tab === 'case') edit('case');
      else if (['cases', 'collect', 'pending'].includes(tab)) go(tab);
    } else if (!wasOpen) go(current);
  }
  function close() {
    if (view?.open && !model.standalone && !saving) view.close();
  }
  function openCase(id, section, requireGroup = false) {
    if (!id || !model?.ready || current === 'edit' || saving) return false;
    const item = findCase(id);
    if (!item) return false;
    if (requireGroup && !item.details?.[section === 'memo' ? 'records' : 'ledgers']?.length) return false;
    if (!view.open) view.showModal();
    if (current === 'cases') listTop = $('.po-scroll').scrollTop;
    selected = id;
    go('detail');
    const target = section === 'memo' ? '备忘录' : section === 'ledger' ? '案件台账' : '';
    if (target) $('[data-group="' + target + '"]')?.scrollIntoView({block: 'start'});
    return true;
  }
  function back() {
    if (current === 'edit') {
      const kind = $('[data-page=edit] form').dataset.kind;
      return go(kind === 'rename' ? 'pending' : kind === 'case' ? 'cases' : 'detail');
    }
    if (current === 'detail') {
      go('cases');
      $('.po-scroll').scrollTop = listTop;
      return;
    }
    if (current !== 'cases') return go('cases');
    close();
  }
  function go(page) {
    if (saving) return;
    current = page;
    const subpage = page === 'edit' || page === 'detail';
    $('nav').hidden = subpage;
    $('[data-action=back]').hidden = !subpage;
    for (const el of view.querySelectorAll('[data-page]')) el.hidden = el.dataset.page !== page;
    for (const tab of view.querySelectorAll('[data-tab]')) tab.setAttribute('aria-pressed', String(tab.dataset.tab === page));
    $('#po-title').textContent = page === 'edit' ? names[$('[data-page=edit] form').dataset.kind]
      : page === 'detail' ? '案件详情' : '离线工作台';
    $('.po-scroll').scrollTop = 0;
    paint();
  }

  function paint() {
    const num = model.pending.length;
    view.classList.toggle('po-disconnected', !model.connected);
    update($('#po-status'), !model.ready ? model.error ? '暂时无法读取本机资料' : '正在读取本机资料…' : !model.connected ? '未连接电脑 · 正在自动重连'
      : model.syncing ? '已连接电脑 · 正在同步…' : num ? '已连接电脑 · ' + num + ' 项待同步' : '已连接电脑 · 自动同步');
    update($('#po-count'), num ? String(num) : '');
    $('#po-connection').hidden = !model.ready || model.connected || !num;
    $('#po-warning').hidden = !model.ready || model.installed;
    $('#po-install').hidden = !model.installed;
    const address = $('#po-address');
    const name = model.phoneName;
    address.hidden = !/^\d+\.\d+\.\d+\.\d+$/.test(location.hostname) ||
      !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.local$/i.test(name);
    if (!address.hidden) {
      const url = new URL(location.origin);
      url.hostname = name;
      address.textContent = num ? '当前使用临时 IP 地址。请先在原网络完成待同步内容，再换入口。'
        : '当前使用临时 IP 地址，换网后可能失效。请用电脑名称连接并添加到主屏幕。';
      if (!num) {
        const link = node('a', url.host);
        link.href = url.href;
        link.rel = 'noreferrer noopener';
        link.target = '_blank';
        address.append(' ', link);
      }
    }
    update($('#po-message'), model.error || model.notice || '');
    $('#po-message').classList.toggle('po-error', !!model.error);
    $('[data-action=new-case]').disabled = !model.ready;
    if (current === 'cases') listCases();
    if (current === 'detail') detail();
    if (current === 'pending') queue();
    for (const form of view.querySelectorAll('form')) {
      const c = form.caseId == null ? null : findCase(form.caseId);
      form.querySelector('[type=submit]').disabled = !model.ready || saving || !!c?.archived;
    }
  }
  function render(next) {
    model = next;
    if (!view) mount();
    const n = next.pending.length;
    entry.title = '离线工作台' + (n ? ' · ' + n + ' 项待同步' : next.connected ? '' : ' · 未连接电脑');
    entry.setAttribute('aria-label', entry.title);
    entry.dataset.offline = String(!next.connected);
    entry.lastElementChild.hidden = !n && next.connected;
    update(entry.lastElementChild, n ? n > 99 ? '99+' : String(n) : '离线');
    if (next.standalone && !view.open) {
      const params = new URLSearchParams(location.search);
      if (!openCase(params.get('case_id') || params.get('restore_case_id'))) open(null, location.pathname === '/');
    }
    else if (view.open) paint();
  }

  function reconnected() {
    if (!autoOpened || !view.open || document.hidden || current !== 'cases' || saving ||
        !model.connected || model.pending.length || model.error) return;
    autoOpened = false;
    if (!model.standalone) return close();
    // A slow home document can fall back to this shell again. Try only once
    // per outage, leaving the manual return button available if it does.
    try {
      const key = 'stella.phone.homeRetry';
      if (Date.now() - Number(sessionStorage.getItem(key)) < 60000) return;
      sessionStorage.setItem(key, String(Date.now()));
    } catch { return; }
    location.reload();
  }

  const searchable = text => String(text || '').normalize('NFKC').toLowerCase().replace(/\s/g, '');
  function matchesCase(c, query) {
    const d = c.details;
    const contains = value => searchable(value).includes(query);
    return [c.title, c.case_number, c.client, c.opponent, c.court, d?.case_type, d?.current_stage,
      d?.series_display_name, d?.court_contact, d?.party_contact].some(contains)
      || d?.parties?.some(p => contains(p.name))
      || d?.case_numbers?.some(n => [n.case_no, n.court, n.handler_contact].some(contains));
  }
  function listCases() {
    const query = searchable($('.po-search input').value);
    const matches = !query ? model.cases : model.cases.filter(c => matchesCase(c, query));
    update($('#po-total'), query ? matches.length + ' 个结果' : '本机案件 · ' + matches.length);
    update($('#po-saved'), model.savedAt ? (model.hasDetails ? '详情已更新 ' : '摘要已更新 ') + date(model.savedAt)
      : model.ready && model.connected ? '正在保存案件详情…' : '');
    const list = $('#po-cases');
    $('[data-action=more]').hidden = limit >= matches.length;
    if (!matches.length) {
      update(list, !model.ready ? model.error ? '本机案件暂不可用' : '正在读取案件…' : query ? '未找到相关案件，请换个关键词。'
        : '暂无本机案件。可以先新建案件，或连接电脑后再查看。');
      return;
    }
    if (!list.firstElementChild) list.replaceChildren();
    for (const [index, c] of matches.slice(0, limit).entries()) {
      let row = list.children[index];
      if (!row) {
        row = node('button');
        row.innerHTML = icon('folder') + '<span><strong></strong><small></small></span>' + icon('next');
        list.append(row);
      }
      row.dataset.caseId = c.id;
      update(row.querySelector('strong'), c.title || '未命名案件');
      update(row.querySelector('small'), [c.archived ? '已归档' : typeof c.id === 'string' ? '待同步' : '',
        c.details?.current_stage, c.case_number, c.client || c.court || c.opponent].filter(Boolean).join(' · '));
    }
    while (list.children.length > Math.min(limit, matches.length)) list.lastElementChild.remove();
  }

  let lastDetail;
  function detail() {
    const panel = $('[data-page=detail]');
    const c = findCase(selected);
    if (!c) { lastDetail = null; panel.textContent = '案件信息已更新，请返回列表重新选择。'; return; }
    if (lastDetail === c) return;
    const sameCase = lastDetail?.id === c.id;
    lastDetail = c;
    const d = c.details;
    const card = node('div', null, 'po-card');
    card.append(node('h2', c.title || '未命名案件'));
    const status = [d?.case_type, d?.current_stage, c.archived ? '已归档 · 仅供查看' : '',
      typeof c.id === 'string' ? '待同步' : model.savedAt ? '缓存于 ' + date(model.savedAt) : ''].filter(Boolean);
    if (status.length) card.append(node('p', status.join(' · '), 'po-meta'));
    if (!c.archived) {
      const buttons = node('div', null, 'po-collect');
      buttons.innerHTML = `<button data-action="case_note">${icon('note')}追加记录</button><button class="po-primary" data-action="todo">${icon('plus')}添加待办</button>`;
      card.append(buttons);
    }
    if (!d) {
      card.append(fields([['案号', c.case_number], ['委托人', c.client], ['对方当事人', c.opponent],
        ['法院或仲裁机构', c.court], ['案件记录', c.notes], ['待办', c.todos?.join('\n')]]));
      if (typeof c.id !== 'string') card.append(node('p', '本机仅有摘要，连接电脑后自动补齐详情。', 'po-help'));
      panel.replaceChildren(card);
      return;
    }
    const jumps = node('div', null, 'po-jumps');
    const parts = [];
    function group(label, items, renderRow) {
      if (!items?.length) return;
      const section = node('section', null, 'po-card po-section');
      const heading = node('h3', label);
      heading.tabIndex = -1;
      if (items.length > 1) heading.append(node('small', String(items.length)));
      section.append(heading);
      const jump = node('button', label);
      jump.onclick = () => {
        heading.focus({preventScroll: true});
        section.scrollIntoView({block: 'start'});
      };
      jumps.append(jump);
      const more = node('button', '', 'po-more');
      let shown = 0;
      function appendBatch(count) {
        more.remove();
        section.dataset.limit = shown + count;
        const end = Math.min(shown + count, items.length);
        for (; shown < end; shown++) {
          const row = node('div', null, 'po-detail-row');
          renderRow(row, items[shown]);
          section.append(row);
        }
        if (shown < items.length) {
          more.textContent = '显示更多' + label + '（剩余 ' + (items.length - shown) + '）';
          section.append(more);
        }
      }
      section.dataset.group = label;
      const previous = sameCase ? panel.querySelector('[data-group="' + label + '"]') : null;
      appendBatch(Number(previous?.dataset.limit) || 10);
      more.onclick = () => appendBatch(10);
      parts.push(section);
    }
    const when = value => String(value || '').replace(/^(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d).*/, '$1 $2');
    const join = (...parts) => parts.filter(Boolean).join(' · ');
    function heading(row, title, subtitle, text) {
      if (title) row.append(node('strong', title));
      if (subtitle) row.append(node('small', subtitle));
      if (text) row.append(node('p', text));
    }
    const linkCase = (row, item) => {
      const link = node('button', item.title || '未命名案件', 'po-case-link');
      link.dataset.caseId = item.id;
      row.append(link);
      heading(row, '', join(item.details?.current_stage, item.case_number, item.archived && '已归档'));
    };
    if (d.parent_series_id) group('所属系列', [findCase(d.parent_series_id)].filter(Boolean), linkCase);
    group('办理程序', d.case_numbers, (row, n) => {
      heading(row, join(n.number_type, n.case_no), n.court, n.handler_contact);
      row.append(fields([['一审立案', when(n.first_filing_at)], ['一审裁判送达', when(n.first_judgment_served_at)],
        ['二审立案', when(n.second_filing_at)], ['二审裁判生效', when(n.second_judgment_effective_at)]]));
    });
    group('当事人', d.parties, (row, p) => heading(row, p.name, join(p.party_group === 'client' ? '委托人' : '其他当事人', p.role)));
    group('联系方式', [['法院联系', d.court_contact], ['当事人联系', d.party_contact]].filter(r => r[1]),
      (row, [label, text]) => heading(row, label, '', text));
    group('案情', [['案件焦点', d.case_focus], ['案件备注', d.memo]].filter(r => r[1]),
      (row, [label, text]) => heading(row, label, '', text));
    const entry = (row, r) => heading(row, r.title, join(r.pending && '待同步', when(r.happened_at)), r.content);
    group('备忘录', d.records, entry);
    group('案件台账', d.ledgers, entry);
    group('待办', d.todos, (row, r) => {
      const done = r.status === 'completed';
      const repeat = {weekly: '每星期', semimonthly: '每半个月', monthly: '每月',
        bimonthly: '每两个月', quarterly: '每三个月', semiannual: '每半年'}[r.recurrence];
      heading(row, r.todo_title, join(r.pending ? '待同步' : done ? '已完成' : '未完成', when(r.remind_at), repeat), r.notes);
      if (done && r.completed_at) row.append(node('small', '完成于 ' + when(r.completed_at)));
    });
    const contacts = r => fields([['法院联系', r.court_contact], ['当事人联系', r.party_contact], ['备注', r.notes]]);
    group('开庭', d.hearings, (row, r) => {
      heading(row, join(when(r.hearing_at), r.reminder_type), join(r.case_no, r.court), r.location);
      row.append(contacts(r));
    });
    group('保全', d.preservations, (row, r) => {
      heading(row, r.preservation_type, r.renewal_court, r.asset_content);
      row.append(fields([['起始日', when(r.start_at)], ['到期日', when(r.deadline_at)],
        ['期限', r.period_years && r.period_years + ' 年'], ['备注', r.notes]]));
    });
    group('上诉或异议期', d.appeals, (row, r) => {
      heading(row, join(r.appeal_type, r.reminder_status), join(r.case_no, r.court));
      row.append(fields([['起算日', r.reminder_status !== '待核送达日' && when(r.start_at)],
        ['期限', !r.reminder_status && r.period_days && r.period_days + ' 天'],
        ['截止日', !r.reminder_status && when(r.deadline_at)]]), contacts(r));
    });
    if (d.case_kind === 'series') group('子案', model.cases.filter(item => item.details?.parent_series_id === c.id), linkCase);
    const mode = value => value === 'replace' ? '（替换）' : value === 'supplement' ? '（补充）' : '';
    group('系列案情', [['共同事实', d.common_facts], ['共同合同条款', d.common_contract_terms], ['系列备注', d.series_memo],
      ['个案事实' + mode(d.facts_mode), d.facts_difference], ['合同条款' + mode(d.contract_mode), d.contract_difference],
      ['其他差异', d.other_differences]].filter(r => r[1]), (row, [label, text]) => heading(row, label, '', text));
    group('诉请', d.claims, (row, r) => {
      heading(row, r.claim_text, r.amount_text && join(r.amount_text, r.currency));
      row.append(fields([['计算依据', r.calculation_basis], ['法律依据', r.legal_basis], ['备注', r.notes]]));
    });
    group('案件节点', d.milestones, (row, r) => heading(row, r.title, join(when(r.happened_at), r.milestone_type,
      ({planned: '计划中', completed: '已完成', cancelled: '已取消'})[r.milestone_status]), r.notes));
    group('案件时间', [['创建', d.created_at], ['更新', d.updated_at]].filter(r => r[1]),
      (row, [label, time]) => heading(row, label, when(time)));
    panel.replaceChildren(card, ...(parts.length > 1 ? [jumps] : []), ...parts);
  }

  function fields(rows) {
    const dl = node('dl');
    for (const [label, text] of rows) {
      if (text) dl.append(node('dt', label), node('dd', text));
    }
    return dl;
  }

  function input(form, name, label, required, max, multiline = false) {
    const wrap = node('label', label + (required ? '' : '（选填）'));
    const el = node(multiline ? 'textarea' : 'input');
    el.name = name;
    el.required = required;
    el.maxLength = max;
    if (multiline) el.rows = name === 'content' ? 9 : 4;
    wrap.append(el);
    form.append(wrap);
    return el;
  }
  function makeForm(kind) {
    const form = node('form', null, 'po-card');
    form.dataset.kind = kind;
    form.autocomplete = 'off';
    form.noValidate = true;
    if (kind === 'rename') input(form, 'title', '案件名称', true, 500);
    else if (kind === 'case') {
      input(form, 'title', '案件名称', true, 500);
      for (const key of ['case_number', 'client', 'opponent', 'court']) input(form, key, labels[key], false, 500);
      input(form, 'notes', '案件记录', false, 30000, true);
    } else if (kind === 'case_note') input(form, 'notes', '记录内容', true, 30000, true);
    else if (kind === 'todo') {
      input(form, 'title', '待办事项', true, 500);
      const due = input(form, 'due_date', '截止日期', false, 10);
      due.inputMode = 'numeric';
      due.placeholder = '年-月-日';
      due.oninput = () => {
        const digits = due.value.replace(/\D/g, '').slice(0, 8);
        due.value = [digits.slice(0, 4), digits.slice(4, 6), digits.slice(6)].filter(Boolean).join('-');
      };
      const shortcuts = node('div', null, 'po-dates');
      for (const [i, text] of ['今天', '明天', '后天'].entries()) {
        const button = node('button', text);
        button.type = 'button';
        button.onclick = () => {
          const d = new Date();
          d.setDate(d.getDate() + i);
          due.value = [d.getFullYear(), String(d.getMonth()+1).padStart(2, '0'), String(d.getDate()).padStart(2, '0')].join('-');
        };
        shortcuts.append(button);
      }
      form.append(shortcuts);
      input(form, 'notes', '补充说明', false, 30000, true);
    } else if (kind === 'article') {
      input(form, 'title', '标题', false, 200);
      input(form, 'content', '正文', true, 200000, true).placeholder = '粘贴或输入正文';
    } else input(form, 'url', '网页链接', true, 4096).inputMode = 'url';
    const submit = node('button', kind === 'rename' ? '保存并重试' : '保存并自动同步', 'po-primary');
    submit.type = 'submit';
    const error = node('p', '', 'po-error');
    error.setAttribute('role', 'alert');
    form.append(error, submit);
    return form;
  }
  function edit(kind, id) {
    if (saving || !model.ready) return;
    const form = makeForm(kind);
    if (kind === 'rename') {
      const item = model.pending.find(x => x.id === id);
      if (!item) return;
      form.itemId = id;
      form.elements.namedItem('title').value = item.data.title;
      form.prepend(node('p', item.error, 'po-help'));
    } else if (kind !== 'case') {
      const c = findCase(selected);
      if (!c || c.archived) return;
      form.caseId = c.id;
      form.prepend(node('strong', c.title));
    }
    $('[data-page=edit]').replaceChildren(form);
    go('edit');
  }
  function collect(kind) {
    for (const el of view.querySelectorAll('#po-collect-form form')) el.hidden = el.dataset.kind !== kind;
    for (const el of view.querySelectorAll('[data-page=collect] [data-action]')) el.setAttribute('aria-pressed', String(el.dataset.action === kind));
  }

  async function save(event) {
    event.preventDefault();
    if (!model.ready || saving) return;
    const form = event.target;
    const kind = form.dataset.kind;
    const feedback = form.querySelector('[role=alert]');
    const data = {};
    for (const field of form.querySelectorAll('input,textarea')) {
      const value = field.value.trim();
      if (field.required && !value) {
        feedback.textContent = '请填写' + field.closest('label').firstChild.textContent;
        field.focus();
        return;
      }
      if (value) data[field.name] = value;
    }
    if (kind === 'case' && data.client && data.client === data.opponent) {
      feedback.textContent = '委托人与对方当事人相同，请核对。';
      form.elements.opponent.focus();
      return;
    }
    if (data.due_date) {
      const d = new Date(data.due_date + 'T00:00:00Z');
      if (isNaN(+d) || d.toISOString().slice(0,10) !== data.due_date) {
        feedback.textContent = '请填写有效的截止日期，例如 2027-01-15。';
        form.elements.due_date.focus();
        return;
      }
    }
    if (kind === 'link' && !/^https?:\/\/[^\s]+$/i.test(data.url)) {
      feedback.textContent = '请粘贴以 https:// 或 http:// 开头的完整网址。';
      form.elements.url.focus();
      return;
    }
    if (form.caseId != null) data.case_id = form.caseId;
    const submit = form.querySelector('[type=submit]');
    submit.disabled = saving = true;
    for (const field of form.querySelectorAll('input,textarea')) field.readOnly = true;
    feedback.textContent = '';
    try {
      if (kind === 'rename') await window.StellaOffline.rename(form.itemId, data.title);
      else await window.StellaOffline.add(kind, data);
    } catch (error) {
      feedback.textContent = error.message;
      return;
    } finally {
      submit.disabled = saving = false;
      for (const field of form.querySelectorAll('input,textarea')) field.readOnly = false;
    }
    form.reset();
    if (kind === 'case') {
      $('.po-search input').value = '';
      limit = 40;
      go('cases');
    } else if (form.caseId != null) go(findCase(form.caseId) ? 'detail' : 'cases');
    else go('pending');
  }

  function preview(row, data) {
    const panel = row.querySelector('.po-preview');
    if (!row.open || !data) { panel.replaceChildren(); return; }
    const title = data.case_id == null ? '' : String(findCase(data.case_id)?.title || data.case_id);
    // A pending case can be renamed while its child preview remains expanded.
    if (panel.firstElementChild && panel.caseTitle === title) return;
    panel.caseTitle = title;
    const rows = Object.entries(labels).map(([key, label]) => [label, data[key]]);
    if (title) rows.unshift(['所属案件', title]);
    panel.replaceChildren(fields(rows));
  }

  function queue() {
    const list = $('#po-queue');
    const items = model.pending;
    $('[data-action=retry]').disabled = !items.length || model.syncing;
    if (!items.length) {
      update(list, model.ready ? '暂无待同步内容' : model.error ? '待同步内容暂不可用' : '正在读取…');
      return;
    }
    if (!list.firstElementChild) list.replaceChildren();
    const previous = new Map([...list.children].map(row => [row.dataset.id, row]));
    for (const item of items) {
      const data = item.data;
      let row = previous.get(item.id);
      if (!row) {
        row = node('details', null, 'po-card');
        row.dataset.id = item.id;
        row.innerHTML = `<summary><small></small><strong></strong><span class="po-error"></span></summary>
          <div class="po-preview"></div><p class="po-error" role="alert"></p><button data-action="rename" hidden>修改案件名并重试</button> <button class="po-remove" data-action="remove">删除此项</button>
          <div class="po-confirm" hidden><p>删除后无法恢复。新案件要先处理关联的待办和记录。</p>
          <div class="po-collect"><button data-action="cancel">取消</button><button class="po-remove" data-action="delete">确认删除</button></div></div>`;
        row.ontoggle = () => {
          preview(row, model.pending.find(x => x.id === row.dataset.id)?.data);
          row.querySelector('.po-confirm').hidden = true;
          row.querySelector('[data-action=remove]').hidden = false;
        };
        list.append(row);
      }
      update(row.querySelector('small'), names[item.kind] + ' · ' + date(item.createdAt));
      update(row.querySelector('strong'), data.title || data.url || data.notes?.slice(0,100) || data.content?.slice(0,100) || names[item.kind]);
      update(row.querySelector('.po-error'), item.error || '');
      if (row.open) preview(row, data);
      const rename = row.querySelector('[data-action=rename]');
      rename.hidden = item.kind !== 'case' || !item.error || item.renameable === false;
      rename.disabled = row.querySelector('[data-action=delete]').disabled = !!model.syncing;
      previous.delete(item.id);
    }
    for (const row of previous.values()) row.remove();
  }

  async function handleClick(event) {
    const button = event.target.closest('button');
    if (!button || button.disabled || saving) return;
    const {action, tab, caseId} = button.dataset;
    if (tab) return go(tab);
    if (caseId != null) return openCase(caseId);
    if (action === 'close') return close();
    if (action === 'online') return location.replace('/');
    if (action === 'back') return back();
    if (action === 'more') { limit += 40; return listCases(); }
    if (action === 'new-case') return edit('case');
    if (action === 'todo' || action === 'case_note') return edit(action);
    if (action === 'link' || action === 'article') return collect(action);
    const row = button.closest('details');
    if (action === 'rename') return edit('rename', row.dataset.id);
    if (action === 'remove' || action === 'cancel') {
      row.querySelector('[role=alert]').textContent = '';
      row.querySelector('.po-confirm').hidden = action !== 'remove';
      row.querySelector('[data-action=remove]').hidden = action === 'remove';
      return;
    }
    if (action === 'delete' || action === 'retry') {
      button.disabled = true;
      try {
        if (action === 'delete') await window.StellaOffline.remove(row.dataset.id);
        else await window.StellaOffline.retry();
      } catch (error) {
        const warning = row?.querySelector('[role=alert]') || $('#po-message');
        warning.textContent = error.message;
        warning.classList.add('po-error');
      } finally {
        button.disabled = false;
        queue();
      }
    }
  }
  window.StellaOfflineView = {render, open, openCase, openOfflineCase, close, reconnected, isOpen: () => !!view?.open};
})();
