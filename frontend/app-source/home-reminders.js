
/* ─────────────────────────────────────────────
   首页提醒中心
───────────────────────────────────────────── */
const HOME_REMINDER_REFRESH_MS = 30000;
const HOME_REMINDER_OFFLINE_SNAPSHOT_KEY = 'legal_kb_home_reminder_snapshot_v1';
let homeReminderRefreshTimer = null;
let homeReminderRequest = null;
let homeReminderItems = [];
let homeReminderVersion = '';
let homeReminderPopupOpen = false;
let homeReminderPopupTrigger = null;
let homeReminderScrollTimer = null;
let homeReminderListVisible = false;
let homeReminderPointerInside = false;
let homeReminderMotionPreference = null;
let homeReminderPopupTab = 'overview';
let homeReminderPage = 0;
let homeReminderOffline = false;
const HOME_PRESERVATION_RENEWALS = 'preservationRenewals';
const HOME_AUTOMATION_TYPES = ['autoHearings', 'autoDeliveries'];
const HOME_REMINDER_ORDER = [...HOME_AUTOMATION_TYPES, HOME_PRESERVATION_RENEWALS, 'hearings', 'todos', 'preservations', 'appeals', 'judicialMessages', 'mail'];
const HOME_REMINDER_COUNT_KEYS = { preservationRenewals: 'preservation_renewals', judicialMessages: 'judicial_messages', mail: 'mails' };
// 浮窗优先展示日程和期限，首页摘要保持原有顺序。
const HOME_REMINDER_TABS = {
  preservationRenewals: { label: '保全续封', icon: 'M12 3 4 6v5c0 5 3 8 8 10 5-2 8-5 8-10V6z M8 12h8m-4-4v8' },
  hearings: { label: '开庭', icon: 'M3 8h18 M7 3v4M17 3v4 M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2 M7 13h3m-3 4h6' },
  todos: { label: '待办', icon: 'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2 M7 12l3 3 7-7' },
  preservations: { label: '保全到期', icon: 'M12 3 4 6v5c0 5 3 8 8 10 5-2 8-5 8-10V6z M8 12l3 3 5-6' },
  appeals: { label: '上诉/异议期', icon: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M12 7v5l3 2' },
  autoHearings: { label: '新增开庭', icon: 'M3 8h18 M7 3v4M17 3v4 M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2 M9 15h6m-3-3v6' },
  autoDeliveries: { label: '文书归档', icon: 'M3 4h18v5H3z M5 9v11h14V9 M10 13h4' },
  judicialMessages: { label: '司法短信', icon: 'M5 4h14q2 0 2 2v9q0 2-2 2H9l-5 4v-4q-1 0-1-2V6q0-2 2-2 M8 9h8m-8 4h5' },
  mail: { label: '未读邮件', icon: 'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2 M3 6l9 7 9-7' },
};
const HOME_REMINDER_PAGE_SIZE = 20;

function positionHomeReminderPopup() {
  if (!homeReminderPopupOpen) return;
  const anchor = document.querySelector('.kb-reminder-heading');
  const popup = $('reminder-popup');
  if (!anchor || !popup) return;
  const rect = anchor.getBoundingClientRect();
  const edge = 16;
  const width = Math.min(680, window.innerWidth - edge * 2);
  // 从标题栏下方展开，给列表预留空间，切换分类时保持标签位置不动。
  const maxHeight = Math.min(620, window.innerHeight - edge * 2);
  const reserved = window.innerWidth <= 760 ? maxHeight : Math.min(480, maxHeight);
  const top = Math.max(edge, Math.min(rect.bottom + 4, window.innerHeight - reserved - edge));
  popup.style.width = `${width}px`;
  popup.style.maxHeight = `${Math.min(maxHeight, window.innerHeight - top - edge)}px`;
  popup.style.right = `${Math.max(edge, Math.min(window.innerWidth - width - edge, window.innerWidth - rect.right))}px`;
  popup.style.top = `${top}px`;
}

function closeHomeReminderPopup({ restoreFocus = false } = {}) {
  const popup = $('reminder-popup');
  if (!popup || !homeReminderPopupOpen) return;
  homeReminderPopupOpen = false;
  popup.classList.remove('is-open');
  $('reminder-trigger')?.setAttribute('aria-expanded', 'false');
  popup.setAttribute('aria-hidden', 'true');
  if (restoreFocus) {
    const trigger = homeReminderPopupTrigger?.isConnected ? homeReminderPopupTrigger : $('reminder-trigger');
    trigger?.focus({ preventScroll: true });
  }
  homeReminderPopupTrigger = null;
  updateHomeReminderAutoScroll();
}

function toggleHomeReminderPopup(event) {
  event?.preventDefault();
  event?.stopPropagation();
  if (homeReminderPopupOpen) return closeHomeReminderPopup({ restoreFocus: true });
  const popup = $('reminder-popup');
  if (!popup) return;
  homeReminderPopupOpen = true;
  updateHomeReminderAutoScroll();
  homeReminderPopupTrigger = event?.currentTarget || $('reminder-trigger');
  homeReminderPopupTab = homeReminderPopupTrigger.dataset.reminderPopupSummary || 'overview';
  homeReminderPage = 0;
  positionHomeReminderPopup();
  popup.classList.add('is-open');
  renderHomeReminderPopup();
  $('reminder-popup-groups').scrollTop = 0;
  $('reminder-trigger')?.setAttribute('aria-expanded', 'true');
  popup.setAttribute('aria-hidden', 'false');
  focusHomeReminderTab();
  loadHomeReminderCenter();
}

function focusHomeReminderTab() {
  const popup = $('reminder-popup');
  const tab = popup.querySelector('[aria-selected="true"]');
  (tab || popup.querySelector('.kb-reminder-popup-close')).focus({ preventScroll: true });
  tab?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
}

function selectHomeReminderTab(type) {
  if (type !== homeReminderPopupTab) {
    homeReminderPopupTab = type;
    homeReminderPage = 0;
    renderHomeReminderPopup();
    $('reminder-popup-groups').scrollTop = 0;
  }
  focusHomeReminderTab();
}

function handleHomeReminderTabKey(event) {
  if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
  const tabs = Array.from(event.currentTarget.children);
  const index = tabs.indexOf(event.target);
  if (index < 0) return;
  event.preventDefault();
  const next = event.key === 'Home' ? 0 : event.key === 'End' ? tabs.length - 1
    : (index + (event.key === 'ArrowRight' ? 1 : -1) + tabs.length) % tabs.length;
  selectHomeReminderTab(tabs[next].dataset.reminderTab);
}

function homeReminderTime(item) {
  const prefix = item.type === HOME_PRESERVATION_RENEWALS ? '到期 ' : item.type === 'autoDeliveries' ? '归档 ' : '';
  return `<time>${prefix}${escapeHtml(formatHomeReminderTime(item.due_at))}</time>`;
}

function renderHomeReminderRow(item, index, overview) {
  const renewal = item.type === HOME_PRESERVATION_RENEWALS;
  const automated = HOME_AUTOMATION_TYPES.includes(item.type);
  const hearing = item.type === 'autoHearings';
  const generated = item.renewal_status === 'generated';
  const title = escapeHtml(item.title || '未命名事项');
  let summary = item.summary === item.title || item.summary === item.label ? '' : item.summary;
  let files = '';
  let actions = '';
  if (renewal) {
    summary ||= generated ? '续封申请书已自动保存至案件文件夹，请核对后及时签字并邮寄。' : '请查看保全记录并处理续封申请。';
    const names = (Array.isArray(item.renewal_files) ? item.renewal_files : [item.renewal_file]).filter(file => typeof file === 'string' && file);
    files = names.map(file => `<p class="kb-reminder-file" title="案件文件夹 / ${escapeHtml(file)}">${ARTICLE_META_FILE_ICON}${escapeHtml(file)}</p>`).join('');
    const id = Number(item.target?.item_id || item.id || 0);
    if (names.length && id > 0 && canOpenHomeDeliveryFolder(homeReminderOffline)) {
      actions = `<button type="button" class="is-primary" data-reminder-renewal-folder="${id}">打开文件夹</button>`;
    }
    actions += `<button type="button" data-reminder-detail="${index}">查看保全</button>`;
  } else if (automated) {
    const result = hearing ? '已自动添加开庭' : summary || `已归档 ${Number(item.file_count)} 份文书`;
    summary = [item.source_label, result, hearing && summary].filter(Boolean).join(' · ');
    if (item.delivery_files?.length) {
      const names = item.delivery_files;
      const more = item.file_count > names.length ? ` 等 ${item.file_count} 份` : '';
      files = `<p class="kb-reminder-file">${ARTICLE_META_FILE_ICON}<span>${escapeHtml(names.join('、') + more)}</span></p>`;
    }
    if (hearing || canOpenHomeDeliveryFolder(homeReminderOffline)) {
      actions = `<button type="button" class="is-primary" data-reminder-detail="${index}">${hearing ? '查看开庭' : '打开文件夹'}</button>`;
    }
    if (!homeReminderOffline) actions += `<button type="button" data-reminder-notice-dismiss="${Number(item.id)}">知道了</button>`;
  }
  const pending = renewal && !generated ? '<b>续封申请书待处理</b>' : '';
  const content = `<span class="kb-reminder-row-title">
      <strong title="${title}">${title}</strong>
      ${overview ? '' : homeReminderTime(item)}
    </span>
    ${summary ? `<span class="kb-reminder-row-summary">${pending}${escapeHtml(summary)}</span>` : ''}`;
  if (!renewal && !automated) {
    return `<button type="button" class="kb-reminder-popup-row" data-reminder-detail="${index}" title="打开${title}">${content}</button>`;
  }
  return `<article class="kb-reminder-popup-row">
    ${content}
    ${files}
    ${actions ? `<div class="kb-reminder-actions">${actions}</div>` : ''}
  </article>`;
}

function bindHomeReminderDetails(host) {
  host.querySelectorAll('[data-reminder-detail]').forEach(button => button.addEventListener('click', () => {
    const item = homeReminderItems[Number(button.dataset.reminderDetail)];
    if (item?.target?.kind !== 'deliveryFolder') closeHomeReminderPopup();
    openHomeReminderItem(item);
  }));
  host.querySelectorAll('[data-reminder-notice-dismiss]').forEach(button => button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      await apiFetch(`/api/case-manager/judicial-automation/notices/${button.dataset.reminderNoticeDismiss}/dismiss`, { method: 'POST' });
      await loadHomeReminderCenter({ afterDismiss: true });
      if (homeReminderPopupOpen && document.activeElement === document.body) focusHomeReminderTab();
    } catch (error) {
      showToast(error.message || '提醒状态更新失败', 'error');
    } finally {
      button.disabled = false;
    }
  }));
  host.querySelectorAll('[data-reminder-renewal-folder]').forEach(button => button.addEventListener('click', async () => {
    button.disabled = true;
    try {
      await apiFetch(`/api/case-manager/preservations/${button.dataset.reminderRenewalFolder}/renewal/open-folder`, { method: 'POST' });
    } catch (error) {
      showToast(error.message || '案件文件夹打开失败', 'error');
    } finally {
      button.disabled = false;
    }
  }));
}

