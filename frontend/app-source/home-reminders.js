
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
const HOME_REMINDER_ORDER = ['hearings', 'todos', 'preservations', 'appeals', 'judicialMessages', 'mail'];

function positionHomeReminderPopup() {
  if (!homeReminderPopupOpen) return;
  const anchor = $('reminder-center-title');
  const popup = $('reminder-popup');
  if (!anchor || !popup) return;
  const rect = anchor.getBoundingClientRect();
  const edge = 16;
  const width = Math.min(680, window.innerWidth - edge * 2);
  const groupCount = new Set(homeReminderItems.map(item => item.type).filter(type => HOME_REMINDER_ORDER.includes(type))).size;
  const columns = window.innerWidth <= 760 ? 1 : 2;
  const contentHeight = 94 + Math.ceil(Math.max(1, groupCount) / columns) * 270;
  const height = Math.min(contentHeight, 620, window.innerHeight - edge * 2);
  popup.style.width = `${width}px`;
  popup.style.height = `${height}px`;
  popup.style.right = `${Math.max(edge, window.innerWidth - rect.right)}px`;
  popup.style.top = `${Math.max(edge, Math.min(rect.bottom + 8, window.innerHeight - height - edge))}px`;
}

function closeHomeReminderPopup({ restoreFocus = false } = {}) {
  const popup = $('reminder-popup');
  if (!popup || !homeReminderPopupOpen) return;
  homeReminderPopupOpen = false;
  popup.classList.remove('is-open');
  $('reminder-trigger')?.setAttribute('aria-expanded', 'false');
  popup.setAttribute('aria-hidden', 'true');
  if (restoreFocus) $('reminder-trigger')?.focus({ preventScroll: true });
}

function toggleHomeReminderPopup(event) {
  event?.preventDefault();
  event?.stopPropagation();
  if (homeReminderPopupOpen) return closeHomeReminderPopup({ restoreFocus: true });
  const popup = $('reminder-popup');
  if (!popup) return;
  homeReminderPopupOpen = true;
  positionHomeReminderPopup();
  popup.classList.add('is-open');
  $('reminder-trigger')?.setAttribute('aria-expanded', 'true');
  popup.setAttribute('aria-hidden', 'false');
  loadHomeReminderCenter();
}

function renderHomeReminderPopup(counts = {}) {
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
    const countKey = type === 'judicialMessages' ? 'judicial_messages' : type === 'mail' ? 'mails' : type;
    const count = Number(counts[countKey] || entries.length);
    return `<section class="kb-reminder-popup-group" aria-label="${escapeHtml(label)}">
      <div class="kb-reminder-popup-group-head"><strong class="kind-${escapeHtml(type)}">${escapeHtml(label)} <span>${count}</span></strong><button type="button" data-reminder-group="${escapeHtml(type)}" aria-label="查看全部${escapeHtml(label)}">查看全部 <span aria-hidden="true">↗</span></button></div>
      ${entries.slice(0, 4).map(({ item, index }) => `<button type="button" class="kb-reminder-popup-row" data-reminder-detail="${index}" title="打开${escapeHtml(item.title || label)}">
        <span class="kb-reminder-popup-row-copy"><strong>${escapeHtml(item.title || '未命名事项')}</strong><small>${escapeHtml(item.summary || label)}</small></span><time>${escapeHtml(formatHomeReminderTime(item.due_at))}</time>
      </button>`).join('')}
    </section>`;
  }).join('') || '<div class="kb-reminder-popup-empty">近两周没有待办到期，也没有新的未读提醒。</div>';
  host.querySelectorAll('[data-reminder-detail]').forEach(button => button.addEventListener('click', () => {
    const item = homeReminderItems[Number(button.dataset.reminderDetail)];
    closeHomeReminderPopup();
    openHomeReminderItem(item);
  }));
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
  const countKey = item.type === 'judicialMessages' ? 'judicial_messages' : item.type === 'mail' ? 'mails' : item.type;
  const count = Number(counts?.[countKey] || 0);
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
  renderHomeReminderPopup(data?.counts);
  if (homeReminderPopupOpen) positionHomeReminderPopup();
  setHomeReminderStatus({ offline, savedAt });
  if (!homeReminderItems.length) {
    list.innerHTML = '<div class="kb-reminder-empty">近两周没有待办到期，也没有新的未读提醒。</div>';
    return;
  }
  const firstByType = new Map();
  homeReminderItems.forEach(item => {
    if (!firstByType.has(item.type)) firstByType.set(item.type, item);
  });
  const visibleItems = HOME_REMINDER_ORDER.map(type => firstByType.get(type)).filter(Boolean);
  list.innerHTML = visibleItems.map((item, index) => {
    const extra = reminderCenterCountLabel(item, data?.counts);
    return `<button class="kb-reminder-item" type="button" data-reminder-index="${homeReminderItems.indexOf(item)}" title="打开${escapeHtml(item.label || '提醒')}详情">
      <span class="kb-reminder-kind kind-${escapeHtml(item.type || 'default')}">${escapeHtml(item.label || '提醒')}</span>
      <span class="kb-reminder-copy"><strong>${escapeHtml(item.title || '未命名事项')}</strong><small>${escapeHtml(item.summary || '')}</small></span>
      <span class="kb-reminder-time">${escapeHtml(formatHomeReminderTime(item.due_at))}${extra ? `<b>${extra}</b>` : ''}</span>
    </button>`;
  }).join('');
  list.querySelectorAll('[data-reminder-index]').forEach(button => {
    button.addEventListener('click', () => openHomeReminderItem(homeReminderItems[Number(button.dataset.reminderIndex)]));
  });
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

function openHomeReminderItem(item) {
  if (!item?.target) return;
  if (item.target.kind === 'mail') sendToMailReminder(item);
  else sendToCaseManagerReminder(item);
}

function initHomeReminderCenter() {
  // 独立浮窗避开首页卡片裁剪，层级低于设置等模态窗口。
  const popup = $('reminder-popup');
  if (popup && popup.parentElement !== document.body) document.body.appendChild(popup);
  document.addEventListener('click', event => {
    if (homeReminderPopupOpen && !$('reminder-popup')?.contains(event.target) && !$('reminder-trigger')?.contains(event.target)) closeHomeReminderPopup();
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
