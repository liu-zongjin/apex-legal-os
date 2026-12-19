// Format recognized drafts and read-only views without changing saved source fields.
function formatPreservationText(value) {
  // Require a run of four spaced Han characters in the same line and table cell.
  // A single space between names or an ordinary formatted date is not evidence of OCR.
  return String(value ?? '').replace(/[^\r\n\t|｜]+/g, part => {
    if (!/(?:\p{Script=Han}[\p{Zs}\u200b\ufeff]+){3}\p{Script=Han}/u.test(part)) return part;
    const tokens = part.split(/([\p{Zs}\u200b\ufeff]+)/u);
    for (let i = 1; i < tokens.length; i += 2) {
      const left = tokens[i - 1], right = tokens[i + 1];
      // Preserve word boundaries, including adjacent party names and separate numeric fields.
      if (/\p{Nd}$/u.test(left) && /^\p{Nd}/u.test(right)) continue;
      if (/\p{Script=Han}{2}$/u.test(left) && /^\p{Script=Han}{2}/u.test(right)) continue;
      if (/[\p{Script=Han}\p{Nd}，。；：、（）]$/u.test(left) && /^[\p{Script=Han}\p{Nd}，。；：、（）]/u.test(right)) {
        tokens[i] = '';
      }
    }
    return tokens.join('');
  });
}

function matterTitle(symbol, title, status = '') {
  $('drawerTitle').innerHTML = `<span class="event-symbol">${courtIcon(symbol)}</span><span>${esc(title)}</span>${status ? `<span class="matter-badge">${esc(status)}</span>` : ''}`;
  $('drawerBody').scrollTop = 0;
}

function matterField(label, value, style = '') {
  if (!String(value ?? '').trim()) return '';
  // Keep a short amount/date with its unit without inserting copyable control characters.
  const text = style === 'matter-asset' ? esc(formatPreservationText(value)).replace(
    /\d{4}年\d{1,2}月\d{1,2}日|(?<![\d.])\d[\d,]{0,17}(?:\.\d{1,2})?[万亿]?元/g, '<span>$&</span>'
  ) : esc(value);
  return `<div class="matter-field ${style}"><dt>${esc(label)}</dt><dd class="matter-copy">${text}</dd></div>`;
}

function matterNumbers(item) {
  // Old reminder exports also concatenated docket numbers and institutions without line breaks.
  const lines = value => String(value || '').split(/\r?\n/).map(s => s.trim());
  const numbers = lines(item.case_no).flatMap(line => line.split(/(?<=号)[、，,；; \t]*(?=[（(]\d{4}[）)])/));
  const courts = lines(item.court).flatMap(line => line.split(/(?<=人民法院|仲裁委员会|仲裁院)[、，,；; \t]*(?=[\u4e00-\u9fa5]+(?:人民法院|仲裁委员会|仲裁院))/));
  if (!numbers.some(Boolean) && !courts.some(Boolean)) return '';
  const unique = values => [...new Set(values.filter(Boolean))];
  let content;
  if (numbers.length === courts.length) {
    const pairs = numbers.map((no, i) => [no, courts[i]]);
    const distinct = new Map(pairs.map(pair => [JSON.stringify(pair), pair]));
    content = [...distinct.values()].map(([no, court]) => no || court ? `<div class="matter-pair">
      <span class="matter-copy">${esc(no)}</span><span class="matter-copy">${esc(court)}</span>
    </div>` : '').join('');
  } else {
    content = `<dl class="matter-unpaired">${matterField('案号', unique(numbers).join('\n'))}${matterField('受理机构', unique(courts).join('\n'))}</dl>`;
  }
  return `<section class="matter-block"><h3>${caseDetailIcon('numbers')}案号及受理机构</h3>${content}</section>`;
}

function matterTiming(tab, item) {
  const todo = tab === 'todos', hearing = tab === 'hearings', appeal = tab === 'appeals';
  const pending = appeal && item.reminder_status;
  const date = pending ? dateOnly(item.start_at) : todo ? fmt(item.remind_at) : hearing ? fmt(item.hearing_at) : dateOnly(item.deadline_at);
  const label = pending ? (pending === '待核送达日' ? '短信接收日期' : '判决送达日期') :
    todo ? '首次提醒时间' : hearing ? '开庭时间' : '截止时间';
  const period = appeal ? item.period_days : item.period_years;
  const extra = pending ? matterField('状态', pending) :
    todo ? matterField('重复提醒', TODO_RECURRENCE_LABELS[item.recurrence] || '不重复') :
    hearing ? matterField('开庭地点', item.location, 'matter-location') :
    matterField('起算时间', dateOnly(item.start_at)) + (period != null && period !== '' ? matterField('期限', period + (appeal ? ' 天' : ' 年')) : '');
  const remaining = !todo && !pending ? reminderDaysLeft(date) : null;
  return `<dl class="matter-timing">
    <div class="matter-field matter-date"><dt>${label}</dt>
      <dd>${date ? `<span class="matter-copy">${esc(date)}</span>` : '待补充'}
      ${remaining !== null ? `<small class="matter-badge ${remaining <= 3 ? 'attention' : ''}">${daysLeftText(remaining)}</small>` : ''}</dd>
    </div>${extra}
  </dl>`;
}