function canOpenHomeDeliveryFolder(offline) {
  return !offline && ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
}

function renderHomeReminderGroup(type, entries, overview) {
  const { label, icon } = HOME_REMINDER_TABS[type];
  if (overview) {
    const { item, index } = entries[0];
    const extra = entries.length - 1;
    return `<section class="kb-reminder-popup-group" aria-label="${label}">
      <div class="kb-reminder-group-label">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="${icon}"/></svg>${label}
        ${extra ? `<button type="button" data-reminder-tab="${type}" aria-label="查看${label}其余 ${extra} 条">另有 ${extra} 条 <span aria-hidden="true">›</span></button>` : ''}
        ${homeReminderTime(item)}
      </div>
      ${renderHomeReminderRow(item, index, true)}
    </section>`;
  }
  const pages = Math.ceil(entries.length / HOME_REMINDER_PAGE_SIZE);
  homeReminderPage = Math.min(homeReminderPage, pages - 1);
  const start = homeReminderPage * HOME_REMINDER_PAGE_SIZE;
  const rows = entries.slice(start, start + HOME_REMINDER_PAGE_SIZE);
  const renewal = type === HOME_PRESERVATION_RENEWALS;
  const showAll = !HOME_AUTOMATION_TYPES.includes(type) && (!renewal || entries.length > 1);
  return `<section class="kb-reminder-popup-group" aria-label="${label}">
    ${type === 'mail' ? '<p class="kb-reminder-file">每个收件箱取最近 50 封未读邮件，仅显示主题含中文的邮件。</p>' : ''}
    ${rows.map(({ item, index }) => renderHomeReminderRow(item, index, false)).join('')}
    ${pages > 1 ? `<div class="kb-reminder-paging">
      <button type="button" data-reminder-page="${homeReminderPage - 1}" ${homeReminderPage ? '' : 'disabled'}>上一页</button>
      <span>${homeReminderPage + 1} / ${pages}</span>
      <button type="button" data-reminder-page="${homeReminderPage + 1}" ${homeReminderPage + 1 === pages ? 'disabled' : ''}>下一页</button>
    </div>` : ''}
    ${showAll ? `<button type="button" class="kb-reminder-view-all" data-reminder-group="${type}">查看全部${renewal ? '保全' : label} <span aria-hidden="true">↗</span></button>` : ''}
  </section>`;
}

