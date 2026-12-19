
/* 选文问答与笔记共享侧栏。草稿、模型偏好和异步视图仅属于本次阅读，
   完成的问答只通过文章接口读写，不接入全局对话或记忆。 */
function articleQuestionIcon(name) {
  const paths = {
    spark: 'M9.5 4.5C10.5 10 12 11.5 17 12.5C12 13.5 10.5 15 9.5 21C8.5 15 7 13.5 2 12.5C7 11.5 8.5 10 9.5 4.5ZM18 2v6m-3-3h6',
    notes: 'M5 3.5h14a1.5 1.5 0 0 1 1.5 1.5v9L14 20.5H5A1.5 1.5 0 0 1 3.5 19V5A1.5 1.5 0 0 1 5 3.5ZM14 20v-4.5A1.5 1.5 0 0 1 15.5 14H20M8 8h8M8 12h3',
    globe: 'M21.5 12a9.5 9.5 0 1 1-19 0 9.5 9.5 0 1 1 19 0ZM2.5 12h19M12 2.5c-5.2 5-5.2 14 0 19 5.2-5 5.2-14 0-19Z',
    bolt: 'M14 2 4 14h7l-1 8 10-12h-7Z',
    clock: 'M3 11a9 9 0 1 1 1.7 6M3 5v6h5.5m3.5-4v5l3.5 2',
    locate: 'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM12 1v5m11 6h-5m-6 11v-5M1 12h5m8 0a2 2 0 1 1-4 0 2 2 0 1 1 4 0Z',
    quote: 'M9.5 5.5C5 6 3 9 3 13v5h6.5v-6H6c0-2 1-3.5 3.5-4ZM21 5.5C16.5 6 14.5 9 14.5 13v5H21v-6h-3.5c0-2 1-3.5 3.5-4Z',
    down: 'm6 9 6 6 6-6', next: 'm9 6 6 6-6 6', send: 'M12 20V4m-7 7 7-7 7 7',
    copy: 'M8 10a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2h-9a2 2 0 0 1-2-2ZM15 5V4a1 1 0 0 0-1-1H5a2 2 0 0 0-2 2v9a1 1 0 0 0 1 1h1',
    delete: 'M3.5 6h17M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
    check: 'm4 12 5 5L20 6', arrow: 'M5 19 18.5 5.5M6 5.5h12.5V18',
  };
  return `<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${paths[name]}"/></svg>`;
}

// 额外排除阅读器生成的页码，保留旧笔记使用的偏移坐标系。
const ARTICLE_QUESTION_EXCLUDED = NOTE_LOCATOR_EXCLUDED + ',.pdf-page-number';

// WebKit 会在菜单取得焦点后清空选区，在打开菜单时冻结文本与两端位置。
function articleSelectionAction(root) {
  if (!root?.openArticleQuestion || root !== $(`tab-detail-body-${tabState.activeTabId}`)) return null;
  const selection = window.getSelection();
  const anchor = captureNoteSelectionAnchor(root, selection, ARTICLE_QUESTION_EXCLUDED);
  if (!anchor) return null;
  const text = readerSelectionText(selection, anchor, ARTICLE_QUESTION_EXCLUDED);
  if (!text) return null;
  return () => {
    if (!root.isConnected || root !== $(`tab-detail-body-${tabState.activeTabId}`)) return;
    if (text.length > 8000) return showToast('选文过长，请分段提问，每次最多 8000 字。', 'warning');
    _hideReaderSelectionMenu();
    root.openArticleQuestion({selected_text: text, selection_anchor: anchor});
  };
}

function articleQuestionRange(root, entry) {
  const locator = buildNoteTextLocator(root, ARTICLE_QUESTION_EXCLUDED);
  const anchor = entry.selection_anchor || {};
  const needle = normalizeNoteLocatorText(entry.selected_text);
  if (!needle) return null;
  // 对重复选文禁止模糊回放，修订后需连同前后文一起核对。
  const index = locator.normalized.indexOf(needle);
  if (index < 0) return null;
  const repeated = locator.normalized.indexOf(needle, index + 1) >= 0;
  const prefix = repeated ? anchor.prefix || '' : '';
  const fragment = prefix + needle + (repeated ? anchor.suffix || '' : '');
  let start = locator.normalized.indexOf(fragment);
  if (start < 0) return null;
  if (locator.normalized.indexOf(fragment, start + 1) >= 0) {
    start = anchor.start - prefix.length;
    if (!Number.isInteger(start) || start < 0 || !locator.normalized.startsWith(fragment, start)) return null;
  }
  start += prefix.length;
  const match = noteLocatorMatchFromIndexes(locator, start, start + needle.length, needle);
  if (!match) return null;
  const range = document.createRange();
  range.setStart(match.start.node, match.start.offset);
  range.setEnd(match.end.node, match.end.offset);
  return range;
}

