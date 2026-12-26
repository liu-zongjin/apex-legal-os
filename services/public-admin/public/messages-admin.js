(() => {
'use strict';

const byId = id => document.getElementById(id);
const pageSize = 50;
const editor = byId('message-editor');
const form = byId('message-form');
const titleInput = byId('message-title');
const bodyInput = byId('message-body');
const withdrawDialog = byId('withdraw-dialog');
const messageList = byId('message-list');
const previousPage = byId('messages-prev');
const nextPage = byId('messages-next');
const pageLabel = byId('messages-page');
const dateFormat = new Intl.DateTimeFormat('zh-CN', {
  dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Shanghai',
});
let offset = 0;
let requestedOffset = 0;
let hasMore = false;
let notice = '';
let listRequest;
let preview;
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
    if (response.status === 401 && viewIsActive() && !controller.signal.aborted) window.StellaAdmin.showLogin();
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
    const button = text('button', '撤回', 'withdraw-message');
    button.type = 'button';
    button.setAttribute('aria-label', '撤回消息：' + item.title);
    button.addEventListener('click', () => {
      if (submitting) return;
      withdrawing = item;
      byId('withdraw-title').textContent = item.title;
      setStatus('withdraw-status', '');
      withdrawDialog.showModal();
      byId('cancel-withdraw').focus();
    });
    heading.append(button);
  }
  const body = text('div', item.body, 'message-body');
  article.append(heading);
  if (item.body.length > 240 || item.body.split('\n').length > 6) {
    const fullText = document.createElement('details');
    fullText.className = 'inline-details';
    fullText.append(text('summary', '查看全文'), body);
    article.append(fullText);
  } else article.append(body);
  return article;
}

function viewIsActive() {
  return !document.hidden && document.body.dataset.view === 'messages';
}

function updatePagination() {
  previousPage.disabled = Boolean(listRequest) || offset === 0;
  nextPage.disabled = Boolean(listRequest) || !hasMore;
  pageLabel.textContent = listRequest ? '正在读取…' : '第 ' + (offset / pageSize + 1) + ' 页';
}