function renderHomeReminderPopup() {
  const host = $('reminder-popup-groups');
  const tabs = $('reminder-tabs');
  const tabFocused = tabs.contains(document.activeElement);
  const grouped = new Map(Object.keys(HOME_REMINDER_TABS).map(type => [type, []]));
  homeReminderItems.forEach((item, index) => grouped.get(item.type)?.push({ item, index }));
  const types = [...grouped.keys()].filter(type => grouped.get(type).length);
  const choices = types.length > 1 ? ['overview', ...types] : types;
  if (!choices.includes(homeReminderPopupTab)) {
    homeReminderPopupTab = choices[0] || 'overview';
    homeReminderPage = 0;
    host.scrollTop = 0;
  }
  const overview = homeReminderPopupTab === 'overview';
  const total = types.reduce((sum, type) => sum + grouped.get(type).length, 0);
  $('reminder-popup-count').textContent = total ? `共 ${total} 条` : '';
  tabs.innerHTML = choices.map(type => {
    const selected = type === homeReminderPopupTab;
    const label = type === 'overview' ? '概览' : `${HOME_REMINDER_TABS[type].label} <span>${grouped.get(type).length}</span>`;
    return `<button type="button" role="tab" id="reminder-tab-${type}" data-reminder-tab="${type}"
      aria-selected="${selected}" aria-controls="reminder-popup-groups" tabindex="${selected ? 0 : -1}">${label}</button>`;
  }).join('');
  if (total) host.setAttribute('aria-labelledby', `reminder-tab-${homeReminderPopupTab}`);
  else host.removeAttribute('aria-labelledby');
  host.innerHTML = (overview ? types : [homeReminderPopupTab])
    .map(type => renderHomeReminderGroup(type, grouped.get(type), overview)).join('')
    || '<div class="kb-reminder-popup-empty">近两周没有待办到期，也没有新的未读提醒。</div>';
  bindHomeReminderDetails(host);
  host.querySelector('[data-reminder-group]')?.addEventListener('click', () => {
    const { item } = grouped.get(homeReminderPopupTab)[0];
    closeHomeReminderPopup();
    openHomeReminderItem({ ...item, id: 0, target: { ...item.target, item_id: 0, uid: '' } });
  });
  if (tabFocused) focusHomeReminderTab();
}

