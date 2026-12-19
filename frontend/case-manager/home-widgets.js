// All four cards read the same snapshot as the case lookup, including unsynced edits.
const CASE_HOME_WIDGETS = {
  todos: { title:'待办清单', icon:'check', description:'新建待办或标记完成' },
  hearings: { title:'开庭日程', icon:'cal', description:'查看庭期、地点和改期提示' },
  deadlines: { title:'期限提醒', icon:'bell', description:'跟进上诉、异议和保全期限' },
  contacts: { title:'置顶联系人', icon:'phone', description:'跨案查找并复制联系方式' },
};

function caseHomeWidgetHtml(id) {
  const { title } = CASE_HOME_WIDGETS[id];
  const btn = caseHomeBtn, ic = caseHomeIcon;
  let heading = title, tools, rows;
  if (id === 'contacts') {
    tools = `<label class="widget-search">${ic('find',14)}
      <input aria-label="查找置顶联系人、号码或案件" placeholder="姓名、号码或案件" autocomplete="off" spellcheck="false"></label>`;
    rows = caseHomePinnedRows('');
  } else if (id === 'deadlines') {
    tools = `<div class="widget-links">${btn('上诉/异议','widgetList','appeals','ghost','查看上诉与异议期')}${btn('保全','widgetList','preservations','ghost','查看财产保全')}</div>`;
    rows = caseHomeReminderRows(id);
  } else {
    heading = btn(title + ic('right',14),'widgetList',id,'nm','查看全部' + tabMeta[id].label);
    tools = isOfflineReadonly() ? '' : btn(ic('plus',14) + '新建','widgetNew',id,'widget-new','新建' + tabMeta[id].label);
    rows = caseHomeReminderRows(id);
  }
  return `<div class="head"><h2>${heading}</h2>${tools}</div><div class="home-stream widget-list">${rows}</div>`;
}

function caseHomeWidgetText(title, subtitle) {
  return `<span class="widget-text"><b>${esc(title)}</b>${subtitle ? `<small>${esc(subtitle)}</small>` : ''}</span>`;
}

function caseHomePinnedRows(query) {
  const words = query.trim().split(/\s+/).map(caseHomeNorm).filter(Boolean);
  const rows = [];
  for (const c of caseHome.records) {
    for (const pin of c.pinnedContacts) {
      const name = pin.name || pin.label;
      if (words.length) {
        const fields = [c.name, name, pin.phone, pin.email, pin.label, ...c.numbers.map(n => n.no)].map(caseHomeNorm);
        if (!words.every(word => fields.some(field => field.includes(word)))) continue;
      }
      if (rows.length === 60) return rows.join('') + '<div class="home-blank">已显示前 60 条，可输入关键词筛选</div>';
      const avatar = `<span class="widget-avatar" aria-hidden="true">${esc(Array.from(name)[0])}</span>`;
      const open = caseHomeBtn(avatar + caseHomeWidgetText(name,c.name), 'widgetCase',c.id,'widget-item',`定位案件 · ${name} · ${c.name}`);
      const email = pin.email && (!pin.phone || words.some(word => caseHomeNorm(pin.email).includes(word)));
      const value = email ? pin.email : pin.phone;
      const copy = value ? caseHomeBtn(`<span>${esc(value)}</span>${caseHomeIcon('copy',15)}`, 'copy',value,'widget-copy',
        `复制${name}${email ? '邮箱' : '电话'} · ${value} · ${c.name}`) : '';
      rows.push(`<div class="widget-row">${open}${copy}</div>`);
    }
  }
  const message = !caseHome.ready ? caseHome.error || '正在读取联系人…'
    : words.length ? '没有匹配的置顶联系人' : '在案件详情中置顶常用联系人，即可在这里查看';
  return rows.join('') || `<div class="home-blank">${esc(message)}</div>`;
}

function caseHomeFilterContacts(input) {
  const list = input.closest('.home-card-body').querySelector('.widget-list');
  list.innerHTML = caseHomePinnedRows(input.value);
  list.scrollTop = 0;
}

