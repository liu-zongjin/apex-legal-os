// Regression: opening an AI answer source must preserve the selected conversation.
const fs = require('fs');
const vm = require('vm');
const assert = require('assert');
const source = fs.readFileSync('frontend/app.js', 'utf8');
function extract(name) {
  const start = source.indexOf('function ' + name + '(');
  assert(start >= 0, name);
  return source.slice(start, source.indexOf('\nfunction ', start + 1));
}
function classes(initial = []) {
  const set = new Set(initial);
  return {contains: x => set.has(x), add: (...xs) => xs.forEach(x => set.add(x)),
    remove: (...xs) => xs.forEach(x => set.delete(x)),
    toggle(x, value) { if (value === undefined) value = !set.has(x); value ? set.add(x) : set.delete(x); }};
}
(async () => {
  const panel = {classList: classes(['open', 'ask-tabbed', 'fullscreen', 'history-open'])};
  const buttons = {classList: classes(), setAttribute(k,v) { this[k] = v; }};
  const citations = {};
  const message = {dataset: {msgId: 'answer-1'}, querySelector(selector) {
    return selector.includes('aria-expanded') ? {} : citations;
  }};
  const chat = {scrollTop: 480, querySelectorAll: () => [message]};
  const history = {scrollTop: 90};
  const elements = {'ask-panel': panel, 'ask-chat-area': chat, 'ask-history-list': history,
    'ask-history-btn': buttons, askFsBtn: {classList: classes()}, 'ask-panel-overlay': {classList: classes()}};
  let openedFresh = 0, closed = 0, expanded = false;
  const context = vm.createContext({console, URL, document: {
    getElementById: id => elements[id], querySelectorAll: () => [message]
  }, state: {}, TAB_TYPES: {AI_ASK:'ai_ask', CASE_AI:'case_ai', ARTICLE:'article'},
  tabState: {activeTabId:'ai', tabs:[{id:'ai', type:'ai_ask', data:{}}]},
  askContext: {type:'combined', title:'匿名范围'}, askSourceMode:'local_only',
  askHistorySelections:{workspace:'case'}, askEmptyConversationCreatedAt:new Map(),
  askCitationReturnByTabId:new Map(),
  getAskHistoryKey: () => 'conversation-1', getAskBaseHistoryKey: () => 'base',
  getAskHistoryWorkspace: () => 'workspace', cloneAskContext: value => JSON.parse(JSON.stringify(value)),
  saveTabsState: () => {}, showToast: () => {}, closeAskPanel: () => {closed++;},
  openArticleInTab(id) { context.tabState.tabs.push({id:'article',type:'article',data:{articleId:id}}); context.tabState.activeTabId='article'; },
  switchTab(id) { context.tabState.activeTabId=id; },
  openAskPanel() { openedFresh++; }, ensureAskHistoryLoaded: async () => {},
  requestAnimationFrame: callback => callback(),
  setAskCitationsExpanded(target, value) { assert.strictEqual(target, citations); expanded=value; }
  });
  vm.runInContext(['isAskWorkspaceTab','currentAskWorkspaceTab','syncAskContextToActiveTab','openAskCitationSource','restoreAskCitationReturn'].map(extract).join('\n'), context);
  context.openAskCitationSource({article_id:42, title:'匿名文章', quote:'匿名原文', citation_span_version:1, char_start:12});
  assert.equal(closed, 0);
  assert.equal(context.tabState.tabs[0].data.historyKey, 'conversation-1');
  assert.equal(context.state.pendingScrollOffset, 12);
  const saved = context.askCitationReturnByTabId.get('article');
  assert.equal(saved.tabId, 'ai');
  context.tabState.tabs = context.tabState.tabs.filter(tab => tab.id !== 'article');
  chat.scrollTop=0; history.scrollTop=0;
  context.restoreAskCitationReturn(saved);
  await Promise.resolve();
  assert.equal(context.tabState.activeTabId, 'ai');
  assert.equal(openedFresh, 0);
  assert.equal(context.tabState.tabs[0].data.historyKey, 'conversation-1');
  assert.equal(expanded, true);
  assert.equal(chat.scrollTop, 480);
  assert.equal(history.scrollTop, 90);
  assert.equal(buttons['aria-expanded'], 'true');
  console.log('AI citation return preserves workspace, conversation, citations and position');
})().catch(error => { console.error(error); process.exitCode=1; });