function matterDetailHtml(tab, item) {
  const todo = tab === 'todos', hearing = tab === 'hearings', preservation = tab === 'preservations';
  const title = todo ? item.todo_title : item.title;
  const type = todo ? ({pending:'待完成', completed:'已完成', cancelled:'已取消'}[item.status] || item.status) :
    hearing ? item.reminder_type : preservation ? item.preservation_type : item.appeal_type;
  const info = (todo ? matterField('关联案件', item.title) : '') +
    (preservation ? matterField('保全财产内容', item.asset_content, 'matter-asset') + matterField('原保全法院', item.renewal_court) : '') +
    matterField(item.reminder_status ? '核对说明' : '备注', item.notes, preservation ? 'matter-asset' : '');
  const contact = hearing ? `<div id="hearingContactSection" data-contact-token="drawer-hearing-${Number(item.id)}" data-contact-case-id="${Number(item.case_id || 0)}"><p class="muted">正在加载联系方式…</p></div>` :
    tab === 'appeals' ? matterContactSection(item) : '';
  return `<div class="matter-sheet">
    <section class="matter-block matter-summary">
      <div class="matter-heading">
        ${type ? `<span class="matter-badge matter-copy">${esc(type)}</span>` : ''}
        <h3 class="matter-copy">${esc(title || tabMeta[tab].label)}</h3>
      </div>
      ${matterTiming(tab, item)}
      ${info ? `<dl class="matter-info">${info}</dl>` : ''}
    </section>
    ${preservation ? preservationRenewalDetailHtml(item) : ''}
    ${hearing || tab === 'appeals' ? matterNumbers(item) : ''}
    ${contact}
    ${matterLocalLinksSection(tab, item.id)}
  </div>`;
}

function matterContactSection(item) {
  const rows = contactRowsFromGroups(parseContactGroups(item), item._seriesDetailMappedContacts || []);
  if (!rows.length) return '';
  const cards = rows.map(({group, category, pinned}) => {
    const encoded = encodeURIComponent(JSON.stringify(group)).replace(/'/g, '%27');
    const role = [category.label, group.roleType].filter((label, i) => label && (!i || (label !== '联系人' && label !== category.label))).join(' · ');
    const secondary = [group.organization, group.department].filter(Boolean).join(' · ');
    return `<article class="matter-person">
      <header><strong class="matter-copy">${esc(group.name || group.organization || role)}</strong>
        ${group.name || group.organization ? `<small>${esc(role)}</small>` : ''}
        ${pinned ? '<small>置顶</small>' : ''}
        ${group.name ? `<button type="button" class="btn contact-sync-icon" aria-label="同步通讯录" title="同步到 iCloud 通讯录" onclick="syncContactToICloud(this, '${encoded}')">${contactSyncIcon()}</button>` : ''}
      </header>
      ${[group.name ? secondary : group.department, group.phone, group.email, group.notes].filter(Boolean).map(value =>
        `<div class="matter-copy">${esc(value)}</div>`).join('')}
    </article>`;
  }).join('');
  return `<section class="matter-block"><h3>${caseDetailIcon('contacts')}联系方式</h3>
    <div class="matter-people" data-contact-case-id="${Number(item.case_id || 0)}">${cards}</div></section>`;
}

function seriesAgendaHtml(event) {
  const entries = event.group_items || [];
  const hearing = event.item_type === 'hearing';
  return `<div class="matter-sheet">
    <section class="matter-block matter-summary">
      <div class="matter-heading"><h3 class="matter-copy">${esc(event.series_title || event.title)}</h3></div>
      <div class="matter-series-date">${esc(event.group_date)}<span>${entries.length} 项</span></div>
      ${entries.map(entry => `<article class="matter-agenda">
        <div><time class="matter-copy" title="${esc(fmt(entry.due_at))}">${esc(fmt(entry.due_at).slice(11) || '全天')}</time><small>${esc(entry.event_type)}</small></div>
        <div><h4 class="matter-copy">${esc([entry.series_code, entry.child_display_name].filter(Boolean).join('  '))}</h4>
          ${entry.detail ? `<p class="matter-copy">${esc(calendarEventDetailText(entry))}</p>` : ''}
          ${hearing ? `<div class="series-group-contact-slot" data-contact-case-id="${Number(entry.case_id || 0)}"></div>` : ''}
        </div>
      </article>`).join('')}
    </section>
  </div>`;
}
