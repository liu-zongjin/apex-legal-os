// 只呈现已接收的摘要。短信和法院记录按来源保留独立身份，案号只用来定位案件。
const caseHomeFeed = {
  sms: [], court: [], readings: [], readingsComplete: false, errors: [], loadedAt: 0, sequence: 0,
};

function caseHomeMail() {
  if (state.offlineMode || !window.frameElement) return [];
  return window.parent.caseHomeMailReminders?.() || [];
}

function caseHomeMailRef(item) {
  const { account, cache_scope, uid } = item.target;
  return `mail-${account}-${cache_scope}-${uid}`;
}

function caseHomeDeliveryTime(value) {
  return parseDateLoose(value)?.getTime() ?? Date.parse(value);
}

function caseHomeRecordTime(kind, value) {
  // 阅卷缓存写入带 UTC 偏移的同步时刻，不能当作本地申请时间。无时区的时间按原文显示。
  const zoned = /[T ]\d{2}:\d{2}.*(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) && parseDateLoose(value);
  const label = zoned && Number.isFinite(zoned.getTime())
    ? fmt(new Date(zoned.getTime() - zoned.getTimezoneOffset() * 60000).toISOString()) : fmt(value);
  return kind === 'readings' && label ? '缓存同步于 ' + label : label;
}

function caseHomeDeliveryRows() {
  if (state.offlineMode) return [];
  const rows = [];
  for (const row of caseHomeFeed.sms) {
    const timeChange = row.original_hearing_at && row.replacement_hearing_at;
    const pending = ['suggested', 'pending'].includes(row.workflow_status);
    const title = timeChange ? '开庭时间变更' : row.category || row.institution || '司法短信';
    const label = row.matched_case_id && row.case_title || row.institution || '';
    const info = timeChange ? `${fmt(row.original_hearing_at)} → ${fmt(row.replacement_hearing_at)}` : label;
    rows.push({
      ref: `sms-${row.id}`, kind: 'sms', title, subtitle: [info, '司法短信'].filter(Boolean).join(' · '),
      date: row.received_at, pending, icon: /庭|听证/.test(title) ? 'cal' : 'doc', raw: row,
      action: pending ? (timeChange ? '核对改期' : '核对短信') : '查看短信',
    });
  }
  for (const row of caseHomeFeed.court) {
    const delivery = row.kind === 'delivery';
    const todo = row.kind === 'todo';
    const status = delivery && row.delivery_status === '1' ? '待签收'
      : delivery && row.delivery_status === '2' ? '已签收' : '';
    const attachments = row.attachments?.length || 0;
    const archived = attachments && Number(row.case_archive_count) >= attachments;
    const pending = !!row.unread || status === '待签收';
    const badge = todo ? '待办' : delivery ? '电子送达' : '消息';
    rows.push({
      ref: `court-${row.id}`, kind: row.kind, badge, title: row.title || badge,
      subtitle: [row.case_number || row.linked_case_title || row.case_name || row.court_name,
        '一张网', status || (attachments ? `${attachments} 份附件` : '')].filter(Boolean).join(' · '),
      date: row.published_at || row.stored_at || row.updated_at, pending, icon: attachments ? 'clip' : 'doc', raw: row,
      action: (!pending && archived) ? '已归档' : delivery ? '查看送达' : '查看消息',
      done: !pending && !!archived,
    });
  }
  for (const row of caseHomeMail()) {
    rows.push({
      ref: caseHomeMailRef(row), kind: 'mail', title: row.title, date: row.due_at,
      subtitle: [row.summary, '邮箱'].filter(Boolean).join(' · '), pending: true,
      action: '查看邮件', icon: 'doc', raw: row,
    });
  }
  return rows.sort((a, b) => (caseHomeDeliveryTime(b.date) || 0) - (caseHomeDeliveryTime(a.date) || 0));
}

function caseHomeInboxRows() {
  return caseHomeDeliveryRows().filter(item => item.kind !== 'todo');
}

