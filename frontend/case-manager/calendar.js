
function calendarGridStart() {
  const base = state.caseCalendarDate;
  const first = new Date(base.getFullYear(), base.getMonth(), 1);
  first.setDate(1 - first.getDay());
  return first;
}
function calendarRange() {
  const gridStart = calendarGridStart();
  const gridEnd = new Date(gridStart);
  gridEnd.setDate(gridEnd.getDate() + 41);
  return { start: formatDateInput(gridStart), end: formatDateInput(gridEnd) };
}
let caseCalendarLoadSequence = 0;
async function loadCaseCalendar() {
  const requestSequence = ++caseCalendarLoadSequence;
  const types = Object.entries(state.caseCalendarTypes).filter(([, on]) => on).map(([type]) => type).join(',');
  const range = calendarRange();
  try {
    const data = await api(`/api/case-manager/events?types=${encodeURIComponent(types)}&start=${range.start}&end=${range.end}&limit=2000`);
    if (requestSequence !== caseCalendarLoadSequence || activeTab !== 'caseCalendar') return;
    const events = data.items || [];
    state.caseCalendarEvents = groupSeriesCalendarEvents(state.hideOverdue ? events.filter(event => !isEventOverdue(event)) : events);
    renderCaseCalendar();
  } catch (error) {
    if (requestSequence !== caseCalendarLoadSequence || activeTab !== 'caseCalendar') return;
    state.caseCalendarEvents = [];
    renderCaseCalendar();
    toast(error.message || '案件日历加载失败');
  }
}
function groupSeriesCalendarEvents(items) {
  const ordinary = [];
  const groups = new Map();
  items.forEach(item => {
    if (!item.series_id) {
      ordinary.push(item);
      return;
    }
    const date = dateOnly(item.due_at);
    const status = item.reminder_status ? `|${item.reminder_status}` : '';
    const key = `${item.series_id}|${date}|${item.item_type}${status}`;
    if (!groups.has(key)) {
      groups.set(key, { ...item, id: `series-calendar-${key}`, title: item.series_title, series_group: true, group_items: [], group_date: date });
    }
    groups.get(key).group_items.push(item);
  });
  return [...ordinary,...groups.values()].map(item=>item.series_group?{...item,group_count:item.group_items.length,detail:item.group_items.map(x=>`${x.series_code||''} ${x.child_display_name||''}：${x.event_type||''}`).join('\n')}:item);
}
function renderCaseCalendar() {
  const mobile = window.matchMedia('(max-width: 760px)').matches;
  const monthText = `${state.caseCalendarDate.getFullYear()}年${state.caseCalendarDate.getMonth() + 1}月`;
  const eventCount = (state.caseCalendarEvents || []).length;
  $('content').innerHTML = `<div class="case-calendar">
    <section class="calendar-board">
      <div class="calendar-head">
        <div class="calendar-heading">
          <div class="calendar-title">案件日历</div>
          <span class="calendar-month">${esc(monthText)}</span>
        </div>
        <div class="calendar-toolbar">
          <div class="calendar-month-nav" aria-label="切换月份">
            <button class="btn calendar-arrow-btn" onclick="moveCaseCalendarMonth(-1)" aria-label="上月" title="上月"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="M10.25 3.5 5.75 8l4.5 4.5"/></svg></button>
            <button class="btn calendar-today-btn" onclick="goTodayCaseCalendar()">今天</button>
            <button class="btn calendar-arrow-btn" onclick="moveCaseCalendarMonth(1)" aria-label="下月" title="下月"><svg viewBox="0 0 16 16" aria-hidden="true"><path d="m5.75 3.5 4.5 4.5-4.5 4.5"/></svg></button>
          </div>
          <div class="calendar-type-filters">${calendarTypeToggles()}</div>
          ${hideOverdueToggle()}
          <button class="btn calendar-sync-entry" type="button" onclick="switchTab('calendar')" title="设置 iCloud 日历并同步案件事项">
            <svg width="13" height="13" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="M4.2 11.8A3.2 3.2 0 014 5.4a4.2 4.2 0 018-1.1 3 3 0 01-.1 6H9.8" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"/><path d="M8 8v5m0 0l-1.8-1.8M8 13l1.8-1.8" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round"/></svg>
            日历同步
          </button>
        </div>
      </div>
      ${calendarSummaryHtml()}
      ${mobile ? `<div class="mobile-calendar-list">${mobileCalendarListHtml()}</div>` : calendarMonthGrid()}
    </section>
    ${mobile ? '' : `<aside class="agenda-board">
      <div class="calendar-head agenda-head">
        <div class="calendar-heading"><div class="calendar-title">日程清单</div></div>
        <span class="agenda-count">${eventCount} 项</span>
      </div>
      <div class="agenda-list">${agendaListHtml()}</div>
    </aside>`}
  </div>`;
}
function calendarTypeToggles() {
  return [
    ['todo', '待办'],
    ['hearing', '开庭'],
    ['preservation', '财产保全'],
    ['appeal', '上诉/异议'],
  ].map(([type, label]) => `<label class="check-pill"><input type="checkbox" ${state.caseCalendarTypes[type] ? 'checked' : ''} onchange="state.caseCalendarTypes.${type}=this.checked; loadCaseCalendar()">${label}</label>`).join('');
}
function calendarSummaryHtml() {
  const year = state.caseCalendarDate.getFullYear();
  const month = state.caseCalendarDate.getMonth();
  const counts = { todo: 0, hearing: 0, preservation: 0, appeal: 0 };
  (state.caseCalendarEvents || []).forEach(event => {
    const d = parseDateLoose(event.due_at);
    if (!d || d.getFullYear() !== year || d.getMonth() !== month) return;
    const type = event.item_type || event.event_type;
    if (counts[type] !== undefined) counts[type] += Number(event.group_count || 1);
  });
  return `<div class="calendar-summary-strip">
    <div class="calendar-summary-card todo"><span>本月待办</span><strong>${counts.todo}</strong></div>
    <div class="calendar-summary-card hearing"><span>本月开庭</span><strong>${counts.hearing}</strong></div>
    <div class="calendar-summary-card preservation"><span>保全截止</span><strong>${counts.preservation}</strong></div>
    <div class="calendar-summary-card appeal"><span>上诉/异议</span><strong>${counts.appeal}</strong></div>
  </div>`;
}
function moveCaseCalendarMonth(delta) {
  state.caseCalendarDate = new Date(state.caseCalendarDate.getFullYear(), state.caseCalendarDate.getMonth() + delta, 1);
  loadCaseCalendar();
}
function goTodayCaseCalendar() {
  state.caseCalendarDate = new Date();
  loadCaseCalendar();
}
function eventsByDate() {
  return (state.caseCalendarEvents || []).reduce((acc, event) => {
    const key = dateOnly(event.due_at);
    if (!acc[key]) acc[key] = [];
    acc[key].push(event);
    return acc;
  }, {});
}
function calendarMonthGrid() {
  const weekdays = ['日','一','二','三','四','五','六'].map(d => `<div class="weekday">${d}</div>`).join('');
  const byDate = eventsByDate();
  const base = state.caseCalendarDate;
  const start = calendarGridStart();
  const today = formatDateInput(new Date());
  const cells = [];
  for (let i = 0; i < 42; i++) {
    const day = new Date(start);
    day.setDate(start.getDate() + i);
    const key = formatDateInput(day);
    const events = byDate[key] || [];
    const cls = [day.getMonth() !== base.getMonth() ? 'muted' : '', key === today ? 'today' : ''].filter(Boolean).join(' ');
    cells.push(`<div class="day-cell ${cls}">
      <div class="day-num">${day.getDate()}</div>
      ${events.slice(0, 4).map(event => eventPill(event)).join('')}
      ${events.length > 4 ? `<button class="cal-event appeal" onclick="openDayAgenda('${key}')"><span class="cal-event-label">还有 ${events.length - 4} 项</span></button>` : ''}
    </div>`);
  }
  return `<div class="calendar-grid">${weekdays}${cells.join('')}</div>`;
}
function eventPill(event) {
  const urgency = calendarEventAttention(event) ? ' urgent' : '';
  return `<button class="cal-event ${esc(event.item_type)}${urgency}" title="${esc(calendarEventTitle(event))}" onclick="${calendarEventClick(event)}"><span class="cal-event-label">${esc(eventShortLabel(event))}</span></button>`;
}
function calendarEventClick(event) {
  return `openCalendarEvent(${esc(JSON.stringify(event))})`;
}
function calendarEventTitle(event) {
  return event.title || (event.item_type === 'todo' ? event.event_type || '普通待办' : '未命名案件');
}
function eventShortLabel(event) {
  const prefix = event.reminder_status || { todo: '待办', hearing: '开庭', preservation: '保全', appeal: '期限' }[event.item_type] || '事项';
  return `${prefix}${event.message_created_mode === 'auto' ? ' · 短信自动' : event.source_message_id ? ' · 短信' : ''}${event.series_group ? ` · ${event.group_count}项` : ''} ${calendarEventTitle(event)}`;
}
function daysLeftText(days) {
  if (days === null || days === undefined) return '';
  if (days < 0) return `已过 ${Math.abs(days)} 天`;
  if (days === 0) return '今天';
  return `还有 ${days} 天`;
}
function agendaRemainingDaysHtml(days) {
  if (days === null || days === undefined || days === '') return '';
  const value = Number(days);
  if (!Number.isFinite(value)) return esc(daysLeftText(days));
  if (value < 0) {
    return `<span class="remaining-days remaining-days-overdue" title="已过期 ${Math.abs(value)} 天">已过 <span class="remaining-days-number">${Math.abs(value)}</span> 天</span>`;
  }
  if (value === 0) {
    return '<span class="remaining-days remaining-days-urgent" title="今天截止"><span class="remaining-days-number">今天</span>截止</span>';
  }
  const urgencyClass = value <= 3 ? ' remaining-days-urgent' : value <= 14 ? ' remaining-days-soon' : '';
  return `<span class="remaining-days${urgencyClass}" title="还有 ${value} 天">还有 <span class="remaining-days-number">${value}</span> 天</span>`;
}
function calendarEventAttention(event) {
  if (event.reminder_status || event.days_left == null) return '';
  if (event.days_left < 0) return 'overdue';
  return event.days_left <= 3 ? 'due-soon' : '';
}
function agendaListHtml() {
  const events = [...(state.caseCalendarEvents || [])].sort((a, b) => String(a.due_at).localeCompare(String(b.due_at)));
  if (!events.length) return '<div class="empty">当前筛选下暂无日历事项</div>';
  const tagClass = event => event.item_type === 'todo' ? 'success' : event.item_type === 'preservation' ? 'success' : event.item_type === 'appeal' ? '' : 'danger';
  return events.map(event => `<button class="agenda-item ${esc(event.item_type)} ${calendarEventAttention(event)}" onclick="${calendarEventClick(event)}">
    <div class="agenda-item-title"><span class="tag ${tagClass(event)}">${esc(event.label)}</span>${messageSourceBadge(event)} ${esc(calendarEventTitle(event))}</div>
    <div class="agenda-meta"><span>${esc(fmt(event.due_at))}</span><span class="days-left">${agendaRemainingDaysHtml(event.days_left)}</span></div>
  </button>`).join('');
}
function mobileCalendarListHtml() {
  const base = state.caseCalendarDate;
  const weekdays = ['日', '一', '二', '三', '四', '五', '六'];
  const events = [...(state.caseCalendarEvents || [])]
    .filter(event => {
      const date = parseDateLoose(event.due_at);
      return date && date.getFullYear() === base.getFullYear() && date.getMonth() === base.getMonth();
    })
    .sort((a, b) => String(a.due_at).localeCompare(String(b.due_at)));
  if (!events.length) return '<div class="empty mobile-calendar-empty">本月暂无日程事项</div>';
  const grouped = new Map();
  events.forEach(event => {
    const key = dateOnly(event.due_at);
    if (!grouped.has(key)) grouped.set(key, []);
    grouped.get(key).push(event);
  });
  const typeLabels = { todo: '待办', hearing: '开庭', preservation: '保全', appeal: '上诉/异议' };
  return [...grouped.entries()].map(([date, items]) => {
    const day = parseDateLoose(date);
    const dayText = day ? `${day.getDate()}日 · 周${weekdays[day.getDay()]}` : date;
    return `<section class="mobile-calendar-day">
      <div class="mobile-calendar-day-head"><strong>${esc(dayText)}</strong><span>${items.length} 项</span></div>
      <div class="mobile-calendar-events">${items.map(event => {
        const attention = calendarEventAttention(event);
        const detail = String(event.detail || '').trim();
        return `<button class="mobile-calendar-event ${esc(event.item_type || '')} ${attention}" onclick="${calendarEventClick(event)}">
          <div class="mobile-calendar-event-head"><span class="tag">${esc(event.reminder_status || typeLabels[event.item_type] || event.label || '事项')}</span>${messageSourceBadge(event)}<span class="mobile-calendar-event-time">${esc(fmt(event.due_at).slice(11) || '全天')}</span></div>
          <strong>${esc(calendarEventTitle(event))}</strong>
          ${detail ? `<span class="mobile-calendar-event-detail">${esc(detail)}</span>` : ''}
          <span class="mobile-calendar-event-due">${agendaRemainingDaysHtml(event.days_left)}</span>
        </button>`;
      }).join('')}</div>
    </section>`;
  }).join('');
}
function openDayAgenda(date) {
  const events = (eventsByDate()[date] || []);
  $('drawerTitle').textContent = `${date} 日历事项`;
  $('drawerBody').innerHTML = `<section class="detail-section"><h3>事项清单</h3><div class="record-list">${events.map((event, index) => `<article class="record-card"><div class="record-card-head"><span>${index + 1}. ${esc(event.label)} ${esc(calendarEventTitle(event))}</span><button class="btn" onclick="${calendarEventClick(event)}">查看</button></div></article>`).join('')}</div></section>`;
  $('drawerFoot').innerHTML = `<button class="btn" onclick="closeEditor()">关闭</button>`;
  $('drawerMask').classList.add('show');
  $('drawer').classList.add('show');
  $('drawer').classList.add('detail-mode');
}
function calendarEventDetailHtml(event) {
  const title = event.reminder_status || event.event_type || event.label || '事项';
  const dateLabel = event.reminder_status === '待核送达日' ? '短信接收日期' : event.reminder_status ? '判决送达日期' : '时间';
  const remaining = event.reminder_status ? '' : daysLeftText(event.days_left);
  const rows = caseNoCourtRows(event.case_no, event.court);
  const field = (label, value) => String(value ?? '').trim()
    ? `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>` : '';
  const content = field('事项内容', event.detail);
  const caseFields = field('案件名称', event.title) + field('案件类型', event.case_type);
  const contacts = field('裁判机关经办人联系方式', event.court_contact) + field('委托方及对方联系方式', event.party_contact);
  const contactHtml = event.item_type === 'hearing'
    ? `<div id="hearingContactSection" data-contact-token="calendar-hearing-${Number(event.id || 0)}" data-contact-case-id="${Number(event.case_id || 0)}"><section class="detail-section contact-section"><h3>联系与备忘</h3><div class="contact-hub"><div class="contact-hub-grid"><span class="contact-empty">正在加载联系方式…</span></div></div></section></div>`
    : contacts ? `<dl class="event-fields">${contacts}</dl>` : '';
  return `<article class="calendar-event-view">
    <div class="event-overview">
      <h3>${esc(title)}</h3>
      ${event.due_at ? `<div class="event-time"><span>${dateLabel}</span><strong>${esc(fmt(event.due_at))}</strong>
        ${remaining ? `<span class="event-remaining ${calendarEventAttention(event)}">${esc(remaining)}</span>` : ''}</div>` : ''}
    </div>
    ${content ? `<dl class="event-content">${content}</dl>` : ''}
    ${caseFields || rows.length ? `<section class="event-case">
      ${caseFields ? `<dl class="event-fields">${caseFields}</dl>` : ''}
      ${rows.map(([no, court]) => `<dl class="event-fields">${field('案号', no)}${field('受理机构', court)}</dl>`).join('')}
    </section>` : ''}
    ${contactHtml}
  </article>`;
}
function openCalendarEvent(event) {
  if (event.series_group) {
    const isHearingGroup = event.item_type === 'hearing';
    $('drawerTitle').textContent = `${event.series_title || event.title} · ${event.group_date} · ${event.group_count}项`;
    $('drawerBody').innerHTML = `<section class="detail-section"><h3>${esc(event.label)}汇总</h3><div class="record-list">${(event.group_items||[]).map((entry,index)=>`<article class="record-card"><div class="record-card-head"><span>${index+1}. ${esc(entry.series_code||'')} ${esc(entry.child_display_name||'')}</span></div><dl class="record-fields"><dt>事项</dt><dd>${esc(entry.event_type||'')}</dd><dt>时间</dt><dd>${esc(fmt(entry.due_at))}</dd><dt class="full-label">内容</dt><dd class="full-value">${esc(entry.detail||'')}</dd></dl>${isHearingGroup?`<div class="series-group-contact-slot" data-slot-token="calendar-series-${Number(event.series_id||0)}-${Number(entry.case_id||0)}" data-contact-case-id="${Number(entry.case_id||0)}"></div>`:''}</article>`).join('')}</div></section>`;
    $('drawerFoot').innerHTML = `<button class="btn" onclick="closeEditor()">关闭</button><button class="btn primary" onclick="closeEditor();openSeriesWorkspace(${Number(event.series_id)})">打开系列案件</button>`;
    $('drawerMask').classList.add('show'); $('drawer').classList.add('show','detail-mode');
    if (isHearingGroup) loadSeriesGroupChildContacts(event);
    return;
  }
  const source = event.source_message_id ? (event.message_created_mode === 'auto' ? '司法短信自动创建' : '司法短信人工确认') : '人工录入';
  $('drawerTitle').innerHTML = `<span class="event-symbol">${caseHomeIcon('cal', 21)}</span>${esc(event.label || '事项')}详情`;
  $('drawerBody').innerHTML = calendarEventDetailHtml(event);
  $('drawerBody').scrollTop = 0;
  if (event.item_type === 'hearing') loadHearingContactSection(event);
  $('drawerFoot').innerHTML = `
    <button class="btn" onclick="closeEditor()">关闭</button>
    ${event.source_message_id ? `<button class="btn" onclick="closeEditor();switchTab('judicialMessages');setTimeout(()=>openJudicialMessage(${Number(event.source_message_id)}),80)">查看原短信</button>` : ''}
    ${Number(event.case_id) > 0 ? `<button class="btn primary" onclick="openDetail('cases', ${Number(event.case_id)}).catch(error=>toast(error.message || '案件详情加载失败'))">打开案件</button>` : ''}
    <span class="event-source">来源<strong>${source}</strong></span>
  `;
  $('drawerMask').classList.add('show');
  $('drawer').classList.add('show');
  $('drawer').classList.add('detail-mode');
  $('drawer').classList.remove('edit-wide');
}