function locateArticleQuestion(tabId, entry) {
  const root = $(`tab-detail-body-${tabId}`);
  const range = articleQuestionRange(root, entry);
  if (!range) return showToast('正文已变化，未找到完整选文。', 'warning');
  dismissReaderOverlays(tabId);
  const scroller = root.closest('.tab-article-body');
  const rect = range.getBoundingClientRect();
  scroller.scrollTop += rect.top - scroller.getBoundingClientRect().top - Math.max(12, (scroller.clientHeight - rect.height) / 2);
  const selection = window.getSelection();
  selection.removeAllRanges();
  selection.addRange(range);
}

function articleQuestionSources(turn) {
  const sources = [];
  for (const source of turn.external_sources || []) {
    try {
      const url = new URL(source.url);
      if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) continue;
      sources.push(`<a href="${escapeAttr(url.href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(source.title || url.hostname)} ${articleQuestionIcon('arrow')}</a>`);
    } catch (_) { /* Ignore invalid provider links. */ }
  }
  const label = {native:'模型联网', searched:'网页参考', off:'未联网'}[turn.web_status];
  const warning = turn.web_search_warning || (!label && !sources.length ? '未返回可核验的网页来源。' : '');
  return `${sources.length ? `<details class="aq-sources"><summary>${articleQuestionIcon('globe')}${label || '网页参考'} · ${sources.length} 条来源${articleQuestionIcon('down')}</summary>${sources.join('')}</details>` : ''}
    ${turn.web_status === 'off' ? '<span>未联网</span>' : ''}
    ${warning ? `<span class="aq-warning">${escapeHtml(warning)}</span>` : ''}`;
}