function caseHomeNetRows() {
  if (state.offlineMode) return [];
  const todos = caseHomeDeliveryRows().filter(item => item.kind === 'todo');
  const readings = caseHomeFeed.readings.map(row => ({
    kind: 'readings', ref: `reading-${row.id}`, title: `阅卷申请 · ${row.status_label || '状态未注明'}`,
    subtitle: row.linked_case_title || row.case_number || row.court_name, badge: '阅卷',
    raw: row, date: row.updated_at,
  }));
  // 有两类信息时各保留一行，避免大量同类记录挤掉另一个入口。
  return todos.length && readings.length ? [todos[0], readings[0]] : [...todos, ...readings].slice(0, 2);
}

function caseHomeSMSNumbers(row) {
  try {
    const list = JSON.parse(row.case_numbers_json || '[]');
    return Array.isArray(list) ? list : [];
  } catch (_) {
    return [];
  }
}

function caseHomeCourtNumber(value) {
  return String(value || '').normalize('NFKC').replace(/\s+/g, '');
}

function caseHomeDeliverySignals(snapshot = state.offlineSnapshot) {
  const signals = new Map();
  const byNumber = new Map();
  const active = snapshot?.cases?.active || [];
  for (const item of active.flatMap(c => [c, ...(c.series_children || [])])) {
    if (item.case_kind === 'series') continue;
    for (const n of item.case_numbers || []) {
      const key = caseHomeCourtNumber(n.case_no);
      if (!key) continue;
      // 案号存在多个本地归属时不靠猜测分配信号。
      const id = String(item.id);
      byNumber.set(key, byNumber.has(key) && byNumber.get(key) !== id ? '' : id);
    }
  }
  for (const item of caseHomeInboxRows()) {
    const row = item.raw;
    const numbers = item.kind === 'sms' ? caseHomeSMSNumbers(row)
      : item.kind === 'mail' ? row.judicial.case_numbers : [row.case_number];
    const exact = numbers?.length === 1 && byNumber.get(caseHomeCourtNumber(numbers[0]));
    const id = row.matched_case_id || row.linked_case_id || exact;
    const time = caseHomeDeliveryTime(item.date);
    if (!id || !Number.isFinite(time)) continue;
    if (!signals.has(String(id))) signals.set(String(id), []);
    signals.get(String(id)).push(time);
  }
  return signals;
}

function caseHomeReschedule(event) {
  if (state.offlineMode || event.item_type !== 'hearing' || !event.case_no || !event.due_at) return null;
  const changes = caseHomeFeed.sms.filter(row => {
    if (!row.original_hearing_at || !row.replacement_hearing_at || fmt(row.original_hearing_at) !== fmt(event.due_at)) return false;
    if (!['pending', 'suggested'].includes(row.workflow_status)) return false;
    const id = row.matched_case_id || row.suggested_case_id;
    if (id && Number(id) !== Number(event.case_id)) return false;
    const numbers = caseHomeSMSNumbers(row);
    return numbers.length === 1 && caseHomeCourtNumber(numbers[0]) === caseHomeCourtNumber(event.case_no);
  });
  return changes.length === 1 ? { action: 'deliveryShow', ref: `sms-${changes[0].id}` } : null;
}