async function loadPage(target = requestedOffset) {
  // A publication can finish in a background tab. Refresh its first page on return.
  requestedOffset = target;
  if (!viewIsActive()) return;
  listRequest?.abort();
  const controller = new AbortController();
  listRequest = controller;
  updatePagination();
  messageList.setAttribute('aria-busy', 'true');
  setStatus('message-status', notice || '正在读取消息…', 'loading');
  setDashboardStatus('正在读取消息', 'loading');
  try {
    const data = await request('/api/messages?offset=' + target, {controller});
    if (listRequest !== controller || !viewIsActive()) return;

    const focus = document.activeElement;
    const changingPage = target !== offset;
    const focusedMessage = focus?.closest('[data-message-id]');
    const expanded = new Set(Array.from(messageList.children)
      .filter(article => article.querySelector('details')?.open)
      .map(article => article.dataset.messageId));
    const messages = data.messages.map(renderMessage);
    for (const article of messages) {
      if (expanded.has(article.dataset.messageId)) article.querySelector('details').open = true;
    }
    messageList.replaceChildren(...messages);
    offset = target;
    hasMore = data.has_more;
    if (changingPage && !editor.open && !withdrawDialog.open) {
      const first = messages[0]?.querySelector('h3') || pageLabel;
      first.focus({preventScroll: true});
      first.scrollIntoView({block: 'center'});
    } else if (focusedMessage) {
      const replacement = messages.find(item => item.dataset.messageId === focusedMessage.dataset.messageId);
      const control = focus.tagName.toLowerCase();
      (replacement?.querySelector(control) || replacement?.querySelector('h3') || pageLabel)
        .focus({preventScroll: true});
    }
    const message = data.messages.length ? '' : '还没有发布过系统消息。点击“撰写消息”创建第一条。';
    setStatus('message-status', notice || message, notice ? 'success' : '');
    setDashboardStatus('消息列表已更新', 'ready');
    notice = '';
  } catch (error) {
    if (listRequest !== controller || !viewIsActive() || error.status === 401) return;
    const previous = messageList.children.length ? '仍显示第 ' + (offset / pageSize + 1) + ' 页上次读取的记录。' : '';
    setStatus('message-status', notice + '消息列表读取失败。' + previous + '点击上方的刷新按钮重试。', 'error');
    if (target !== offset && !editor.open && !withdrawDialog.open) byId('message-status').focus();
    setDashboardStatus('消息列表读取失败', 'error');
  } finally {
    if (listRequest === controller) {
      listRequest = undefined;
      updatePagination();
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
    if (document.body.dataset.view !== 'messages') {
      if (editor.open) editor.close();
      if (withdrawDialog.open) withdrawDialog.close();
    }
    listRequest?.abort();
    listRequest = undefined;
    updatePagination();
    messageList.removeAttribute('aria-busy');
  }
}

function updateCounts() {
  byId('title-count').textContent = titleInput.value.length + ' / ' + titleInput.maxLength;
  byId('body-count').textContent = bodyInput.value.length + ' / ' + bodyInput.maxLength;
}

function setPreview(content) {
  preview = content;
  const value = Boolean(content);
  byId('message-fields').hidden = value;
  byId('message-preview').hidden = !value;
  byId('back-editor').hidden = !value;
  byId('publish-message').textContent = value ? '确认公开发布' : '预览消息';
  byId('editor-heading').textContent = value ? '核对发布内容' : '撰写系统消息';
  setStatus('publish-status', '');
  if (value) {
    byId('preview-title').textContent = content.title;
    byId('preview-body').textContent = content.body;
    byId('preview-body').scrollTop = 0;
    byId('editor-heading').focus();
  } else {
    updateCounts();
    if (editor.open) titleInput.focus();
  }
}

function setSubmitting(value, ...buttons) {
  submitting = value;
  for (const button of buttons) byId(button).disabled = value;
}

function fieldIssue(input, value, label, invalidCharacters) {
  if (!value) return '请填写' + label + '。';
  if (value.length > input.maxLength) return label + '最多 ' + input.maxLength + ' 字。';
  if (invalidCharacters.test(value)) return '请移除' + label + '中的控制字符。';
  return '';
}

byId('editor-heading').tabIndex = -1;
byId('message-status').tabIndex = -1;
pageLabel.tabIndex = -1;
form.noValidate = true;
titleInput.addEventListener('input', updateCounts);
bodyInput.addEventListener('input', updateCounts);
byId('compose-message').addEventListener('click', () => {
  if (submitting) return;
  setPreview();
  editor.showModal();
  titleInput.focus();
});
byId('close-editor').addEventListener('click', () => editor.close());
editor.addEventListener('cancel', event => { if (submitting) event.preventDefault(); });
byId('back-editor').addEventListener('click', () => setPreview());
byId('publish-message').addEventListener('click', event => {
  if (preview && event.detail > 1) event.preventDefault();
});
form.addEventListener('submit', async event => {
  event.preventDefault();
  if (submitting || !editor.open || !viewIsActive()) return;
  if (!preview) {
    const title = titleInput.value.trim();
    const body = bodyInput.value.trim();
    const titleIssue = fieldIssue(titleInput, title, '标题', /[\x00-\x1f]/);
    const bodyIssue = fieldIssue(bodyInput, body, '正文', /[\x00-\x08\x0b\x0c\x0e-\x1f]/);
    if (titleIssue || bodyIssue) {
      setStatus('publish-status', titleIssue || bodyIssue, 'error');
      (titleIssue ? titleInput : bodyInput).focus();
      return;
    }
    setPreview({title, body});
    return;
  }

  const {title, body} = preview;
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
    updateCounts();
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

function finishWithdrawal(found) {
  withdrawDialog.close();
  // A failed history refresh must not offer a second withdrawal for this record.
  const article = Array.from(messageList.children).find(item => item.dataset.messageId === withdrawing.id);
  const button = article?.querySelector('button');
  if (button) {
    if (document.activeElement === button) article.querySelector('h3').focus({preventScroll: true});
    button.remove();
    const badge = article.querySelector('.message-state');
    badge.dataset.state = 'withdrawn';
    badge.textContent = found ? '已撤回' : '记录不存在';
  }
  notice = found ? '消息已撤回。支持的应用会在下次更新消息时移除。' : '找不到这条消息。';
  loadPage(offset);
}

byId('confirm-withdraw').addEventListener('click', async () => {
  if (!withdrawing || submitting || !withdrawDialog.open || !viewIsActive()) return;
  const controls = ['confirm-withdraw', 'cancel-withdraw'];
  setSubmitting(true, ...controls);
  setStatus('withdraw-status', '正在撤回…', 'loading');
  try {
    await request('/api/messages/' + withdrawing.id + '/withdraw', {method: 'POST'});
    finishWithdrawal(true);
  } catch (error) {
    if (error.status === 404) finishWithdrawal(false);
    else if (error.status !== 401) {
      setStatus('withdraw-status', '暂时无法确认撤回结果。可以再次尝试撤回。', 'error');
    }
  } finally {
    setSubmitting(false, ...controls);
  }
});

previousPage.addEventListener('click', () => { if (!listRequest) loadPage(offset - pageSize); });
nextPage.addEventListener('click', () => { if (!listRequest) loadPage(offset + pageSize); });
byId('refresh').addEventListener('click', refresh);
document.addEventListener('visibilitychange', restoreOnReturn);
document.addEventListener('apex:admin-view', restoreOnReturn);
refresh();
})();