function readHomeReminderOfflineSnapshot() {
  try {
    const snapshot = JSON.parse(localStorage.getItem(HOME_REMINDER_OFFLINE_SNAPSHOT_KEY) || 'null');
    if (!Array.isArray(snapshot?.items)) return null;
    return { ...snapshot, items: snapshot.items.filter(item => item.type !== 'mail'),
      counts: { ...snapshot.counts, mails: 0 }, version: '' };
  } catch (error) {
    return null;
  }
}

function saveHomeReminderOfflineSnapshot(data) {
  if (!Array.isArray(data?.items)) return;
  try {
    localStorage.setItem(HOME_REMINDER_OFFLINE_SNAPSHOT_KEY, JSON.stringify({
      items: data.items.filter(item => item.type !== 'mail').map(({ delivery_files, ...item }) => item),
      counts: { ...data.counts, mails: 0 },
      saved_at: new Date().toISOString(),
    }));
  } catch (error) { /* Safari 本地储存空间不足时，保留当前内存中的提醒 */ }
}

function formatHomeReminderTime(value) {
  const text = String(value || '').trim();
  if (!text) return '待确定';
  const match = text.match(/^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}:\d{2}))?/);
  if (!match) return text.slice(0, 16);
  return `${match[2]}-${match[3]}${match[4] ? ` ${match[4]}` : ''}`;
}