async function caseHomeLoadDeliveries(force = false) {
  if (!state.offlineMode && !force && Date.now() - caseHomeFeed.loadedAt < 30000) return;
  const sequence = ++caseHomeFeed.sequence;
  if (state.offlineMode) {
    Object.assign(caseHomeFeed, { sms: [], court: [], readings: [], readingsComplete: false, errors: [], loadedAt: 0 });
    if (activeTab === 'home') caseHomeRefreshFeeds();
    return;
  }
  // 不回退到未分账号的全局离线记录。一个来源失败时仍保留其他来源的最新结果。
  const sources = [
    ['sms', '司法短信', `${JM_API}?home=true&page_size=60`],
    ['court', '一张网', `${CO_API}/records?home=true&page_size=60`],
    ['readings', '阅卷', `${CO_API}/readings?cache_only=true&page_size=10`],
  ];
  const results = await Promise.allSettled(sources.map(([, , url]) => api(url, { bypassOffline: true })));
  if (sequence !== caseHomeFeed.sequence) return;
  caseHomeFeed.errors = [];
  results.forEach((result, i) => {
    const [key, name] = sources[i];
    const data = result.status === 'fulfilled' ? result.value : null;
    caseHomeFeed[key] = Array.isArray(data?.items) ? data.items : [];
    if (key === 'readings') caseHomeFeed.readingsComplete = Array.isArray(data?.items)
      && (data.total == null ? data.items.length < 10 : data.total <= data.items.length);
    if (!Array.isArray(data?.items)) caseHomeFeed.errors.push(name);
    if (key === 'sms' && data?.categories) state.judicialMessages.categories = data.categories;
  });
  caseHomeFeed.loadedAt = Date.now();
  if (activeTab === 'home') caseHomeRefreshFeeds();
}

window.addEventListener('message', event => {
  if (event.source !== window.parent || event.origin !== location.origin) return;
  if (event.data?.type === 'apex:case-mail-updated' && event.data.version === 1 && activeTab === 'home') {
    caseHomeRefreshFeeds();
  }
});

function caseHomeFeedEmpty(names, empty) {
  const failed = caseHomeFeed.errors.filter(name => names.includes(name));
  const label = state.offlineMode ? '联网后查看' : !caseHomeFeed.loadedAt ? '正在读取…'
    : failed.length ? `${failed.join('、')}读取失败，请刷新` : empty;
  const retry = failed.length && !state.offlineMode ? caseHomeBtn('重试','retryFeeds','','ghost') : '';
  return `<div class="feed"><small>${esc(label)}</small>${retry}</div>`;
}

function caseHomeDeliveryHtml() {
  const entries = caseHomeInboxRows();
  const count = entries.filter(row => row.pending).length;
  const badge = count ? `<span class="chip" title="近期收件中待核对的记录">待核对 ${count}</span>` : '';
  const feeds = entries.slice(0, 3).map(item => {
    const tone = item.icon === 'cal' ? '' : item.icon === 'clip' || item.kind === 'mail' ? 'blue' : 'green';
    const name = `${item.title} · ${item.subtitle}`;
    const action = caseHomeBtn((item.done ? caseHomeIcon('check', 14) : '') + item.action,
      'deliveryShow', item.ref, item.done ? 'chip good end' : 'action end', `${item.action} · ${name}`);
    return `<div class="feed"><div class="symbol ${tone}">${caseHomeIcon(item.icon, 19)}</div>
      <div class="des" title="${esc(name)}"><b>${esc(item.title)}</b><small>${esc(item.subtitle)}</small></div>${action}</div>`;
  }).join('');
  return `<div class="head"><div class="fl"><h2>收件与送达</h2>${badge}</div>
    ${caseHomeBtn('查看全部' + caseHomeIcon('right', 13), 'deliveryAll', '', 'ghost')}</div>
    <div class="home-stream">${feeds || caseHomeFeedEmpty(['司法短信', '一张网'], '暂无收件与送达')}</div>`;
}

function caseHomeOnlineHtml() {
  const links = [['folder', '我的案件', 'cases'], ['cal', '立案预约', 'layy'], ['book', '在线阅卷', 'readings']];
  const feeds = caseHomeNetRows().map(item => caseHomeBtn(
    `<span class="stamp ${item.kind === 'readings' ? 'ok' : ''}">${item.badge}</span>
     <span class="des"><b>${esc(item.title)}</b><small>${esc(item.subtitle)}</small></span>
     <span class="end dimicon">${caseHomeIcon('right', 14)}</span>`,
    'netShow', item.ref, 'feed', `${item.title} · ${item.subtitle}`)).join('');
  return `<div class="head"><div class="fl">
    ${caseHomeBtn('一张网' + caseHomeIcon('jump', 14), 'netKind', '', 'nm')}</div>
    ${caseHomeBtn(caseHomeIcon('file', 16) + '自动化立案', 'filing', '', 'filing')}</div>
    <div class="shortcuts">${links.map(([icon, label, kind]) => caseHomeBtn(caseHomeIcon(icon, 15) + label, 'netKind', kind)).join('')}</div>
    <div class="home-stream">${feeds}${!feeds || caseHomeFeed.errors.some(name => name === '一张网' || name === '阅卷')
      ? caseHomeFeedEmpty(['一张网', '阅卷'], '暂无待办或阅卷记录') : ''}</div>`;
}

