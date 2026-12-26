import {test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';

const source = fs.readFileSync(new URL('../public/messages-admin.js', import.meta.url), 'utf8');
const flush = () => new Promise(resolve => setImmediate(resolve));
const page = {messages: [{id: '1', title: '通知', body: '示例', published_at: 1}], has_more: true};

function dashboard() {
  const requests = [], elements = new Map();
  function element(tagName) {
    const events = new Map();
    return {
      tagName, children: [], dataset: {}, value: '',
      addEventListener(name, handler) { events.set(name, handler); },
      dispatch(name, event = {preventDefault() {}}) { return events.get(name)?.(event); },
      click() { if (!this.disabled) return this.dispatch('click'); },
      append(...items) {
        for (const item of items) item.parent = this;
        this.children.push(...items);
      },
      remove() { this.parent.children = this.parent.children.filter(item => item !== this); },
      replaceChildren(...items) { this.children = items; },
      setAttribute() {}, removeAttribute() {}, closest() { return null; },
      querySelector(tag) { return this.children.find(item => item.tagName === tag || '.' + item.className === tag) ||
        this.children.map(item => item.querySelector(tag)).find(Boolean); },
      focus() { document.activeElement = this; },
      scrollIntoView() { this.scrolled = true; },
      showModal() { this.open = true; },
      close() { this.open = false; },
      reset() { el('message-title').value = el('message-body').value = ''; },
    };
  }
  function el(id) {
    if (!elements.has(id)) elements.set(id, element('div'));
    return elements.get(id);
  }
  el('message-title').maxLength = 80;
  el('message-body').maxLength = 6000;
  const document = Object.assign(element('document'), {
    getElementById: el, createElement: element, body: {dataset: {view: 'messages'}},
  });
  vm.runInNewContext(source, {
    Intl, document, AbortController, crypto, setTimeout() {}, clearTimeout() {},
    window: {StellaAdmin: {setStatus() {}}},
    fetch(url, options) {
      return new Promise(resolve => requests.push({
        url, options, respond(data, status = 200) { resolve(Response.json(data, {status})); },
      }));
    },
  });
  function compose() {
    el('compose-message').click();
    el('message-title').value = ' 公告 ';
    el('message-body').value = '示例';
    el('message-title').dispatch('input');
    el('message-body').dispatch('input');
  }
  const submit = () => el('message-form').dispatch('submit');
  return {document, el, requests, compose, submit};
}

test('publication uses the exact preview, rejects concurrent submits and reuses its key on retry', async () => {
  const {el, requests, compose, submit} = dashboard();
  requests[0].respond(page);
  await flush();
  compose();
  await submit();
  assert.equal(requests.length, 1);
  assert.equal(el('preview-title').textContent, '公告');
  let blocked = false;
  el('publish-message').dispatch('click', {detail: 2, preventDefault() { blocked = true; }});
  assert.equal(blocked, true);
  el('message-title').value = '未预览的标题';
  const publish = submit();
  await submit();
  assert.equal(requests.length, 2);
  assert.deepEqual(JSON.parse(requests[1].options.body), {title: '公告', body: '示例'});
  requests[1].respond({}, 503);
  await publish;
  assert.equal(el('message-editor').open, true);
  const retry = submit();
  assert.equal(requests[1].options.headers['Idempotency-Key'], requests[2].options.headers['Idempotency-Key']);
  requests[2].respond({withdrawn_at: null});
  await retry;
  assert.equal(el('message-editor').open, false);
  assert.equal(el('title-count').textContent, '0 / 80');
  assert.equal(el('body-count').textContent, '0 / 6000');
});

test('the editor counts input, matches server validation and retains a draft across navigation', async () => {
  const {document, el, compose, submit} = dashboard();
  compose();
  assert.equal(el('title-count').textContent, '4 / 80');
  assert.equal(el('body-count').textContent, '2 / 6000');
  el('message-body').value = '内\u0007容';
  await submit();
  assert.equal(el('publish-status').dataset.state, 'error');
  assert.equal(document.activeElement, el('message-body'));
  document.body.dataset.view = 'website';
  document.dispatch('apex:admin-view');
  assert.equal(el('message-editor').open, false);
  document.body.dataset.view = 'messages';
  document.dispatch('apex:admin-view');
  el('compose-message').click();
  assert.equal(el('message-title').value, ' 公告 ');
});

test('pagination retries the requested page, then a background publication returns to page one', async () => {
  const {document, el, requests, compose, submit} = dashboard();
  requests[0].respond(page);
  await flush();
  el('messages-next').click();
  assert.equal(el('messages-next').disabled, true);
  requests[1].respond({}, 503);
  await flush();
  assert.equal(el('messages-page').textContent, '第 1 页');
  el('refresh').click();
  assert.equal(requests[2].url, '/api/messages?offset=50');
  requests[2].respond({...page, has_more: false});
  await flush();
  assert.equal(el('messages-page').textContent, '第 2 页');
  assert.equal(document.activeElement.tagName, 'h3');
  compose();
  await submit();
  const publish = submit();
  document.hidden = true;
  document.dispatch('visibilitychange');
  requests[3].respond({withdrawn_at: null}, 201);
  await publish;
  assert.equal(requests.length, 4);
  document.hidden = false;
  document.dispatch('visibilitychange');
  assert.equal(requests[4].url, '/api/messages?offset=0');
});

test('expanded messages survive refresh and a confirmed withdrawal survives a failed refresh', async () => {
  const {el, requests} = dashboard();
  const data = {messages: [{...page.messages[0], body: '段落\n'.repeat(8)}], has_more: false};
  requests[0].respond(data);
  await flush();
  const list = el('message-list');
  list.querySelector('details').open = true;
  el('refresh').click();
  requests[1].respond(data);
  await flush();
  assert.equal(list.querySelector('details').open, true);
  list.querySelector('button').click();
  assert.equal(requests.length, 2);
  const withdraw = el('confirm-withdraw').click();
  el('confirm-withdraw').click();
  assert.equal(requests.length, 3);
  assert.equal(requests[2].url, '/api/messages/1/withdraw');
  requests[2].respond({ok: true});
  await withdraw;
  requests[3].respond({}, 503);
  await flush();
  assert.equal(el('withdraw-dialog').open, false);
  assert.equal(list.querySelector('button'), undefined);
  assert.equal(list.querySelector('.message-state').textContent, '已撤回');
  assert.match(el('message-status').textContent, /已撤回.*读取失败.*上次读取/);
});