function setupArticleQuestions(tabId, articleId) {
  const root = $(`tab-detail-body-${tabId}`);
  const panel = $(`tab-detail-notes-${tabId}`);
  const icon = articleQuestionIcon;
  const base = `/api/articles/${articleId}/questions`;
  const request = (path, options = {}) => apiFetch(base + path, {cache:'no-store', ...options});
  const header = panel.querySelector('.notes-header');
  header.querySelector('h3').outerHTML = `<div class="aq-switch" role="group" aria-label="阅读侧栏">
    <button type="button" data-pane="notes" aria-pressed="true">${icon('notes')}阅读笔记</button>
    <button type="button" data-pane="questions" aria-pressed="false">${icon('spark')}AI 问答</button>
  </div>`;
  const view = document.createElement('section');
  view.className = 'aq-panel';
  view.setAttribute('aria-label', '本文 AI 问答');
  view.hidden = true;
  panel.append(view);
  const find = selector => view.querySelector(selector);
  const button = (name, symbol, label) => `<button type="button" class="aq-icon aq-${name}" aria-label="${label}" title="${label}">${icon(symbol)}</button>`;
  let revision = 0;
  let pending = false;
  let chosenModel = '';
  let web = true;
  let highlight;
  let observer;
  let onReveal;
  function updateVisibility() {
    const visible = view.isConnected && !!view.clientWidth;
    if (highlight) {
      const key = 'stella-article-question';
      if (visible) CSS.highlights.set(key, highlight);
      else if (CSS.highlights.get(key) === highlight) CSS.highlights.delete(key);
    }
    if (visible && onReveal) {
      onReveal();
      onReveal = null;
    }
    if (!view.isConnected) observer?.disconnect();
  }
  function clearHighlight() {
    if (highlight && CSS.highlights.get('stella-article-question') === highlight) {
      CSS.highlights.delete('stella-article-question');
    }
    highlight = onReveal = null;
  }

  panel.showReaderPane = pane => {
    const active = pane === 'questions';
    panel.classList.toggle('is-question', active);
    view.hidden = !active;
    for (const item of header.querySelectorAll('[data-pane]')) {
      item.setAttribute('aria-pressed', String(item.dataset.pane === pane));
    }
    scheduleTabNoteSync(tabId);
  };
  for (const item of header.querySelectorAll('[data-pane]')) {
    item.onclick = () => {
      panel.showReaderPane(item.dataset.pane);
      if (!view.hidden && !revision) historyPage();
    };
  }
  root.openArticleQuestion = entry => {
    toggleTabRelationsPanel(tabId, false);
    toggleTabNotesPanel(tabId, true, 'questions');
    if (pending) return showToast('本篇还有问题正在回答，请稍后再问。');
    showThread({...entry, items: []});
    find('.aq-input').focus({preventScroll:true});
  };

  function loadError(error, retry) {
    view.innerHTML = `<div class="aq-empty" role="alert">${escapeHtml(error.message)}
      <button type="button">重试</button><button type="button">问答记录</button></div>`;
    find('button').onclick = retry;
    find('button:last-child').onclick = () => historyPage();
  }

  async function historyPage(cursors = []) {
    const current = ++revision;
    clearHighlight();
    view.innerHTML = '<div class="aq-empty" role="status">正在读取问答记录…</div>';
    const before = cursors.at(-1);
    try {
      const page = await request(before ? `?before=${before}` : '');
      if (current !== revision || !view.isConnected) return;
      const today = formatDate(new Date());
      const cards = page.items.map(item => {
        const date = new Date(item.created_at);
        const day = formatDate(date);
        const time = (day === today ? '今天' : day) + ' ' + date.toTimeString().slice(0,5);
        return `<button type="button" class="aq-record">
          <strong>${escapeHtml(item.question)}</strong>
          <span>${icon('quote')}${escapeHtml(item.selected_text)}</span>
          <small>${escapeHtml(time)}<b>${Number(item.turn_count)} 轮${icon('next')}</b></small>
        </button>`;
      }).join('');
      view.innerHTML = `<div class="aq-list-heading"><strong>问答记录</strong><span>仅保存在本文</span></div>
        <div class="aq-scroll">${cards || `<div class="aq-empty">${icon('spark')}<strong>选一段，问 AI</strong>
          <span>选中正文，点击工具栏或右键菜单里的「问 AI」。</span></div>`}
        <div class="aq-pages">${before ? '<button type="button" class="aq-newer">上一页</button>' : ''}
        ${page.has_more ? '<button type="button" class="aq-older">下一页</button>' : ''}</div></div>`;
      view.querySelectorAll('.aq-record').forEach((card, i) => {
        card.onclick = () => loadThread(page.items[i].thread_id, cursors);
      });
      if (before) find('.aq-newer').onclick = () => historyPage(cursors.slice(0,-1));
      if (page.has_more) find('.aq-older').onclick = () => historyPage([...cursors,page.items.at(-1).id]);
    } catch (error) {
      if (current === revision) loadError(error, () => historyPage(cursors));
    }
  }

  async function loadThread(id, cursors, before = null) {
    const current = ++revision;
    clearHighlight();
    view.innerHTML = '<div class="aq-empty" role="status">正在读取对话…</div>';
    try {
      const page = await request(`/${encodeURIComponent(id)}${before ? '?before=' + before : ''}`);
      if (current === revision && view.isConnected) showThread(page, cursors, !!before);
    } catch (error) {
      if (current === revision) loadError(error, () => loadThread(id, cursors, before));
    }
  }

  function showThread(entry, cursors = [], earlier = false) {
    const current = ++revision;
    const active = () => view.isConnected && current === revision;
    clearHighlight();
    // 文本高亮不插入标签，保持正文格式、笔记坐标和搜索结果不变。
    if (CSS.highlights && window.Highlight) {
      const range = articleQuestionRange(root, entry);
      if (range) highlight = new Highlight(range);
    }
    if (!observer) {
      observer = new ResizeObserver(updateVisibility);
      observer.observe(view);
    }
    updateVisibility();
    view.innerHTML = `<div class="aq-nav">
        <button type="button" class="aq-history" title="本文问答记录">${icon('clock')}记录</button>
        <button type="button" class="aq-model" aria-expanded="false"><span>加载模型…</span>${icon('down')}</button>
      </div>
      <div class="aq-model-menu" hidden aria-label="选择问答模型" role="group"></div>
      <div class="aq-scroll">
        <div class="aq-quote">
          <div><button type="button" class="aq-expand" aria-expanded="false">${icon('quote')}选中原文${icon('down')}</button>
          ${button('locate','locate','定位原文')}</div>
          <div class="aq-quote-text">${escapeHtml(entry.selected_text)}</div>
        </div>
        <div class="aq-turns"></div>
      </div>
      <div class="aq-composer">
        <div class="aq-error" role="alert" hidden></div>
        <textarea class="aq-input" rows="2" maxlength="4000" aria-label="向 AI 提问" placeholder="针对选文提问…" title="Enter 发送，Shift + Enter 换行"></textarea>
        <div class="aq-bar">
          <button type="button" class="aq-web" aria-pressed="${web}" title="优先使用模型联网。模型不支持时，用公开法律术语补充检索。">${icon('globe')}<span>${web ? '自动联网' : '联网已关'}</span></button>
          <span class="aq-fast" title="优先使用模型的快速模式">${icon('bolt')}快速</span>
          ${button('send','send','发送问题')}
        </div>
      </div>`;
    const input = find('.aq-input');
    const turns = find('.aq-turns');
    const scroll = find('.aq-scroll');
    const history = find('.aq-history');
    const model = find('.aq-model');
    const choices = find('.aq-model-menu');
    const network = find('.aq-web');
    const submit = find('.aq-send');
    const errorBox = find('.aq-error');
    const select = document.createElement('select'); // 复用模型选项和版本确认，不挂载原生控件。
    history.onclick = () => historyPage(cursors);
    find('.aq-locate').onclick = () => locateArticleQuestion(tabId, entry);
    find('.aq-expand').onclick = event => {
      const expanded = find('.aq-quote').classList.toggle('expanded');
      event.currentTarget.setAttribute('aria-expanded', String(expanded));
    };
    network.onclick = () => {
      web = !web;
      network.setAttribute('aria-pressed', String(web));
      network.querySelector('span').textContent = web ? '自动联网' : '联网已关';
    };
    function setError(message = '') {
      errorBox.textContent = message;
      errorBox.hidden = !message;
    }
    function syncModelLabel() {
      const option = select.selectedOptions[0];
      const label = option?.textContent.replace(/【默认】$/, '') || '选择模型';
      model.querySelector('span').textContent = label;
      model.title = `选择模型 · ${label}`;
      const fast = option?.dataset.levels?.split(',').includes('fast')
        ?? ['deepseek-flash','deepseek-v4-pro'].includes(select.value);
      find('.aq-fast').innerHTML = fast ? icon('bolt') + '快速' : '默认';
      find('.aq-fast').title = fast ? '即时回答，使用快速模式' : '此模型不提供快速档位，使用模型默认设置';
    }
    async function refreshModels() {
      const catalog = await loadAskModelCatalog();
      if (!active()) return false;
      if (!catalog) throw new Error('模型列表加载失败，请检查服务后重试。');
      populateAskModelOptions(select, catalog);
      if (chosenModel) select.value = chosenModel;
      syncModelLabel();
      if (!select.value) {
        chosenModel = '';
        throw new Error('请在 AI API 管理中启用模型，或重新选择可用模型。');
      }
      return true;
    }
    const ready = refreshModels().catch(error => { if (active()) setError(error.message); });
    function closeMenu() {
      choices.hidden = true;
      model.setAttribute('aria-expanded', 'false');
    }
    model.onclick = async () => {
      if (!choices.hidden) return closeMenu();
      try {
        await ready;
        if (!await refreshModels() || pending || view.hidden) return;
        choices.innerHTML = Array.from(select.children, group => `<strong>${escapeHtml(cleanAskModelGroupLabel(group.label))}</strong>${
          Array.from(group.children, option => `<button type="button" data-value="${escapeAttr(option.value)}" aria-pressed="${option.selected}">
            ${escapeHtml(option.textContent)}${option.selected ? icon('check') : ''}</button>`).join('')
        }`).join('');
        choices.hidden = false;
        model.setAttribute('aria-expanded','true');
        choices.querySelector('[aria-pressed="true"]')?.focus();
        setError();
      } catch (error) { if (active()) setError(error.message); }
    };
    choices.onclick = event => {
      const option = event.target.closest('button');
      if (!option) return;
      chosenModel = select.value = option.dataset.value;
      syncModelLabel();
      closeMenu();
      model.focus({preventScroll:true});
    };
    choices.onkeydown = event => {
      if (event.key !== 'Escape') return;
      event.preventDefault();
      closeMenu();
      model.focus({preventScroll:true});
    };
    choices.onfocusout = event => {
      if (!choices.contains(event.relatedTarget) && event.relatedTarget !== model) closeMenu();
    };
    choices.onmousedown = event => event.preventDefault();

    function positionLast() {
      const last = turns.querySelector('.aq-turn:last-of-type');
      if (!last) return;
      if (!scroll.clientHeight) {
        onReveal = positionLast;
        return;
      }
      const question = last.querySelector('.aq-question');
      const top = last.offsetTop - scroll.offsetTop - 12;
      const overflow = Math.max(0, question.offsetHeight - scroll.clientHeight * .4);
      scroll.scrollTop = Math.max(0, top + overflow);
    }
    function renderTurns() {
      const prompts = ['解读这段话', '梳理适用条件', '举例说明'];
      turns.innerHTML = entry.items.length ? `<div class="aq-pages">
        ${entry.has_more ? '<button type="button" class="aq-older">查看更早问答</button>' : ''}
        ${earlier ? '<button type="button" class="aq-latest">回到最新</button>' : ''}
        </div>${entry.items.map(turn => `<article class="aq-turn">
        <div class="aq-question">${escapeHtml(turn.question)}</div>
        <div class="aq-answer-head">${icon('spark')}<span>${escapeHtml(turn.model_label || turn.model_used)}</span>${button('copy','copy','复制回答')}</div>
        <div class="aq-answer">${renderSummaryMarkdown(turn.answer)}</div>
        <div class="aq-evidence">${articleQuestionSources(turn)}</div>
        </article>`).join('')}
        <div class="aq-end"><span>仅保存在本文</span>${button('delete','delete','删除这组问答')}</div>` :
        `<div class="aq-starters"><strong>结合上下文提问</strong>
          ${prompts.map(text => `<button type="button" class="aq-prompt">${text}${icon('arrow')}</button>`).join('')}
          <small>问答仅保存在本文</small></div>`;
      if (entry.has_more) find('.aq-older').onclick = () => loadThread(entry.thread_id, cursors, entry.items[0].id);
      if (earlier) find('.aq-latest').onclick = () => loadThread(entry.thread_id, cursors);
      turns.querySelectorAll('.aq-prompt').forEach((item, i) => {
        item.onclick = () => {
          if (input.value.trim()) return input.focus();
          input.value = prompts[i];
          send();
        };
      });
      turns.querySelectorAll('.aq-copy').forEach((item, i) => {
        item.onclick = async () => {
          try {
            await navigator.clipboard.writeText(entry.items[i].answer);
            showToast('已复制回答');
          } catch (_) { showToast('复制失败，请手动选择文字复制。','warning'); }
        };
      });
      if (entry.thread_id) {
        input.placeholder = '继续追问…';
        find('.aq-delete').onclick = async () => {
          if (!await confirmArticleTrashAction('删除这组问答？','将删除该选文下的本组对话，原文和阅读笔记不受影响。','删除',true) || !active() || pending) return;
          try {
            await request('/' + encodeURIComponent(entry.thread_id), {method:'DELETE'});
            if (active()) historyPage();
          } catch (error) { if (active()) setError(error.message); }
        };
        positionLast();
      }
    }
    renderTurns();
    if (earlier) {
      find('.aq-composer').hidden = true;
      return;
    }
    function updateInput() {
      submit.disabled = pending || !input.value.trim();
      input.style.height = 'auto';
      input.style.height = Math.min(120, Math.max(46, input.scrollHeight)) + 'px';
    }
    input.oninput = updateInput;
    input.onkeydown = event => {
      if (event.isComposing || event.key !== 'Enter' || event.shiftKey) return;
      event.preventDefault();
      send();
    };
    submit.onclick = send;
    updateInput();
    async function send() {
      const question = input.value.trim();
      if (!question || pending || !active()) return;
      pending = true;
      closeMenu();
      setError();
      const controls = view.querySelectorAll('.aq-nav button,.aq-bar button,.aq-pages button,.aq-delete,.aq-prompt');
      controls.forEach(item => { item.disabled = true; });
      input.readOnly = true;
      try {
        await ready;
        if (!await refreshModels() || !await confirmAskModelUse(select) || !active()) return;
        const scope = entry.thread_id ? {thread_id:entry.thread_id}
          : {selected_text:entry.selected_text, selection_anchor:entry.selection_anchor};
        input.value = '';
        turns.querySelector('.aq-starters,.aq-end')?.remove();
        turns.insertAdjacentHTML('beforeend', `<article class="aq-turn"><div class="aq-question">${escapeHtml(question)}</div>
          <div class="aq-wait" role="status">${icon('spark')}正在结合选文回答…</div></article>`);
        positionLast();
        const turn = await request('', {
          method:'POST', headers:{'Content-Type':'application/json'}, timeoutMs:180000,
          body:JSON.stringify({...scope, question, model:select.value, web}),
        });
        if (!active()) return;
        entry.thread_id = turn.thread_id;
        entry.items.push(turn);
        if (entry.items.length > 8) {
          entry.items.shift();
          entry.has_more = true;
        }
        cursors = [];
      } catch (error) {
        if (active()) {
          input.value = question;
          setError(error.message || '暂时无法回答，请重试。');
        }
      } finally {
        pending = false;
        if (active()) {
          controls.forEach(item => { item.disabled = false; });
          input.readOnly = false;
          renderTurns();
          updateInput();
        }
      }
    }
  }
}