function caseHomeCourtLink(kind, query, label = '在一张网查看') {
  return caseHomeBtn(esc(label) + caseHomeIcon('jump', 13), 'netOpen', JSON.stringify([kind, query || '']), 'fullnet');
}

const HOME_RECORD_KINDS = {
  sms:['司法短信','chat'], mail:['邮箱','mail'], message:['消息','bell'], delivery:['电子送达','doc'],
  readings:['阅卷','book'], hearings:['开庭','cal'], layy:['立案预约','cal'], todo:['待办','check']
};
function caseHomeRecordRow({ kind, title, subtitle, date, pending, ref, source, search = '' }, court = false) {
  const [badge, icon] = Object.hasOwn(HOME_RECORD_KINDS,kind) ? HOME_RECORD_KINDS[kind] : ['一张网','doc'];
  const group = court || kind === 'sms' || kind === 'mail' ? kind : 'court';
  const time = caseHomeRecordTime(kind, date);
  return `<button type="button" class="hp-row" data-act="${court ? 'netOpen' : 'deliveryShow'}" data-ref="${esc(ref)}"
    data-group="${esc(group)}" data-search="${esc(search)}" ${pending ? 'data-pending="1"' : ''}>
    <span class="hp-symbol" data-kind="${esc(kind)}">${caseHomeIcon(icon,18)}</span>
    <span class="hp-text"><b>${esc(title || badge)}</b><small><span>${esc(source || badge)}</span>${subtitle ? '　'+esc(subtitle) : ''}</small></span>
    <time>${esc(time)}</time>${caseHomeIcon('right',14)}</button>`;
}
function caseHomeFilter(key, label, count, icon) {
  return `<button type="button" data-filter="${esc(key)}" aria-pressed="${key === 'all'}">${icon ? caseHomeIcon(icon,17) : ''}${esc(label)}<small>${count}</small></button>`;
}
function caseHomeRecordList(list, empty) {
  return `<div class="hp-list">${list}<div class="hp-empty" ${list ? 'hidden' : ''}>${list ? '没有匹配的记录' : esc(empty)}</div></div>`;
}