function renderCalendar() {
  const settings = state.calendarSettings || state.dashboard?.calendar || {};
  const current = settings.calendar_name || '案件管理提醒';
  const options = Array.from(new Set([...(state.calendarOptions || [])].filter(Boolean)));
  const hasCurrent = options.includes(current);
  const riskyLocalDefault = current === '案件管理提醒';
  $('content').innerHTML = `<div class="calendar-page">
    <div class="calendar-sync-page-head">
      <div><strong>日历同步</strong><span>案件日历的 iCloud 同步设置</span></div>
      <button class="btn" type="button" onclick="switchTab('caseCalendar')">返回案件日历</button>
    </div>
    <div class="drop">
      <label>目标日历（iCloud）</label>
      <select id="calendarSelect">
        <option value="">请选择 iCloud 日历</option>
        ${options.map(name => `<option value="${esc(name)}" ${name === current ? 'selected' : ''}>${esc(name)}</option>`).join('')}
      </select>
      ${hasCurrent ? '' : `<div class="form-hint warn">当前设置“${esc(current)}”不在日历列表中，请先点击“读取日历”或在 macOS 日历 App 中创建该日历。</div>`}
      ${state.calendarWarning ? `<div class="form-hint warn">${esc(state.calendarWarning)}</div>` : ''}
      ${riskyLocalDefault ? `<div class="form-hint warn">你截图里的“案件管理提醒”在 Mac 分组下，选择它只会同步成本地日程。建议选择你在 iCloud 分组下新建的“案件管理系统-iCloud”。</div>` : ''}
      <label><input type="checkbox" id="calendarEnabled" ${settings.enabled ? 'checked' : ''}> 自动同步</label>
      <div class="filters">
        <button class="btn" id="loadCalendarBtn" onclick="loadCalendar(true)">读取日历</button>
        <button class="btn" id="saveCalendarBtn" onclick="saveCalendarSettings()">保存设置</button>
        <button class="btn primary" id="syncCalendarBtn" onclick="syncCalendar()">立即同步</button>
      </div>
    </div>
    <div class="preview-box">
      <h3>提醒规则</h3>
      <div class="calendar-rule-grid">
        ${calendarRuleRow('todo', '待办事项', settings)}
        ${calendarRuleRow('hearing', '开庭', settings)}
        ${calendarRuleRow('preservation', '财产保全', settings)}
        ${calendarRuleRow('appeal', '上诉/异议', settings)}
      </div>
      <p class="calendar-note">提前天数以逗号分隔，0 表示当天。待办提醒时间留空时沿用各待办的原提醒时间；设置时间仅调整日历提醒，不改变待办时间。</p>
      <p class="calendar-note">请在 macOS 日历 App 的 iCloud 分组下创建或选择目标日历；本页不会自动创建“在我的 Mac 上”的本地日历。仅同步未超过截止期限/开庭时间的事项。</p>
      <div id="calendarResult" class="calendar-status">${renderCalendarStatus()}</div>
    </div>
  </div>`;
}
function renderCalendarStatus() {
  const result = state.calendarLastResult;
  if (!result) return '<div class="calendar-status-card"><div class="calendar-status-head">同步状态</div><div style="color:var(--muted)">尚未开始同步。读取 iCloud 日历后，选择目标日历并点击“立即同步”。</div></div>';
  const details = result.details || [];
  const rows = details.slice(0, 160).map(item => `<tr>
    <td><span class="sync-state ${esc(item.status || '')}">${syncStatusText(item.status)}</span></td>
    <td>${esc(item.title || '')}</td>
    <td>${esc(fmt(item.due_at || ''))}</td>
    <td>${esc(item.message || '')}</td>
  </tr>`).join('');
  return `<div class="calendar-status-card">
    <div class="calendar-status-head"><span>${esc(result.title || '同步结果')}</span><span>${esc(result.calendar_name || '')}</span></div>
    <div class="calendar-sync-summary">
      <span class="tag">成功 ${result.synced || 0}</span>
      <span class="tag">跳过 ${result.skipped || 0}</span>
      <span class="tag">失败 ${result.failed || 0}</span>
      <span class="tag">合计 ${details.length || 0}</span>
    </div>
    ${details.length ? `<div class="calendar-sync-details" style="margin-top:10px"><table><thead><tr><th style="width:72px">状态</th><th>事项</th><th style="width:132px">时间</th><th>结果</th></tr></thead><tbody>${rows}</tbody></table></div>` : ''}
  </div>`;
}
function syncStatusText(status) {
  return status === 'synced' ? '成功' : status === 'skipped' ? '跳过' : status === 'failed' ? '失败' : '处理中';
}
function reminderDaysText(settings, key, fallback) {
  const value = settings?.[`${key}_reminder_days`];
  if (Array.isArray(value)) return value.join(',');
  if (typeof value === 'string' && value.trim()) {
    try {
      const parsed = JSON.parse(value);
      if (Array.isArray(parsed)) return parsed.join(',');
    } catch (e) {}
    return value;
  }
  return fallback;
}
function calendarRuleRow(key, label, settings) {
  const fallbackDays = key === 'todo' ? '0' : key === 'preservation' ? '45,30,15,10,5' : '30,15,10,5';
  const time = settings?.[`${key}_reminder_time`] || (key === 'todo' ? '' : '09:00');
  return `<div class="calendar-rule-row">
    <strong>${esc(label)}</strong>
    <label>提前天数<input class="input" id="${key}ReminderDays" value="${esc(reminderDaysText(settings, key, fallbackDays))}" placeholder="${fallbackDays}"></label>
    <label>提醒时间<input class="input" id="${key}ReminderTime" type="time" value="${esc(time)}"></label>
  </div>`;
}
async function loadCalendar(force = false) {
  renderCalendar();
  if (state.calendarsLoaded && !force) return;
  setCalendarBusy('load', true, '正在读取 iCloud 日历...');
  try {
    const data = await api('/api/case-manager/calendar/calendars');
    state.calendarOptions = data.calendars || [];
    state.calendarDetails = data.calendar_details || [];
    state.calendarSettings = data.settings || {};
    state.calendarWarning = data.warning || '';
    state.calendarIcloudVerified = !!data.icloud_verified;
    state.calendarLastResult = {
      title: data.error ? '读取日历失败' : '读取日历完成',
      calendar_name: data.source || 'iCloud',
      synced: 0,
      skipped: 0,
      failed: data.error ? 1 : 0,
      details: data.error
        ? [{status: 'failed', title: '读取 iCloud 日历', message: data.error}]
        : [{status: 'synced', title: `已读取 ${state.calendarOptions.length} 个日历`, message: data.warning || (state.calendarOptions.join('、') || '未读取到日历')}],
    };
    renderCalendar();
    state.calendarsLoaded = true;
  } catch (e) {
    state.calendarLastResult = { title: '读取日历失败', failed: 1, details: [{status: 'failed', title: '读取 iCloud 日历', message: e.message}] };
    renderCalendar();
  } finally {
    setCalendarBusy('load', false);
  }
}
function collectCalendarSettings() {
  const calendarName = $('calendarSelect')?.value || '';
  if (!calendarName) throw new Error('请先选择 iCloud 分组下的目标日历。你截图里的“案件管理提醒”位于 Mac 分组，不会同步到苹果设备。');
  if (calendarName === '案件管理提醒') {
    throw new Error('根据你的截图，“案件管理提醒”位于 Mac 分组下。请改选 iCloud 分组下的“案件管理系统-iCloud”，避免继续同步成本地日程。');
  }
  return {
    calendar_name: calendarName,
    enabled: $('calendarEnabled').checked,
    todo_reminder_days: $('todoReminderDays').value,
    todo_reminder_time: $('todoReminderTime').value,
    hearing_reminder_days: $('hearingReminderDays').value,
    hearing_reminder_time: $('hearingReminderTime').value,
    preservation_reminder_days: $('preservationReminderDays').value,
    preservation_reminder_time: $('preservationReminderTime').value,
    appeal_reminder_days: $('appealReminderDays').value,
    appeal_reminder_time: $('appealReminderTime').value,
  };
}
function setCalendarBusy(kind, busy, text = '') {
  const ids = ['loadCalendarBtn', 'saveCalendarBtn', 'syncCalendarBtn'];
  ids.forEach(id => { const el = $(id); if (el) el.disabled = busy; });
  if (text && $('calendarResult')) {
    state.calendarLastResult = { title: text, synced: 0, skipped: 0, failed: 0, details: [{status: 'pending', title: text, message: '请稍候'}] };
    $('calendarResult').innerHTML = renderCalendarStatus();
  }
}
async function saveCalendarSettings() {
  if (!requireOnlineAction()) return;
  try {
    const body = collectCalendarSettings();
    setCalendarBusy('save', true, '正在保存日历设置...');
    const data = await api('/api/case-manager/calendar/settings', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
    state.calendarSettings = data.settings || body;
    state.calendarLastResult = { title: '设置已保存', calendar_name: body.calendar_name, synced: 0, skipped: 0, failed: 0, details: [{status: 'synced', title: '日历设置', message: `目标日历：${body.calendar_name}`} ] };
    toast('已保存日历设置');
    await loadDashboard();
    renderCalendar();
  } catch (e) {
    state.calendarLastResult = { title: '保存设置失败', failed: 1, details: [{status: 'failed', title: '日历设置', message: e.message}] };
    renderCalendar();
  } finally {
    setCalendarBusy('save', false);
  }
}
async function syncCalendar() {
  if (!requireOnlineAction()) return;
  try {
    const body = collectCalendarSettings();
    setCalendarBusy('sync', true, '正在同步到 iCloud 日历...');
    const saved = await api('/api/case-manager/calendar/settings', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(body) });
    state.calendarSettings = saved.settings || body;
    const data = await api('/api/case-manager/calendar/sync', { method: 'POST' });
    state.calendarLastResult = { ...data, title: '同步完成' };
    renderCalendar();
  } catch (e) {
    state.calendarLastResult = { title: '同步失败', failed: 1, details: [{status: 'failed', title: 'iCloud 日历同步', message: e.message}] };
    renderCalendar();
  } finally {
    setCalendarBusy('sync', false);
  }
}
