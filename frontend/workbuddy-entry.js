// One choice panel per page. Read current selections only when handing off.
(() => {
  if (!['localhost', '127.0.0.1', '[::1]'].includes(location.hostname)) return;
  const host = document.getElementById('workbuddy-task-btn');
  if (!host && (!window.frameElement || parent !== top)) return;

  const popup = document.createElement('div');
  popup.className = 'wb-context-action';
  popup.hidden = true;
  popup.setAttribute('role', 'group');
  popup.setAttribute('aria-label', '选择处理方式');
  popup.innerHTML = `
    <div class="wb-context-join" aria-hidden="true"><div></div></div>
    <div class="wb-context-choices">
      <button type="button">
        <span class="wb-context-mark" aria-hidden="true"></span>
        <span class="wb-context-label">或交给 AI任务中心</span>
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12 12 4M5 4h7v7"/></svg>
      </button>
    </div>`;
  const action = popup.querySelector('button');
  let current, timer;
  function close() {
    clearTimeout(timer);
    current?.anchor.classList.remove('wb-context-open');
    if (current?.entry.hub) current.anchor.setAttribute('aria-expanded','false');
    popup.classList.remove('wb-expanded');
    popup.hidden = true;
    current = null;
  }
  function keepOpen() {
    clearTimeout(timer);
    popup.classList.add('wb-expanded');
  }
  function leave() {
    clearTimeout(timer);
    if (!current || popup.contains(document.activeElement)) return;
    timer = setTimeout(() => {
      popup.classList.remove('wb-expanded');
      if (matchMedia('(prefers-reduced-motion: reduce)').matches) close();
      else timer = setTimeout(close, 100);
    }, 150);
  }
  function sourceRect(source) {
    const rect = source.getBoundingClientRect();
    // Block headings can span the entire toolbar. Follow the visible title.
    if (!source.matches('h1, .ask-panel-title')) return rect;
    const range = document.createRange();
    range.selectNodeContents(source);
    const text = range.getBoundingClientRect();
    return text.width && text.width < rect.width ? text : rect;
  }
  // Keep the original control clickable. Only its surround extends into the panel.
  function position(anchor) {
    const source = anchor.closest('.add-action-split') || anchor;
    const rect = sourceRect(source);
    const style = popup.style;
    const heading = source.matches('.filing-heading');
    const inset = Math.min(heading ? 14 : source.matches('h1, .ask-panel-title') ? 8 : 4, Math.max(0, rect.left - 4));
    popup.classList.toggle('wb-heading', heading);
    style.setProperty('--wb-inset', inset + 'px');
    style.setProperty('--wb-width', rect.width + 'px');
    style.setProperty('--wb-height', rect.height + 'px');
    style.setProperty('--wb-head-radius', getComputedStyle(source).borderTopLeftRadius);
    popup.classList.remove('wb-above', 'wb-beside');
    if (anchor.id === 'knowledgePlus') {
      popup.classList.add('wb-beside');
      const availableEnd = document.getElementById('pleadingsMode')?.getBoundingClientRect().left ?? innerWidth;
      if (rect.right + popup.offsetWidth <= availableEnd - 8) {
        style.left = rect.right + 'px';
        style.top = rect.top + (rect.height - popup.getBoundingClientRect().height) / 2 + 'px';
        return;
      }
      popup.classList.remove('wb-beside');
    }
    const {width, height} = popup.getBoundingClientRect();
    const above = (anchor.id === 'ask-send-btn' || rect.bottom + height > innerHeight - 8) && rect.top >= height + 8;
    popup.classList.toggle('wb-above', above);
    const start = Math.max(4, rect.left - inset);
    const end = Math.min(innerWidth - 4, rect.right + inset);
    let left = start + end > innerWidth ? end - width : start;
    // Prefer empty toolbar space, provided the entire trigger still joins the panel.
    if (anchor.id === 'knowledgePlus' && !above) {
      const from = document.getElementById('researchMode').getBoundingClientRect().right + 8;
      const to = document.querySelector('.case-actions').getBoundingClientRect().left - width - 8;
      if (from <= to && from <= start && to + width >= end) left = Math.max(from, Math.min(left, to));
    }
    left = Math.max(4, Math.min(left, innerWidth - width - 4));
    style.left = left + 'px';
    style.top = (above ? rect.top - height : rect.bottom) + 'px';
    style.setProperty('--wb-start', Math.max(0, start - left) + 'px');
    style.setProperty('--wb-end', heading ? '0px' : Math.max(0, left + width - end) + 'px');
    const origin = left >= start ? 'left' : left + width <= end ? 'right' : (rect.left + rect.width / 2 - left) + 'px';
    style.setProperty('--wb-origin', origin);
  }
  function show(anchor, entry) {
    close();
    if (!anchor.getClientRects().length || anchor.disabled || !entry.enabled()) return;
    const center = (host ? window : parent).StellaTaskCenter;
    const marks = action.querySelector('.wb-context-mark');
    const ids = center?.logos || Object.keys(center?.agents || {workbuddy:true,codex:true});
    if (marks.dataset.logos !== ids.join(' ')) {
      marks.dataset.logos = ids.join(' ');
      marks.replaceChildren(...ids.map(id => {
        const logo = document.createElement('img');
        logo.width = logo.height = ids.length >= 3 ? 14 : 18;
        logo.alt = '';
        logo.src = center?.agents?.[id].icon || '/static/' + id + '-brand.png';
        return logo;
      }));
    }
    current = {anchor, entry};
    if (entry.hub) anchor.setAttribute('aria-expanded','true');
    if (!popup.isConnected) document.body.append(popup);
    anchor.classList.add('wb-context-open');
    popup.hidden = false;
    position(anchor);
    keepOpen();
  }
  function attach(selector, draft, {enabled = () => true, hub = false} = {}) {
    const entry = {draft, enabled, hub};
    for (const anchor of typeof selector === 'string' ? document.querySelectorAll(selector) : [selector]) {
      if (hub) {
        if (!anchor || anchor.classList.contains('wb-hub-trigger')) continue;
        anchor.classList.add('wb-hub-trigger');
        anchor.setAttribute('aria-expanded','false');
        anchor.setAttribute('aria-keyshortcuts','ArrowDown ArrowUp');
        anchor.title = [anchor.title,'直接点击使用 Stella 原生 AI API，展开可交给 AI任务中心'].filter(Boolean).join('\n');
        anchor.addEventListener('click', e => {
          if (!e.detail || anchor.getBoundingClientRect().right - e.clientX > 30) return;
          e.preventDefault();
          e.stopImmediatePropagation();
          if (current?.anchor === anchor && current.pinned) return close();
          show(anchor, entry);
          if (current) {
            current.pinned = true;
            action.focus({preventScroll:true});
          }
        }, true);
      }
      if (anchor.tabIndex < 0) anchor.tabIndex = 0;
      anchor.addEventListener('pointerenter', e => {
        if (e.pointerType === 'touch' || !enabled()) return;
        if (current?.anchor === anchor) return keepOpen();
        close();
        timer = setTimeout(() => show(anchor, entry), 230);
      });
      anchor.addEventListener('pointerleave', leave);
      anchor.addEventListener('focus', () => {
        if (anchor.matches(':focus-visible')) show(anchor, entry);
      });
      anchor.addEventListener('click', close);
      anchor.addEventListener('keydown', e => {
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          if (current?.anchor !== anchor) show(anchor, entry);
          if (!current) return;
          e.preventDefault();
          action.focus({preventScroll:true});
        } else if (e.key === 'Tab' && !e.shiftKey && current?.anchor === anchor) {
          // Enter already runs the original button. Keep Tab as the handoff shortcut.
          e.preventDefault();
          action.focus({preventScroll:true});
        }
      });
    }
  }
  popup.addEventListener('pointerenter', keepOpen);
  popup.addEventListener('pointerleave', leave);
  popup.addEventListener('focusin', keepOpen);
  popup.addEventListener('keydown', e => {
    if (!current) return;
    if (e.key !== 'Tab') return;
    if (e.shiftKey) e.preventDefault();
    current.anchor.focus({preventScroll:true});
    close();
  });
  action.addEventListener('click', () => {
    if (!current) return;
    const {anchor, entry} = current;
    close();
    if (!anchor.getClientRects().length || anchor.disabled || !entry.enabled()) return;
    const data = entry.draft();
    if (!data) return;
    if (host) window.StellaOpenWorkBuddyDraft(data);
    else parent.postMessage({type:'apex:workbuddy-draft', version:1, draft:data}, location.origin);
  });
  document.addEventListener('apex:workbuddy-dismiss', close);
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape') return;
    if (host && !current) {
      const doc = document.querySelector('.tab-page.active > iframe.tab-iframe')?.contentDocument;
      if (!doc?.querySelector('.wb-context-action:not([hidden])')) return;
      doc.dispatchEvent(new Event('apex:workbuddy-dismiss'));
    } else if (!current) return;
    e.preventDefault();
    e.stopPropagation();
    if (current && popup.contains(document.activeElement)) current.anchor.focus({preventScroll:true});
    close();
  }, true);
  // Restoring the composer's input focus must not dismiss a pointer-opened menu.
  document.addEventListener('focusout', e => {
    if (!current || !e.relatedTarget || (e.target !== current.anchor && !popup.contains(e.target))) return;
    if (e.relatedTarget !== current.anchor && !popup.contains(e.relatedTarget)) close();
  });
  document.addEventListener('pointerdown', e => {
    if (current?.entry.hub && current.anchor.contains(e.target)) {
      if (current.anchor.getBoundingClientRect().right - e.clientX <= 30) e.preventDefault();
      return;
    }
    if (!popup.contains(e.target)) close();
  }, true);
  window.addEventListener('scroll', e => {
    if (current && e.target.contains(current.anchor)) close();
  }, true);
  window.addEventListener('resize', close);
  window.addEventListener('blur', close);

  const caseId = () => Number(new URLSearchParams(location.search).get('case_id') || 0);
  if (host) {
    attach('.sidebar-footer .btn-add, .topbar-tactile-add, .kb-home-actions .btn-primary', () => ({kind:'save_article'}));
    attach('#page-title', () => ({kind:'research', text:document.getElementById('search-input').value}));
    attach('#reminder-trigger', () => ({kind:'deadlines'}));
    function askDraft() {
      const {kinds, kb, files, fada} = askEffectiveSources();
      const linked = kinds.has('files') && files?.type === 'case_files';
      const article = kinds.has('knowledge') && kb?.type === 'article'
        ? {id:Number(kb.id), title:kb.title || '当前文章'} : null;
      const sources = [...kinds].filter(k => k === 'publicweb' || (k === 'files' && linked && files.wholeCase) ||
        (k === 'knowledge' && (!kb || kb.type === 'section')) || (k === 'fada' && !fada?.ids));
      if (article) sources.push('article');
      return {kind:'study', text:document.getElementById('ask-input').value, sources, article,
        caseId:linked ? files.caseId : 0, caseTitle:linked ? files.caseTitle : '',
        limited:sources.length !== kinds.size || !!getSelectedAskMcpSources().length};
    }
    attach('#ask-panel-title', askDraft);
    attach('#ask-send-btn', askDraft);
  } else if (document.getElementById('knowledgePlus')) {
    window.StellaCaseTaskEntry = (anchor, draft) => attach(anchor, draft, {
      hub:true, enabled:() => caseId() > 0
    });
    attach('#knowledgePlus', () => ({kind:'study', caseId:caseId(), sources:['knowledge','files']}),
      {enabled:() => caseId() > 0});
  } else if (document.getElementById('filingSwitch')) {
    attach('.filing-heading', workbuddyFilingDraft);
    for (const id of ['filingExecution','filingCivil']) {
      attach('#' + id, workbuddyFilingDraft, {enabled:() => document.getElementById(id).getAttribute('aria-pressed') === 'true'});
    }
    attach('#chooseFolderBtn, #scanBtn', workbuddyFilingDraft);
  } else if (document.getElementById('topAddBtn')) {
    const add = {cases:'create_case',home:'create_case',todos:'add_todo'};
    attach('#topAddBtn', () => ({kind:add[activeTab]}),
      {enabled:() => !!add[activeTab] && !document.getElementById('topAddMenu').classList.contains('open')});
    attach('#tabs [data-tab="cases"]', () => ({kind:'find_case', text:activeTab === 'cases' ? document.querySelector('.list-hero input[data-apex-page-search]')?.value : ''}));
    attach('#tabs [data-tab="caseCalendar"], #tabs [data-tab="hearings"]', () => ({kind:'today'}));
    attach('#tabs [data-tab="preservations"], #tabs [data-tab="appeals"]', () => ({kind:'deadlines'}));
  } else if (document.querySelector('.archive-header')) {
    attach('.archive-header h1', () => ({kind:'archive', caseId:caseId()}));
    attach('#scanButton', () => ({kind:'inventory', caseId:caseId()}));
  } else if (!document.documentElement.classList.contains('archive-picker')) {
    attach('#caseTitle', () => ({kind:'inventory', caseId:caseId()}));
  }
})();