async function caseHomeOpenCourt(item, caseNumber) {
  const number = caseHomeCourtNumber(caseNumber);
  let readings = caseHomeFeed.readings;
  let note = state.offlineMode ? '联网后可查看阅卷记录' : '';
  if (number && !state.offlineMode && !caseHomeFeed.readingsComplete) {
    // Query the local account cache by procedure before pagination. A slow
    // response must not reopen a closed panel or replace a new selection.
    const panel = caseHomePanel('一张网 · 本案', '<div class="hp-empty" role="status">正在读取本机记录…</div>', {icon:'folder'});
    const loading = panel.querySelector('.hp-empty');
    try {
      const result = await api(`${CO_API}/readings?cache_only=true&page_size=100&case_no=${encodeURIComponent(number)}`, {bypassOffline:true});
      if (!Array.isArray(result?.items)) throw new Error('阅卷缓存不可用');
      readings = result.items;
    } catch {
      readings = [];
      note = '阅卷缓存读取失败，请重新打开本案重试';
    }
    if (!panel.open || !loading.isConnected) return;
  }
  const related = row => !number || number === caseHomeCourtNumber(row.case_number);
  const co = item.court_online || {};
  const rows = [
    ...(co.records || []).filter(related).map(row => [row.kind, row.title, row.case_number || row.case_name, row.published_at || row.stored_at || row.updated_at, row.content]),
    ...(co.hearings || []).filter(related).map(row => ['hearings', row.hearing_type || '开庭', row.case_number, row.hearing_at, row.court_name]),
    ...readings.filter(row => related(row) && (row.linked_case_id
      ? Number(row.linked_case_id) === Number(item.id) : !!number)).map(row => ['readings', row.status_label, row.case_number, row.updated_at]),
    ...(co.layy || []).filter(related).map(row => ['layy', courtLayyReviewStatusText(row), row.case_name || row.cause, row.update_date, row.cause]),
  ];
  rows.sort((a,b) => (caseHomeDeliveryTime(b[3]) || 0) - (caseHomeDeliveryTime(a[3]) || 0));
  const fromCourt = (co.cases || []).find(related);
  const court = fromCourt?.court_name || item.case_numbers?.find(n => number && caseHomeCourtNumber(n.case_no) === number)?.court;
  const query = fromCourt?.case_number || caseNumber || item.title;
  const records = rows.map(([kind,title,q,date,summary]) => caseHomeRecordRow({
    kind,title,date,subtitle:summary && summary !== title ? String(summary).slice(0,140) : '',
    ref:JSON.stringify([kind,q || query])
  },true)).join('');
  const filters = [...new Set(rows.map(r => r[0]))];
  const tabs = filters.length > 1 ? caseHomeFilter('all','全部',rows.length) + filters.map(kind =>
    caseHomeFilter(kind, HOME_RECORD_KINDS[kind]?.[0] || '其他', rows.filter(r => r[0] === kind).length)).join('') : '本案记录';
  const field = (name,value) => `<div class="hp-field"><small>${name}</small>
    <div>${esc(value || '未登记')}${caseHomeCopyBtn(value,name)}<small role="status"></small></div></div>`;
  const dlg = caseHomePanel('一张网 · 本案', `<aside class="hp-rail">
    <h3>${esc(item.title)}</h3>${field('案号',caseNumber)}${field('受理法院',court)}
    ${caseHomeCourtLink('cases',query)}${note ? `<small role="status">${note}</small>` : ''}</aside>
    <section class="hp-main"><div class="hp-tools">${tabs}</div>
      ${caseHomeRecordList(records, '近期记录中未找到该案号，可在一张网查看')}</section>`, {
    layout:'court', icon:'folder', subtitle:`本机近期记录 · ${rows.length} 条`, search:'搜索记录或日期'
  });
  caseHomeFilterPanel(dlg);
}

function caseHomeMailSource(row) {
  return ({qq_mail:'QQ 邮箱',qq_exmail:'腾讯企业邮箱',netease_exmail:'网易企业邮箱'})[row.target.account] || '邮箱';
}
function caseHomeAllDeliveries(restore) {
  const rows = caseHomeInboxRows();
  const list = rows.map(item => {
    const row = item.raw;
    const mail = item.kind === 'mail', sms = item.kind === 'sms';
    const numbers = mail ? row.judicial?.case_numbers : sms ? caseHomeSMSNumbers(row) : [row.case_number];
    const subtitle = mail ? row.summary || ''
      : sms ? item.subtitle.replace(/( · )?司法短信$/, '') : item.subtitle.replace(/( · )?一张网/, '');
    return caseHomeRecordRow({...item,subtitle,source:mail ? caseHomeMailSource(row) : '',search:[...(numbers || []),row.institution,row.court_name].filter(Boolean).join(' ')});
  }).join('');
  const errors = caseHomeFeed.errors.filter(name => name !== '阅卷');
  const notice = errors.length ? `${errors.join('、')}读取失败，请刷新` : '近期司法短信、一张网送达与消息、未读司法邮件';
  const count = kind => rows.filter(r => r.kind === kind).length;
  const dlg = caseHomePanel('收件与送达', `<aside class="hp-rail">
    <div class="hp-filters">
      ${caseHomeFilter('all','全部收件',rows.length,'inbox')}
      ${caseHomeFilter('pending','待核对',rows.filter(r=>r.pending).length,'bell')}
      ${caseHomeFilter('sms','司法短信',count('sms'),'chat')}
      ${caseHomeFilter('court','一张网',rows.length-count('sms')-count('mail'),'folder')}
      ${caseHomeFilter('mail','邮箱',count('mail'),'mail')}
    </div>
    <div class="hp-links"><small>快速打开</small>
      ${caseHomeBtn('司法短信'+caseHomeIcon('right',13),'deliverySMSList')}
      ${caseHomeCourtLink('delivery','','电子送达')}${caseHomeCourtLink('message','','消息')}</div>
    </aside>
    <section class="hp-main"><div class="hp-tools">收件记录<span class="hp-count" role="status"></span><small>按时间倒序</small></div>
      ${caseHomeRecordList(list,state.offlineMode?'联网后查看':'暂无收件记录')}</section>`,
    {layout:'inbox',icon:'inbox',subtitle:notice,search:'搜索标题、案号或来源'});
  caseHomeFilterPanel(dlg, restore);
}