function reminderCenterCountLabel(item, counts) {
  const count = Number(counts?.[HOME_REMINDER_COUNT_KEYS[item.type] || item.type] || 0);
  return count > 1 ? `+${count - 1}` : '';
}

function setHomeReminderStatus({ offline = false, savedAt = '', mailStatus = '' } = {}) {
  const badge = document.querySelector('.kb-reminder-live');
  if (!badge) return;
  badge.classList.toggle('is-offline', offline);
  const label = offline ? `离线 · ${formatOfflineCacheTime(savedAt)}` : mailStatus || '实时';
  badge.innerHTML = `<i></i>${escapeHtml(label)}`;
  badge.title = offline ? '显示本机保存的最后一次提醒事项' : mailStatus ? '本地提醒已更新' : '每 30 秒刷新一次';
  const empty = document.querySelector('[data-home-reminder-empty]');
  if (empty) empty.textContent = mailStatus ? '近两周没有到期事项。' : '近两周没有待办到期，也没有新的未读提醒。';
}

// The case page reads only the already visible judicial mail headers, never an
// offline snapshot. The notification carries no sender, subject or mailbox key.
function caseHomeMailReminders() {
  return homeReminderOffline ? [] : homeReminderItems.filter(item => item.type === 'mail' && item.judicial);
}

