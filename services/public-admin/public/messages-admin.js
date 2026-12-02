(() => {
'use strict';

const byId = id => document.getElementById(id);
const pageSize = 50;
const editor = byId('message-editor');
const form = byId('message-form');
const withdrawDialog = byId('withdraw-dialog');
const messageList = byId('message-list');
const previousPage = byId('messages-prev');
const nextPage = byId('messages-next');
const pageLabel = byId('messages-page');
const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Shanghai',
});
let offset = 0;
let notice = '';
let listRequest;
let preview = false;
let submitting = false;
let withdrawing;
let pendingPublication;

function text(tag, value, className = '') {
  const element = document.createElement(tag);
  element.textContent = value;
  element.className = className;
  return element;
}

function setStatus(id, message, state = '') {
  const status = byId(id);
  status.dataset.state = state;
  status.textContent = message;
}

function setDashboardStatus(message, state) {
  window.StellaAdmin.setStatus('messages', message, state);
}

async function request(path, {controller = new AbortController(), ...options} = {}) {
  const timeout = setTimeout(() => controller.abort(), 15000);
  try {
    const response = await fetch(path, {cache: 'no-store', ...options, signal: controller.signal});
    if (response.status === 401) window.StellaAdmin.showLogin();
    if (response.ok) return await response.json();

    const expected = [400, 409, 413].includes(response.status);
    const data = expected ? await response.json().catch(() => null) : null;
    const error = new Error(data?.error || '');
    error.status = response.status;
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

function renderMessage(item) {
  const article = text('article', '', 'announcement');
  article.dataset.messageId = item.id;
  const heading = text('div', '', 'message-heading');
  const details = document.createElement('div');
  const metadata = text('p', '', 'message-meta');
  const withdrawn = item.withdrawn_at != null;
  const state = text('span', withdrawn ? '已撤回' : '已发布', 'message-state');
  state.dataset.state = withdrawn ? 'withdrawn' : 'published';
  metadata.append(state, text('span', '发布于 ' + dateFormat.format(item.published_at * 1000)));
  if (withdrawn) metadata.append(text('span', '撤回于 ' + dateFormat.format(item.withdrawn_at * 1000)));
  const title = text('h3', item.title);
  title.tabIndex = -1;
  details.append(title, metadata);
  heading.append(details);

  if (!withdrawn) {
    const button = text('button', '撤回');
    button.setAttribute('aria-label', '撤回消息：' + item.title);
    button.addEventListener('click', () => {
      withdrawing = item;
      byId('withdraw-title').textContent = item.title;
      setStatus('withdraw-status', '');
      withdrawDialog.showModal();
      byId('cancel-withdraw').focus();
    });
    heading.append(button);
  }
  article.append(heading, text('div', item.body, 'message-body'));
  return article;
}

function viewIsActive() {
  return !document.hidden && document.body.dataset.view === 'messages';
}

async function loadPage(target = offset, moveFocus = false) {
  if (!viewIsActive()) return;
  listRequest?.abort();
  const controller = new AbortController();
  listRequest = controller;
  messageList.setAttribute('aria-busy', 'true');
  setStatus('message-status', notice || '正在读取消息…', 'loading');
  setDashboardStatus('正在读取消息', 'loading');
  try {
    const data = await request('/api/messages?offset=' + target, {controller});
    if (listRequest !== controller || !viewIsActive()) return;

    const focus = document.activeElement;
    const restorePageFocus = moveFocus && [previousPage, nextPage].includes(focus);
    const focusedMessage = focus?.closest('[data-message-id]');
    const messages = data.messages.map(renderMessage);
    messageList.replaceChildren(...messages);
    offset = target;
    previousPage.disabled = offset === 0;
    nextPage.disabled = !data.has_more;
    pageLabel.textContent = '第 ' + (offset / pageSize + 1) + ' 页';
    if (restorePageFocus) pageLabel.focus();
    else if (focusedMessage) {
      const replacement = messages.find(item => item.dataset.messageId === focusedMessage.dataset.messageId);
      (replacement?.querySelector('button') || replacement?.querySelector('h3') || pageLabel)
        .focus({preventScroll: true});
    }
    const message = data.messages.length ? '' : '还没有发布过系统消息。点击“撰写消息”创建第一条。';
    setStatus('message-status', notice || message, notice ? 'success' : '');
    setDashboardStatus('消息列表已更新', 'ready');
    notice = '';
  } catch (error) {
    if (listRequest !== controller || !viewIsActive() || error.status === 401) return;
    setStatus('message-status', notice + '消息列表读取失败。点击上方的刷新按钮重试。', 'error');
    setDashboardStatus('消息列表读取失败', 'error');
  } finally {
    if (listRequest === controller) {
      listRequest = undefined;
      messageList.removeAttribute('aria-busy');
    }
  }
}

function refresh() {
  if (listRequest) return;
  loadPage();
}

function restoreOnReturn() {
  if (viewIsActive()) refresh();
  else {
    listRequest?.abort();
    listRequest = undefined;
    messageList.removeAttribute('aria-busy');
  }
}

function setPreview(value) {
  preview = value;
  byId('message-fields').hidden = value;
  byId('message-preview').hidden = !value;
  byId('back-editor').hidden = !value;
  byId('publish-message').textContent = value ? '确认公开发布' : '预览消息';
  byId('editor-heading').textContent = value ? '核对发布内容' : '撰写系统消息';
  setStatus('publish-status', '');
  if (value) byId('editor-heading').focus();
  else if (editor.open) byId('message-title').focus();
}

function setSubmitting(value, ...buttons) {
  submitting = value;
  for (const button of buttons) byId(button).disabled = value;
}

byId('editor-heading').tabIndex = -1;
pageLabel.tabIndex = -1;
form.noValidate = true;
byId('compose-message').addEventListener('click', () => {
  setPreview(false);
  editor.showModal();
  byId('message-title').focus();
});
byId('close-editor').addEventListener('click', () => editor.close());
editor.addEventListener('cancel', event => { if (submitting) event.preventDefault(); });
byId('back-editor').addEventListener('click', () => setPreview(false));
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (submitting) return;
  const titleInput = byId('message-title');
  const bodyInput = byId('message-body');
  const title = titleInput.value.trim();
  const body = bodyInput.value.trim();
  if (!preview) {
    if (!title || title.length > 80 || !body || body.length > 6000) {
      setStatus('publish-status', '请填写标题和正文。标题最多 80 字，正文最多 6000 字。', 'error');
      (!title || title.length > 80 ? titleInput : bodyInput).focus();
      return;
    }
    byId('preview-title').textContent = title;
    byId('preview-body').textContent = body;
    setPreview(true);
    return;
  }

  const controls = ['publish-message', 'back-editor', 'close-editor'];
  setSubmitting(true, ...controls);
  setStatus('publish-status', '正在发布…', 'loading');
  try {
    if (!pendingPublication || pendingPublication.title !== title || pendingPublication.body !== body) {
      pendingPublication = {id: crypto.randomUUID(), title, body};
    }
    const publication = await request('/api/messages', {
      method: 'POST',
      headers: {'Content-Type': 'application/json', 'Idempotency-Key': pendingPublication.id},
      body: JSON.stringify({title, body}),
    });
    pendingPublication = undefined;
    editor.close();
    form.reset();
    notice = publication.withdrawn_at != null
      ? '这条消息此前已发布，现已撤回。如需再次发布，请撰写新消息。'
      : '消息已发布。支持系统消息的应用联网后会自动获取。';
    loadPage(0);
  } catch (error) {
    if (error.status === 401) return;
    const message = [400, 409, 413].includes(error.status) && error.message
      ? error.message : '暂时无法确认发布结果。可在此窗口再次点击“确认公开发布”，同一条消息只会发布一次。';
    setStatus('publish-status', message, 'error');
  } finally {
    setSubmitting(false, ...controls);
  }
});