function caseHomeInboxPosition(dlg, ref) {
  return {
    query: dlg.querySelector('input').value, filter: dlg.querySelector('[aria-pressed=true]').dataset.filter,
    top: dlg.querySelector('.hp-list').scrollTop, bodyTop: dlg.querySelector('.hp-body').scrollTop, ref,
  };
}

async function caseHomeRefreshSMS() {
  // Confirming or ignoring a message can change which rows belong in the current filter.
  await caseHomeLoadDeliveries(true);
  const dlg = document.querySelector('#caseHomePanel.hp-inbox[open]');
  if (!dlg) return;
  const input = dlg.querySelector('input');
  const searching = document.activeElement === input;
  const position = caseHomeInboxPosition(dlg, document.activeElement?.dataset.ref);
  caseHomeAllDeliveries(position);
  if (searching) {
    const next = dlg.querySelector('input');
    next.focus({preventScroll:true});
    next.setSelectionRange(input.selectionStart, input.selectionEnd);
  }
}

function caseHomeOpenSMS(id, back, button) {
  if (back) return openJudicialMessage(id, {back, button});
  caseHomeClosePanel();
  return openHomeReminderItem('judicialMessages', id);
}

function caseHomeShowDelivery(item, back, button) {
  if (!item) return toast('记录已更新，请重新选择');
  const row = item.raw;
  if (item.kind === 'sms') {
    if (item.pending && row.original_hearing_at && row.replacement_hearing_at) {
      const context = [row.institution, ...caseHomeSMSNumbers(row)].filter(Boolean).join(' · ');
      return caseHomePanel('核对改期', `<div class="summaryQ"><b>${esc(context || row.case_title || item.title)}</b>
        <div class="fl"><label>原时间</label>${esc(fmt(row.original_hearing_at))}</div>
        <div class="fl"><label>新时间</label>${esc(fmt(row.replacement_hearing_at))}</div></div>
        <div class="footctrl"><small>请核对短信原文，尚未更改日历。</small>
        ${caseHomeBtn('打开司法短信', 'deliverySMS', row.id, 'primaryq')}</div>`, {back,icon:'cal'});
    }
    return caseHomeOpenSMS(row.id, back, button);
  }
  const mail = item.kind === 'mail';
  const context = mail ? row.summary : [row.case_number, row.court_name, row.linked_case_title || row.case_name].filter(Boolean).join(' · ');
  const attachments = (row.attachments || []).map(file => file.file_name || file.filename).filter(Boolean);
  const fields = [row.content, attachments.join('、')].filter(Boolean).map(value => `<div>${esc(value)}</div>`).join('');
  const open = mail ? caseHomeBtn('打开邮件', 'deliveryMail', item.ref, 'primaryq') :
    caseHomeCourtLink(item.kind, row.case_number || row.title || row.court_name);
  const linked = row.linked_case_id ? JSON.stringify([item.ref, row.linked_case_id, row.case_number]) : '';
  caseHomePanel(mail ? '邮件' : '一张网 · ' + item.badge,
    `<div class="summaryQ"><b>${esc(item.title)}</b><div>${esc(context)}</div></div>${fields}
    <div class="footctrl">${linked ? caseHomeBtn('速查本案', 'deliveryCase', linked, 'action') : ''}${open}</div>`, {
      icon:mail ? 'mail' : item.icon || 'doc', back,
      subtitle:[mail ? caseHomeMailSource(row) : '',caseHomeRecordTime(item.kind,item.date)].filter(Boolean).join(' · ')
    });
}