function renderHomeReminderCenter(data, { offline = false, savedAt = '', mailStatus = '' } = {}) {
  const list = $('reminder-center-list');
  if (!list) return;
  const focused = document.activeElement;
  const focusedItem = homeReminderItems[focused?.dataset.reminderDetail];
  const focusHost = list.contains(focused) ? list : $('reminder-popup-groups');
  const previousMail = caseHomeMailReminders();
  homeReminderItems = Array.isArray(data?.items) ? data.items : [];
  homeReminderOffline = offline;
  if (JSON.stringify(previousMail) !== JSON.stringify(caseHomeMailReminders())) {
    const active = tabState.tabs.find(tab => tab.id === tabState.activeTabId && tab.type === TAB_TYPES.CASE_MANAGER);
    if (active) $(active.id)?.querySelector('iframe')?.contentWindow?.postMessage({ type: 'apex:case-mail-updated', version: 1 }, location.origin);
  }
  if (homeReminderPopupOpen) renderHomeReminderPopup();
  if (!homeReminderItems.length) {
    list.innerHTML = '<div class="kb-reminder-empty" data-home-reminder-empty></div>';
    setHomeReminderStatus({ offline, savedAt, mailStatus });
    updateHomeReminderAutoScroll();
    return;
  }
  const firstByType = new Map();
  homeReminderItems.forEach(item => {
    if (!firstByType.has(item.type)) firstByType.set(item.type, item);
  });
  const visibleItems = HOME_REMINDER_ORDER.map(type => firstByType.get(type)).filter(Boolean);
  const counts = { ...data?.counts, preservations: homeReminderItems.filter(item => item.type === 'preservations').length };
  list.innerHTML = visibleItems.map(item => {
    const extra = reminderCenterCountLabel(item, counts);
    const renewal = item.type === HOME_PRESERVATION_RENEWALS;
    const automated = HOME_AUTOMATION_TYPES.includes(item.type);
    const generated = item.renewal_status === 'generated';
    const delivery = item.type === 'autoDeliveries';
    const label = renewal ? (generated ? '续封已生成' : '续封待处理') : item.label || '提醒';
    const title = renewal ? item.summary || label : delivery ? `${item.title} · ${item.summary}` : `打开${label}详情`;
    const popupSummary = renewal || (delivery && !canOpenHomeDeliveryFolder(offline));
    const action = popupSummary ? `${renewal ? 'data-reminder-renewal-summary ' : ''}data-reminder-popup-summary="${item.type}" aria-haspopup="dialog" aria-controls="reminder-popup"` : `data-reminder-detail="${homeReminderItems.indexOf(item)}"`;
    const time = delivery ? `${item.file_count} 份` : formatHomeReminderTime(item.due_at);
    return `<button class="kb-reminder-item${renewal ? ` is-renewal${generated ? '' : ' is-pending'}` : ''}${automated ? ' is-automation' : ''}" type="button" ${action} title="${escapeHtml(title)}">
      <span class="kb-reminder-kind kind-${escapeHtml(item.type)}">${escapeHtml(label)}</span>
      <span class="kb-reminder-copy"><strong>${escapeHtml(item.title || '未命名事项')}</strong></span>
      <span class="kb-reminder-time">${escapeHtml(time)}${extra ? `<b>${extra}</b>` : ''}</span>
    </button>`;
  }).join('');
  setHomeReminderStatus({ offline, savedAt, mailStatus });
  list.querySelectorAll('[data-reminder-popup-summary]').forEach(button => button.addEventListener('click', toggleHomeReminderPopup));
  bindHomeReminderDetails(list);
  if (focusedItem && !focused.isConnected) {
    const index = homeReminderItems.findIndex(item => item.type === focusedItem.type && item.id === focusedItem.id &&
      item.target?.cache_scope === focusedItem.target?.cache_scope);
    if (index >= 0) focusHost?.querySelector(`[data-reminder-detail="${index}"]`)?.focus({ preventScroll: true });
  }
  requestAnimationFrame(updateHomeReminderAutoScroll);
}

function updateHomeReminderAutoScroll() {
  window.clearInterval(homeReminderScrollTimer);
  homeReminderScrollTimer = null;
  const list = $('reminder-center-list');
  if (!list || !homeReminderListVisible || document.hidden || tabState.activeTabId !== 'main' || homeReminderPointerInside ||
      homeReminderPopupOpen || list.closest('.kb-reminder-center')?.contains(document.activeElement) || homeReminderMotionPreference?.matches ||
      list.scrollHeight <= list.clientHeight + 1) return;
  homeReminderScrollTimer = window.setInterval(() => {
    if (document.hidden || tabState.activeTabId !== 'main') {
      window.clearInterval(homeReminderScrollTimer);
      homeReminderScrollTimer = null;
      return;
    }
    const maxScroll = list.scrollHeight - list.clientHeight;
    if (maxScroll <= 1) return updateHomeReminderAutoScroll();
    const rowHeight = list.querySelector('.kb-reminder-item')?.getBoundingClientRect().height || 27;
    list.scrollTo({ top: list.scrollTop >= maxScroll - 1 ? 0 : Math.min(maxScroll, list.scrollTop + rowHeight), behavior: 'smooth' });
  }, 5000);
}

function applyHomeReminderPayload(data, { mailStatus = '', saveSnapshot = true } = {}) {
  if (!mailStatus && data.mail_errors?.length) mailStatus = '邮件未完全更新';
  if (data.version && data.version === homeReminderVersion) {
    setHomeReminderStatus({ mailStatus });
    return;
  }
  homeReminderVersion = data.version || '';
  renderHomeReminderCenter(data, { mailStatus });
  if (saveSnapshot) saveHomeReminderOfflineSnapshot(data);
}

