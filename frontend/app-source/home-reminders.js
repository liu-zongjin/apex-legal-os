
/* ─────────────────────────────────────────────
   首页提醒中心
───────────────────────────────────────────── */
const HOME_REMINDER_REFRESH_MS = 30000;
const HOME_REMINDER_OFFLINE_SNAPSHOT_KEY = 'legal_kb_home_reminder_snapshot_v1';
let homeReminderRefreshTimer = null;
let homeReminderLoading = false;
let homeReminderItems = [];
let homeReminderVersion = '';
let homeReminderPopupOpen = false;
let homeReminderPopupTrigger = null;
const HOME_PRESERVATION_RENEWALS = 'preservationRenewals';
const HOME_AUTOMATION_TYPES = ['autoHearings', 'autoDeliveries'];
const HOME_REMINDER_ORDER = [...HOME_AUTOMATION_TYPES, HOME_PRESERVATION_RENEWALS, 'hearings', 'todos', 'preservations', 'appeals', 'judicialMessages', 'mail'];
const HOME_REMINDER_COUNT_KEYS = { preservationRenewals: 'preservation_renewals', judicialMessages: 'judicial_messages', mail: 'mails' };
const HOME_RENEWAL_POPUP_LIMIT = 8;

function positionHomeReminderPopup() {
  if (!homeReminderPopupOpen) return;
  const anchor = $('reminder-center-title');
  const popup = $('reminder-popup');
  if (!anchor || !popup) return;
  const rect = anchor.getBoundingClientRect();
  const edge = 16;
  const width = Math.min(680, window.innerWidth - edge * 2);
  const groups = new Set(homeReminderItems.map(item => item.type).filter(type => HOME_REMINDER_ORDER.includes(type)));
  const renewalRows = groups.delete(HOME_PRESERVATION_RENEWALS) ? 1 : 0;
  const columns = window.innerWidth <= 760 ? 1 : 2;
  const contentHeight = 94 + Math.max(1, renewalRows + Math.ceil(groups.size / columns)) * 270;
  const height = Math.min(contentHeight, 620, window.innerHeight - edge * 2);
  popup.style.width = `${width}px`;
  popup.style.height = `${height}px`;
  popup.style.right = `${Math.max(edge, Math.min(window.innerWidth - width - edge, window.innerWidth - rect.right))}px`;
  popup.style.top = `${Math.max(edge, Math.min(rect.bottom + 8, window.innerHeight - height - edge))}px`;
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
}

function toggleHomeReminderPopup(event) {
  event?.preventDefault();
  event?.stopPropagation();
  if (homeReminderPopupOpen) return closeHomeReminderPopup({ restoreFocus: true });
  const popup = $('reminder-popup');
  if (!popup) return;
  homeReminderPopupOpen = true;
  homeReminderPopupTrigger = event?.currentTarget || $('reminder-trigger');
  positionHomeReminderPopup();
  popup.classList.add('is-open');
  $('reminder-trigger')?.setAttribute('aria-expanded', 'true');
  popup.setAttribute('aria-hidden', 'false');
  popup.querySelector('.kb-reminder-popup-close')?.focus({ preventScroll: true });
  loadHomeReminderCenter();
}