function caseHomeDeliveryAction(act, ref, button) {
  if (act === 'retryFeeds') {
    button.disabled = true;
    button.textContent = '重试中…';
    return caseHomeLoadDeliveries(true);
  }
  if (act === 'deliveryAll') return caseHomeAllDeliveries();
  if (act === 'deliveryShow') {
    const item = caseHomeInboxRows().find(item => item.ref === ref);
    const dlg = button?.closest('#caseHomePanel.hp-inbox');
    const fromCard = button?.closest('[data-home-card="inbox"]') && ['sms','mail'].includes(item?.kind);
    const back = dlg ? caseHomeInboxPosition(dlg, ref) : fromCard ? {ref, top:0, bodyTop:0} : null;
    return caseHomeShowDelivery(item, back, button);
  }
  if (act === 'netShow') return caseHomeShowDelivery(caseHomeNetRows().find(item => item.ref === ref));
  if (act === 'filing') {
    const current = caseHomeSelected();
    const use = current?.id && current.case_kind !== 'series'
      ? `<div class="summaryQ"><b>${esc(current.title)}</b></div>` : '';
    const start = caseHomeBtn('直接打开自动化立案','netFiling','',use ? 'action' : 'primaryq');
    const fill = use ? caseHomeBtn('带入当前案件','netFiling',current.id,'primaryq') : '';
    return caseHomePanel('自动化立案', use + `<div class="footctrl">${start}${fill}</div>`,{icon:'file',subtitle:use?'当前选中案件':''});
  }
  const back = $('caseHomePanel').inboxReturn;
  if (act === 'deliverySMS') return caseHomeOpenSMS(Number(ref), back, button);
  if (act === 'deliveryMail') {
    const current = caseHomeMail().find(row => caseHomeMailRef(row) === ref);
    if (!current) {
      caseHomeDismissPanel();
      return toast('邮箱记录已更新，请重新选择');
    }
    // Keep the search and reading position only in the originating case page.
    caseHomeClosePanel();
    caseHome.mailReturn = back;
    return window.parent.sendToMailReminder(current, back ? window : null);
  }
  caseHomeClosePanel();
  if (act === 'deliverySMSList') return switchTab('judicialMessages');
  if (act === 'deliveryCase') {
    const [source, id, number] = JSON.parse(ref);
    const records = source.startsWith('reading-') ? caseHomeNetRows() : caseHomeDeliveryRows();
    const current = records.find(item => item.ref === source)?.raw;
    if (current?.linked_case_id !== id || caseHomeCourtNumber(current.case_number) !== caseHomeCourtNumber(number)) {
      return toast('关联记录已更新，请重新选择');
    }
    return caseHomeSelectById(id, number);
  }
  if (act === 'netFiling') {
    if (!requireOnlineAction()) return;
    if (ref) return openCaseAutomatedFiling(Number(ref));
    if (window.frameElement) return window.parent.openAutomatedFilingTab();
    location.href = '/automation-filing';
  }
  if (act === 'netOpen' || act === 'netKind') {
    if (!requireOnlineAction()) return;
    const [kind, query] = act === 'netOpen' ? JSON.parse(ref) : [ref, ''];
    if (!window.frameElement) {
      courtSetLocation(kind, query);
      return switchTab('courtOnline');
    }
    courtJumpToKind(kind, query);
  }
}