byId('cancel-withdraw').addEventListener('click', () => withdrawDialog.close());
withdrawDialog.addEventListener('cancel', event => { if (submitting) event.preventDefault(); });
byId('confirm-withdraw').addEventListener('click', async () => {
  if (!withdrawing || submitting) return;
  const controls = ['confirm-withdraw', 'cancel-withdraw'];
  setSubmitting(true, ...controls);
  setStatus('withdraw-status', '正在撤回…', 'loading');
  try {
    await request('/api/messages/' + withdrawing.id + '/withdraw', {method: 'POST'});
    withdrawDialog.close();
    notice = '消息已撤回。支持的应用会在下次更新消息时移除。';
    loadPage();
  } catch (error) {
    if (error.status === 404) {
      withdrawDialog.close();
      notice = '找不到这条消息。';
      loadPage();
    } else if (error.status !== 401) {
      setStatus('withdraw-status', '暂时无法确认撤回结果。可以再次尝试撤回。', 'error');
    }
  } finally {
    setSubmitting(false, ...controls);
  }
});

previousPage.addEventListener('click', () => { if (!listRequest) loadPage(offset - pageSize, true); });
nextPage.addEventListener('click', () => { if (!listRequest) loadPage(offset + pageSize, true); });
byId('refresh').addEventListener('click', refresh);
document.addEventListener('visibilitychange', restoreOnReturn);
document.addEventListener('apex:admin-view', restoreOnReturn);
refresh();
})();