function renderHomePreservationRenewal(item, index, { offline = false } = {}) {
  const generated = item.renewal_status === 'generated';
  const title = escapeHtml(item.title || '未命名案件');
  const status = generated ? '续封申请书已生成' : '续封申请书待处理';
  const summary = escapeHtml(item.summary || (generated
    ? '财产保全即将到期，续封申请书已自动保存至案件文件夹，请核对后及时签字并邮寄。'
    : '财产保全即将到期，请查看保全记录并处理续封申请。'));
  const files = (Array.isArray(item.renewal_files) ? item.renewal_files : [item.renewal_file]).filter(file => typeof file === 'string' && file);
  const itemId = Number(item.target?.item_id || item.id || 0);
  const canOpenFolder = files.length && itemId > 0 && !offline && ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
  return `<article class="kb-reminder-renewal${generated ? '' : ' is-pending'}">
    <div class="kb-reminder-renewal-heading"><strong>${status}</strong><time datetime="${escapeHtml(item.due_at || '')}">到期 ${escapeHtml(formatHomeReminderTime(item.due_at))}</time></div>
    <div class="kb-reminder-renewal-case" title="${title}">${title}</div>
    <p class="kb-reminder-renewal-summary" title="${summary}">${summary}</p>
    ${files.map(file => `<p class="kb-reminder-renewal-file">案件文件夹 / ${escapeHtml(file)}</p>`).join('')}
    <div class="kb-reminder-renewal-actions">
      ${canOpenFolder ? `<button type="button" class="kb-reminder-renewal-action is-primary" data-reminder-renewal-folder="${itemId}">打开文件夹</button>` : ''}
      <button type="button" class="kb-reminder-renewal-action" data-reminder-detail="${index}">查看保全</button>
    </div>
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
      await loadHomeReminderCenter();
      $('reminder-popup')?.querySelector('.kb-reminder-popup-close')?.focus({ preventScroll: true });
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

function renderHomeAutomationNotice(item, index, { offline }) {
  const hearing = item.type === 'autoHearings';
  const caseTitle = escapeHtml(item.title || '未命名案件');
  const detail = hearing ? [formatHomeReminderTime(item.due_at), item.summary].filter(Boolean).join(' · ') : item.summary;
  const showAction = hearing || canOpenHomeDeliveryFolder(offline);
  return `<article class="kb-reminder-renewal kb-reminder-automation">
    <div class="kb-reminder-renewal-heading"><strong>${hearing ? '已自动识别并添加开庭' : `已自动下载并归档 ${Number(item.file_count)} 份文书`}</strong><time>${escapeHtml(item.source_label || '')}</time></div>
    <div class="kb-reminder-renewal-case" title="${caseTitle}">${caseTitle}</div>
    <p class="kb-reminder-renewal-summary">${escapeHtml(detail || '')}</p>
    <div class="kb-reminder-renewal-actions">
      ${showAction ? `<button type="button" class="kb-reminder-renewal-action is-primary" data-reminder-detail="${index}">${hearing ? '查看开庭' : '打开文件夹'}</button>` : ''}
      ${offline ? '' : `<button type="button" class="kb-reminder-renewal-action" data-reminder-notice-dismiss="${Number(item.id)}">知道了</button>`}
    </div>
  </article>`;
}

function renderHomeReminderPopup(counts = {}, { offline = false } = {}) {
  const host = $('reminder-popup-groups');
  if (!host) return;
  const grouped = new Map(HOME_REMINDER_ORDER.map(type => [type, []]));
  homeReminderItems.forEach((item, index) => grouped.get(item.type)?.push({ item, index }));
  for (const type of ['judicialMessages', 'mail']) {
    grouped.get(type).sort((left, right) => (Date.parse(right.item.due_at) || 0) - (Date.parse(left.item.due_at) || 0));
  }
  host.innerHTML = HOME_REMINDER_ORDER.map(type => {
    const entries = grouped.get(type);
    if (!entries.length) return '';
    const label = entries[0].item.label || '提醒';
    const count = type === 'preservations' ? entries.length : Number(counts[HOME_REMINDER_COUNT_KEYS[type] || type] || entries.length);
    if (HOME_AUTOMATION_TYPES.includes(type)) {
      return `<section class="kb-reminder-popup-group kb-reminder-popup-automation" aria-label="${escapeHtml(label)}">
        <div class="kb-reminder-popup-group-head"><strong>${escapeHtml(label)} <span>${count}</span></strong></div>
        ${entries.map(({ item, index }) => renderHomeAutomationNotice(item, index, { offline })).join('')}
      </section>`;
    }
    if (type === HOME_PRESERVATION_RENEWALS) {
      return `<section class="kb-reminder-popup-group kb-reminder-popup-renewals" aria-label="财产保全续封">
        <div class="kb-reminder-popup-group-head"><strong>财产保全续封 <span>${count}</span></strong>${count > HOME_RENEWAL_POPUP_LIMIT ? `<button type="button" data-reminder-group="${HOME_PRESERVATION_RENEWALS}">查看全部 <span aria-hidden="true">↗</span></button>` : ''}</div>
        ${entries.slice(0, HOME_RENEWAL_POPUP_LIMIT).map(({ item, index }) => renderHomePreservationRenewal(item, index, { offline })).join('')}
      </section>`;
    }
    return `<section class="kb-reminder-popup-group" aria-label="${escapeHtml(label)}">
      <div class="kb-reminder-popup-group-head"><strong class="kind-${escapeHtml(type)}">${escapeHtml(label)} <span>${count}</span></strong><button type="button" data-reminder-group="${escapeHtml(type)}" aria-label="查看全部${escapeHtml(label)}">查看全部 <span aria-hidden="true">↗</span></button></div>
      ${entries.slice(0, 4).map(({ item, index }) => `<button type="button" class="kb-reminder-popup-row" data-reminder-detail="${index}" title="打开${escapeHtml(item.title || label)}">
        <span class="kb-reminder-popup-row-copy"><strong>${escapeHtml(item.title || '未命名事项')}</strong><small>${escapeHtml(item.summary || label)}</small></span><time>${escapeHtml(formatHomeReminderTime(item.due_at))}</time>
      </button>`).join('')}
    </section>`;
  }).join('') || '<div class="kb-reminder-popup-empty">近两周没有待办到期，也没有新的未读提醒。</div>';
  bindHomeReminderDetails(host);
  host.querySelectorAll('[data-reminder-group]').forEach(button => button.addEventListener('click', () => {
    const item = grouped.get(button.dataset.reminderGroup)?.[0]?.item;
    if (!item) return;
    closeHomeReminderPopup();
    openHomeReminderItem({ ...item, id: 0, target: { ...item.target, item_id: 0, uid: '' } });
  }));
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
      items: data.items.filter(item => item.type !== 'mail'),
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

function setHomeReminderStatus({ offline = false, savedAt = '' } = {}) {
  const badge = document.querySelector('.kb-reminder-live');
  if (!badge) return;
  badge.classList.toggle('is-offline', offline);
  const label = offline ? `离线 · ${formatOfflineCacheTime(savedAt)}` : '实时';
  badge.innerHTML = `<i></i>${escapeHtml(label)}`;
  badge.title = offline ? '显示本机保存的最后一次提醒事项' : '每 30 秒刷新一次';
}

function renderHomeReminderCenter(data, { offline = false, savedAt = '' } = {}) {
  const list = $('reminder-center-list');
  if (!list) return;
  homeReminderItems = Array.isArray(data?.items) ? data.items : [];
  renderHomeReminderPopup(data?.counts, { offline });
  if (homeReminderPopupOpen) positionHomeReminderPopup();
  setHomeReminderStatus({ offline, savedAt });
  list.classList.remove('has-crowded-renewals');
  list.classList.remove('has-judicial-automation');
  if (!homeReminderItems.length) {
    list.innerHTML = '<div class="kb-reminder-empty">近两周没有待办到期，也没有新的未读提醒。</div>';
    return;
  }
  const firstByType = new Map();
  homeReminderItems.forEach(item => {
    if (!firstByType.has(item.type)) firstByType.set(item.type, item);
  });
  const visibleItems = HOME_REMINDER_ORDER.map(type => firstByType.get(type)).filter(Boolean);
  list.classList.toggle('has-crowded-renewals', firstByType.has(HOME_PRESERVATION_RENEWALS) && visibleItems.length >= 6);
  list.classList.toggle('has-judicial-automation', HOME_AUTOMATION_TYPES.some(type => firstByType.has(type)));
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
    const action = popupSummary ? `${renewal ? 'data-reminder-renewal-summary ' : ''}data-reminder-popup-summary aria-haspopup="dialog" aria-controls="reminder-popup"` : `data-reminder-detail="${homeReminderItems.indexOf(item)}"`;
    const time = delivery ? `${item.file_count} 份` : formatHomeReminderTime(item.due_at);
    return `<button class="kb-reminder-item${renewal ? ` is-renewal${generated ? '' : ' is-pending'}` : ''}${automated ? ' is-automation' : ''}" type="button" ${action} title="${escapeHtml(title)}">
      <span class="kb-reminder-kind kind-${escapeHtml(item.type)}">${escapeHtml(label)}</span>
      <span class="kb-reminder-copy"><strong>${escapeHtml(item.title || '未命名事项')}</strong></span>
      <span class="kb-reminder-time">${escapeHtml(time)}${extra ? `<b>${extra}</b>` : ''}</span>
    </button>`;
  }).join('');
  list.querySelectorAll('[data-reminder-popup-summary]').forEach(button => button.addEventListener('click', toggleHomeReminderPopup));
  bindHomeReminderDetails(list);
}

async function loadHomeReminderCenter() {
  if (homeReminderLoading || !$('reminder-center-list')) return;
  homeReminderLoading = true;
  try {
    const data = await apiFetch('/api/home/reminder-center');
    // The server returns a stable version for unchanged data. Avoid replacing the
    // whole reminder list during ordinary refreshes, which also preserves focus.
    if (data.version && data.version === homeReminderVersion && data.changed === false) {
      setHomeReminderStatus();
      return;
    }
    homeReminderVersion = data.version || '';
    renderHomeReminderCenter(data);
    saveHomeReminderOfflineSnapshot(data);
  } catch (e) {
    const list = $('reminder-center-list');
    const snapshot = readHomeReminderOfflineSnapshot();
    if (list && !homeReminderItems.length && snapshot) {
      homeReminderVersion = snapshot.version || homeReminderVersion;
      renderHomeReminderCenter(snapshot, { offline: true, savedAt: snapshot.saved_at });
    } else if (list && !homeReminderItems.length && serverConnectionOnline === false) {
      setHomeReminderStatus({ offline: true });
      list.innerHTML = '<div class="kb-reminder-empty">尚无已保存的提醒记录。</div>';
    }
  } finally {
    homeReminderLoading = false;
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

function sendToMailReminder(item) {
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
  if (!frame || !item.target?.uid) return;
  const send = () => frame.contentWindow?.postMessage({
    type: 'openHomeReminderMail', uid: item.target.uid, cache_scope: item.target.cache_scope,
  }, location.origin);
  send();
  frame.addEventListener('load', send, { once: true });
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
  if (popup && popup.parentElement !== document.body) document.body.appendChild(popup);
  document.addEventListener('click', event => {
    if (homeReminderPopupOpen && !$('reminder-popup')?.contains(event.target) && !homeReminderPopupTrigger?.contains(event.target) && !$('reminder-trigger')?.contains(event.target)) closeHomeReminderPopup();
  }, true);
  document.addEventListener('keydown', event => {
    if (homeReminderPopupOpen && event.key === 'Escape') closeHomeReminderPopup({ restoreFocus: true });
  });
  window.addEventListener('resize', positionHomeReminderPopup);
  document.addEventListener('scroll', positionHomeReminderPopup, true);
  const cached = readHomeReminderOfflineSnapshot();
  if (cached && !homeReminderItems.length) {
    homeReminderVersion = cached.version || homeReminderVersion;
    renderHomeReminderCenter(cached, { offline: serverConnectionOnline === false, savedAt: cached.saved_at });
  }
  loadHomeReminderCenter();
  if (homeReminderRefreshTimer) window.clearInterval(homeReminderRefreshTimer);
  homeReminderRefreshTimer = window.setInterval(() => {
    if (!document.hidden && tabState.activeTabId === 'main') loadHomeReminderCenter();
  }, HOME_REMINDER_REFRESH_MS);
  window.addEventListener('focus', loadHomeReminderCenter);
}