async function loadHomeReminderCenter({ afterDismiss = false } = {}) {
  if (!$('reminder-center-list') || (homeReminderRequest && !afterDismiss)) return;
  // A pending mail stream still carries the pre-dismissal local preview.
  homeReminderRequest?.abort();
  const controller = new AbortController();
  homeReminderRequest = controller;
  const timeout = setTimeout(() => controller.abort(), apiTimeoutFor('GET', false, false));
  let preview;
  try {
    const response = await fetch(`${API_BASE}/api/home/reminder-center`, {
      signal: controller.signal,
      headers: { Accept: window.ReadableStream ? 'application/x-ndjson, application/json' : 'application/json' },
    });
    if (!response.ok) throw new Error('无法读取提醒');
    noteServerSuccess();
    if (!response.headers.get('content-type')?.includes('application/x-ndjson')) {
      const data = await response.json();
      if (homeReminderRequest === controller) applyHomeReminderPayload(data);
      return;
    }
    for await (const event of readNdjson(response)) {
      if (homeReminderRequest !== controller) return;
      if (event.local) {
        preview = event.local;
        applyHomeReminderPayload(preview, { mailStatus: '邮件更新中' });
      } else if (preview && Array.isArray(event.mail)) {
        applyHomeReminderPayload({
          ...preview,
          items: preview.items.filter(item => item.type !== 'mail').concat(event.mail),
          counts: { ...preview.counts, mails: event.mail.length },
          mail_errors: event.mail_errors,
          version: event.version,
        }, { mailStatus: event.mail_pending ? '邮件待更新' : '', saveSnapshot: false });
        return;
      }
    }
    throw new Error('邮件提醒更新未完成');
  } catch (e) {
    if (homeReminderRequest !== controller) return;
    const list = $('reminder-center-list');
    const snapshot = readHomeReminderOfflineSnapshot();
    if (preview) {
      setHomeReminderStatus({ mailStatus: '邮件待更新' });
    } else if (list && !homeReminderItems.length && snapshot) {
      homeReminderVersion = snapshot.version || homeReminderVersion;
      renderHomeReminderCenter(snapshot, { offline: true, savedAt: snapshot.saved_at });
    } else if (list && !homeReminderItems.length && serverConnectionOnline === false) {
      setHomeReminderStatus({ offline: true });
      list.innerHTML = '<div class="kb-reminder-empty">尚无已保存的提醒记录。</div>';
    }
  } finally {
    clearTimeout(timeout);
    if (homeReminderRequest === controller) homeReminderRequest = null;
  }
}

function sendToCaseManagerReminder(item) {
  openCaseManagerTab();
  const tab = tabState.tabs.find(entry => entry.id === tabState.activeTabId && entry.type === TAB_TYPES.CASE_MANAGER);
  const frame = tab ? document.getElementById(tab.id)?.querySelector('iframe') : null;
  if (!frame) return;
  const message = {
    type: 'openHomeReminderItem',
    view: item.target?.view || item.type,
    itemId: Number(item.target?.item_id || item.id || 0),
  };
  const send = () => frame.contentWindow?.postMessage(message, location.origin);
  send();
  frame.addEventListener('load', send, { once: true });
}

function sendToMailReminder(item, caseSource = null) {
  const originTab = caseSource && getCaseManagerTabForMessageSource(caseSource);
  const fromInbox = originTab && originTab.id === tabState.activeTabId;
  const account = ['qq_mail', 'qq_exmail', 'netease_exmail'].includes(item.target?.account)
    ? item.target.account : 'qq_mail';
  if (account === 'qq_exmail') openQqExmailTab();
  else if (account === 'netease_exmail') openNeteaseExmailTab();
  else openQqMailTab();
  const type = account === 'qq_exmail'
    ? TAB_TYPES.QQ_EXMAIL
    : account === 'netease_exmail' ? TAB_TYPES.NETEASE_EXMAIL : TAB_TYPES.QQ_MAIL;
  const tab = tabState.tabs.find(entry => entry.id === tabState.activeTabId && entry.type === type);
  const frame = tab ? document.getElementById(tab.id)?.querySelector('iframe') : null;
  if (!frame) return;
  // Bound to this visit only. Never persist a reminder target in the tab snapshot.
  frame.caseInboxTabId = fromInbox ? originTab.id : null;
  if (!item.target?.uid) return;
  const send = () => frame.contentWindow?.postMessage({
    type: 'openHomeReminderMail', uid: item.target.uid, cache_scope: item.target.cache_scope,
  }, location.origin);
  if (frame.contentDocument?.URL !== 'about:blank' && frame.contentDocument?.readyState === 'complete') send();
  else frame.addEventListener('load', send, { once: true });
}