function caseHomeReminderRows(id) {
  const snapshot = caseHome.widgetSnapshot;
  if (!snapshot) return `<div class="home-blank">${esc(caseHome.error || '正在读取提醒…')}</div>`;
  const tabs = id === 'deadlines' ? ['appeals','preservations'] : [id];
  // Repeat dates belong to the calendar. Never infer another occurrence from the first reminder.
  const next = new Map();
  if (id === 'todos' && snapshot.todos?.some(t => t.recurrence)) {
    const today = localTodayValue();
    for (const e of snapshot.events || []) {
      if (e.item_type === 'todo' && e.recurrence && dateOnly(e.due_at) >= today && !next.has(e.id)) next.set(e.id, e.due_at);
    }
  }
  const rows = [];
  for (const tab of tabs) {
    for (const item of snapshot[tab] || []) {
      if (tab === 'todos' && item.status === 'completed') continue;
      const repeat = tab === 'todos' && TODO_RECURRENCE_LABELS[item.recurrence];
      let value = item.reminder_status ? '' : getReminderSortValue(item,tab);
      if (repeat && isItemOverdue(item,tab)) value = next.get(item.id) || '';
      const days = reminderDaysLeft(value);
      if (tab === 'hearings' && days === null) continue;
      if (days < 0 && (tab !== 'todos' || state.hideOverdue)) continue;
      rows.push({tab,item,value,days,repeat});
    }
  }
  // Keep today's reminders and dates awaiting verification visible above the backlog.
  const rank = ({days}) => days === 0 ? 0 : days === null ? 1 : days < -15 ? 4 : days < 0 ? 2 : 3;
  rows.sort((a,b) => rank(a) - rank(b) || (a.days < 0 ? b.days - a.days : 0)
    || fmt(a.value).localeCompare(fmt(b.value)));
  const empty = {todos:'暂无待办事项', hearings:'暂无后续开庭安排', deadlines:'暂无待核对或即将到期的记录'};
  if (!rows.length) return `<div class="home-blank">${empty[id]}</div>`;
  return rows.slice(0,60).map(caseHomeReminderRow).join('') +
    (rows.length > 60 ? '<div class="home-blank">已显示前 60 条，可从卡片顶部进入列表</div>' : '');
}

function caseHomeReminderRow({tab,item,value,days,repeat}) {
  const btn = caseHomeBtn, ic = caseHomeIcon;
  const ref = tab + ':' + item.id;
  const date = dateOnly(value);
  const day = days === 0 ? '今天' : days === 1 ? '明天' : date.slice(0,4) === localTodayValue().slice(0,4) ? date.slice(5).replace('-','/') : date;
  const time = fmt(value).slice(11);
  const name = item.title || item.case_no || '';
  let title, subtitle, before = '', after = '', complete = '';
  if (tab === 'todos') {
    title = item.todo_title || '待办事项';
    subtitle = [repeat, name || item.notes || '普通待办'].filter(Boolean).join(' · ');
    if (!isOfflineReadonly()) complete = btn(ic('check',15), 'widgetComplete',ref,'widget-done',`完成待办 · ${title} · ${subtitle}`);
    after = `<time class="widget-time${days < 0 ? ' is-past' : ''}">${esc(day || (repeat ? '重复提醒' : '未定时间'))}<small>${esc(time)}</small></time>`;
  } else if (tab === 'hearings') {
    const changed = caseHomeReschedule({...item, item_type:'hearing', due_at:value});
    title = changed ? '原定开庭 · 待核对' : [item.reminder_type || '开庭', item.location || item.court].filter(Boolean).join(' · ');
    subtitle = name;
    before = `<time class="widget-time widget-hearing${changed ? ' is-pending' : ''}">${esc(time || '全天')}<small>${esc(day)}</small></time>`;
    after = ic('right',13);
  } else {
    title = item.reminder_status || item.appeal_type || item.preservation_type || tabMeta[tab].label;
    subtitle = name;
    const remaining = days === null ? ic('bell',16) : days === 0 ? '今日截止' : `余 ${days} 日`;
    before = `<span class="widget-left${days === null ? ' is-pending' : days <= 3 ? ' is-near' : ''}">${remaining}</span>`;
    after = `<time class="widget-time">${esc(date)}</time>`;
  }
  const label = [fmt(value),title,subtitle,tab === 'preservations' && formatPreservationText(item.asset_content)].filter(Boolean).join(' · ');
  const open = btn(before + caseHomeWidgetText(title,subtitle) + after, 'widgetMatter',ref,'widget-item',label);
  return `<div class="widget-row">${complete}${open}</div>`;
}

function caseHomeWidgetAction(act, ref, button) {
  if (act === 'widgetList') return switchTab(ref);
  if (act === 'widgetNew') return openEditor(ref);
  if (act === 'widgetCase') {
    caseHomeSelectById(ref);
    caseHomeSection('contacts');
    $('dataView').scrollIntoView({block:'nearest'});
    return;
  }
  const [tab,id] = ref.split(':');
  const item = caseHome.widgetSnapshot?.[tab]?.find(row => String(row.id) === id);
  if (!item) return toast('提醒已更新，请重新选择');
  if (act === 'widgetComplete') return openCompleteTodoDialog(item);
  if (tab === 'hearings') {
    const change = caseHomeReschedule({...item, item_type:'hearing', due_at:item.hearing_at});
    if (change) return caseHomeDeliveryAction(change.action,change.ref,button);
  }
  // The full list supplies renewal-material status that is not in the offline snapshot.
  if (tab === 'preservations') return openHomeReminderItem(tab,item.id);
  return openDetail(tab,item.id,encodeMobileRecord(item));
}