async function openHomeReminderItem(item) {
  if (!item?.target) return;
  if (item.target.kind === 'mail') sendToMailReminder(item);
  else if (item.target.kind === 'deliveryFolder') {
    try {
      await apiFetch(`/api/case-manager/judicial-automation/notices/${Number(item.target.notice_id)}/open-folder`, { method: 'POST' });
    } catch (error) {
      showToast(error.message || '送达归档文件夹打开失败', 'error');
    }
  }
  else sendToCaseManagerReminder(item);
}

function initHomeReminderCenter() {
  // 独立浮窗避开首页卡片裁剪，层级低于设置等模态窗口。
  const popup = $('reminder-popup');
  const list = $('reminder-center-list');
  if (list) {
    homeReminderMotionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
    homeReminderMotionPreference.addEventListener('change', updateHomeReminderAutoScroll);
    const center = list.closest('.kb-reminder-center');
    center.addEventListener('mouseenter', () => { homeReminderPointerInside = true; updateHomeReminderAutoScroll(); });
    center.addEventListener('mouseleave', () => { homeReminderPointerInside = false; updateHomeReminderAutoScroll(); });
    center.addEventListener('focusin', updateHomeReminderAutoScroll);
    center.addEventListener('focusout', () => requestAnimationFrame(updateHomeReminderAutoScroll));
    new IntersectionObserver(entries => {
      homeReminderListVisible = entries[0].isIntersecting;
      updateHomeReminderAutoScroll();
    }).observe(list);
    new ResizeObserver(updateHomeReminderAutoScroll).observe(list);
    document.addEventListener('visibilitychange', updateHomeReminderAutoScroll);
  }
  if (popup && popup.parentElement !== document.body) document.body.appendChild(popup);
  $('reminder-tabs')?.addEventListener('keydown', handleHomeReminderTabKey);
  popup?.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (button?.dataset.reminderTab) selectHomeReminderTab(button.dataset.reminderTab);
    if (button?.dataset.reminderPage) {
      homeReminderPage = Number(button.dataset.reminderPage);
      renderHomeReminderPopup();
      const host = $('reminder-popup-groups');
      host.scrollTop = 0;
      host.focus({ preventScroll: true });
    }
  });
  document.addEventListener('click', event => {
    if (homeReminderPopupOpen && !$('reminder-popup')?.contains(event.target) && !homeReminderPopupTrigger?.contains(event.target) && !$('reminder-trigger')?.contains(event.target)) closeHomeReminderPopup();
  }, true);
  document.addEventListener('keydown', event => {
    if (homeReminderPopupOpen && event.key === 'Escape') closeHomeReminderPopup({ restoreFocus: true });
  });
  window.addEventListener('resize', positionHomeReminderPopup);
  document.addEventListener('scroll', event => {
    if (homeReminderPopupOpen && !popup.contains(event.target)) positionHomeReminderPopup();
  }, true);
  const cached = readHomeReminderOfflineSnapshot();
  if (cached && !homeReminderItems.length) {
    homeReminderVersion = cached.version || homeReminderVersion;
    renderHomeReminderCenter(cached, { offline: serverConnectionOnline === false, savedAt: cached.saved_at });
  }
  loadHomeReminderCenter();
  if (homeReminderRefreshTimer) window.clearInterval(homeReminderRefreshTimer);
  homeReminderRefreshTimer = window.setInterval(() => {
    if (!document.hidden && (tabState.activeTabId === 'main' || $(tabState.activeTabId)?.classList.contains('case-home-page'))) {
      loadHomeReminderCenter();
    }
  }, HOME_REMINDER_REFRESH_MS);
  window.addEventListener('focus', loadHomeReminderCenter);
}
