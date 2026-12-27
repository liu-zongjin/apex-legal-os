// A small panel in a desktop window must never opt its iframe into phone UI.
(() => {
  'use strict';
  const host = window.top;
  try {
    if (host.location.origin !== location.origin) return;
  } catch {
    return; // A cross-origin embed does not own the Stella workspace.
  }
  const device = host.navigator;
  if (/LegalKB-NativeShell|Windows NT/i.test(device.userAgent)) return;
  if (!(device.standalone || /iPhone|iPod|iPad|Android|Mobile/i.test(device.userAgent)
      || host.matchMedia('(pointer: coarse) and (hover: none)').matches)) return;

  const { page, sheet } = document.currentScript.dataset;
  // The offline shell caches these styles at the loader's version.
  const revision = new URL(document.currentScript.src).search;
  const root = document.documentElement;
  const compact = host.matchMedia('(max-width: 760px)');
  const landscape = host.matchMedia('(orientation: landscape) and (max-width: 1024px) and (max-height: 540px)');
  let restoreBar;
  function update() {
    const active = compact.matches || landscape.matches;
    root.classList.toggle('stella-mobile', active);
    if (page === 'index' && window === host) {
      for (const reader of document.querySelectorAll('.tab-page > .tab-article-detail')) {
        if (active) setupMobileArticleReader(reader);
        else reader.restoreMobileReader?.();
      }
      if (compact.matches && !restoreBar) restoreBar = mountPhoneBar();
      if (!compact.matches && restoreBar) {
        restoreBar();
        restoreBar = null;
      }
    }
    if (!active || root.dataset.mobilePage) return;
    root.dataset.mobilePage = page;
    for (const name of ['layout', sheet].filter(Boolean)) {
      const link = document.createElement('link');
      link.rel = 'stylesheet';
      link.media = 'screen';
      link.href = '/static/mobile-' + name + '.css' + revision;
      document.head.append(link);
    }
  }

  // Keep the scroll container, note anchors and search results intact. Only
  // move the controls, including on rotation from a wider tablet layout.
  if (page === 'index' && window === host) window.setupMobileArticleReader = setupMobileArticleReader;
  function setupMobileArticleReader(reader) {
    if (!root.classList.contains('stella-mobile') || reader.restoreMobileReader) return;
    const toolbar = reader.querySelector('.tab-article-toolbar');
    const title = reader.querySelector('.tab-article-title');
    const search = reader.querySelector('.reader-search');
    const scroller = reader.querySelector('.tab-article-body');
    const tabId = reader.closest('.tab-page').id;
    const panel = document.createElement('section');
    panel.className = 'mobile-reader-panel';
    panel.id = 'mobile-reader-panel-' + tabId;
    panel.hidden = true;
    panel.setAttribute('aria-label', '文章信息与操作');
    panel.innerHTML = '<header><strong></strong></header>';
    const find = document.createElement('button');
    find.type = 'button';
    find.className = 'mobile-reader-find';
    find.setAttribute('aria-label', '搜索正文');
    find.innerHTML = '<svg class="reader-icon" width="20" height="20" aria-hidden="true"><use href="#reader-icon-search"/></svg><span>完成</span>';
    const more = document.createElement('button');
    more.type = 'button';
    more.className = 'mobile-reader-more';
    more.setAttribute('aria-controls', panel.id);
    more.setAttribute('aria-label', '文章信息与操作');
    more.setAttribute('aria-expanded', 'false');
    more.innerHTML = '<svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="5" cy="12" r="1.8"/><circle cx="12" cy="12" r="1.8"/><circle cx="19" cy="12" r="1.8"/></svg>';
    const slots = [];
    function move(selector, parent) {
      const el = reader.querySelector(selector);
      const slot = document.createComment('reader-control');
      el.replaceWith(slot);
      slots.push([slot, el]);
      parent.append(el);
    }
    move('.article-title-edit-btn', panel.querySelector('header'));
    move('.article-law-info', panel);
    move('.tab-article-meta', panel);
    move('.reader-search', toolbar);
    move('.reader-sidebar-toggle', toolbar);
    move('.tab-article-toolbar-right', panel);
    move('.article-reading-actions', panel);
    toolbar.append(find, more, panel);
    toolbar.classList.add('mobile-reader-bar');
    const controller = new AbortController();
    const signal = controller.signal;
    function setPanel(open) {
      panel.hidden = !open;
      more.setAttribute('aria-expanded', String(open));
      if (open) {
        panel.querySelector('strong').textContent = title.textContent;
        panel.scrollTop = 0;
      }
    }
    function setFind(open) {
      toolbar.classList.toggle('finding', open);
      find.setAttribute('aria-label', open ? '完成搜索' : '搜索正文');
      if (open) search.querySelector('input').focus({preventScroll: true});
      else {
        clearTabDetailSearch(tabId);
        find.focus({preventScroll: true});
      }
    }
    more.onclick = () => setPanel(panel.hidden);
    find.onclick = () => setFind(!toolbar.classList.contains('finding'));
    toolbar.addEventListener('click', event => {
      reader.classList.remove('reading-quiet');
      if (event.target === title) setPanel(panel.hidden);
      else if (event.target.closest('.reader-sidebar-toggle,.mobile-reader-find,.article-reading-action,.btn-icon,.article-law-check')) setPanel(false);
    }, {signal});
    reader.addEventListener('pointerdown', event => {
      if (!toolbar.contains(event.target) && !panel.hidden) setPanel(false);
    }, {signal});
    reader.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || event.isComposing || event.defaultPrevented) return;
      if (!panel.hidden) {
        setPanel(false);
        more.focus({preventScroll: true});
      } else if (toolbar.classList.contains('finding')) setFind(false);
      else return;
      event.preventDefault();
      event.stopPropagation();
    }, {signal});

    // A deliberate vertical swipe hides the dock. Programmatic jumps, note
    // selection, search and restoring a saved position never trigger it.
    let start;
    scroller.addEventListener('touchstart', event => {
      start = event.touches.length === 1 && !event.target.closest('.article-knowledge-list.is-expanded')
        ? event.touches[0] : null;
    }, {passive: true, signal});
    scroller.addEventListener('touchmove', event => {
      if (!start || event.touches.length !== 1 || !compact.matches) return;
      const touch = event.touches[0];
      const dy = touch.clientY - start.clientY;
      if (Math.abs(dy) < 24 || Math.abs(dy) < Math.abs(touch.clientX - start.clientX)) return;
      if (dy > 0) reader.classList.remove('reading-quiet');
      else if (!toolbar.classList.contains('finding') && window.getSelection()?.isCollapsed &&
               scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop > 80) {
        reader.classList.add('reading-quiet');
      }
      start = touch;
    }, {passive: true, signal});
    scroller.addEventListener('click', () => reader.classList.remove('reading-quiet'), {signal});
    reader.restoreMobileReader = () => {
      controller.abort();
      for (const [slot, el] of slots) slot.replaceWith(el);
      find.remove();
      more.remove();
      panel.remove();
      reader.classList.remove('reading-quiet');
      toolbar.classList.remove('mobile-reader-bar', 'finding');
      toolbar.style.removeProperty('--reading-progress');
      delete reader.restoreMobileReader;
    };
  }

  // Keep the original actions, including controls inserted after startup by
  // the message and offline modules. Only their container changes on phones.
  function mountPhoneBar() {
    const bar = document.getElementById('tab-bar');
    const tabs = document.getElementById('tab-bar-tabs');
    const actions = bar?.querySelector('.tab-bar-actions');
    const home = document.getElementById('tab-bar-home-btn');
    const tools = document.getElementById('tools-anchor');
    if (!tabs || !actions || !home || !tools) return;

    const nav = document.createElement('nav');
    nav.id = 'mobile-navigation';
    nav.setAttribute('aria-label', '主导航');
    nav.innerHTML = `
      <button type="button" id="mobile-bar-cases">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2.5 8.5V6.2A2.2 2.2 0 0 1 4.7 4h4.6l2.6 2.7h7.4a2.2 2.2 0 0 1 2.2 2.2v8.9a2.2 2.2 0 0 1-2.2 2.2H4.7a2.2 2.2 0 0 1-2.2-2.2zM3 10h18M6.5 14h4"/></svg>
        <span>案件</span>
      </button>
      <button type="button" id="mobile-bar-pages" aria-haspopup="dialog" aria-controls="open-pages-overview">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 15V6.5A3.5 3.5 0 0 1 6.5 3H15"/><rect x="7" y="7" width="14" height="14" rx="3.5"/></svg>
        <span>页面</span>
      </button>
      <button type="button" id="mobile-bar-more" aria-haspopup="dialog" aria-controls="mobile-more-sheet" aria-expanded="false">
        <svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="4.5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19.5" cy="12" r="1"/></svg>
        <span>更多</span>
      </button>`;
    const sheet = document.createElement('dialog');
    sheet.id = 'mobile-more-sheet';
    sheet.setAttribute('aria-labelledby', 'mobile-more-title');
    sheet.innerHTML = `<header><strong id="mobile-more-title" tabindex="-1" autofocus>更多</strong>
      <button type="button" aria-label="关闭更多"><i class="apex-close-icon" aria-hidden="true"></i></button></header>`;
    const cases = nav.querySelector('#mobile-bar-cases');
    const pages = nav.querySelector('#mobile-bar-pages');
    const more = nav.querySelector('#mobile-bar-more');
    const manage = document.createElement('button');
    manage.type = 'button';
    manage.id = 'mobile-manage-group';
    manage.setAttribute('aria-haspopup', 'menu');
    manage.innerHTML = `<svg viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" fill="none" aria-hidden="true">
      <path d="M4 5h.5M4 12h.5M4 19h.5M9 5h11M9 12h11M9 19h11"/></svg>管理本组页面`;
    actions.querySelector('#tab-bar-close-all-btn').before(manage);
    // Neighbouring actions may be removed at startup on LAN connections.
    const toolsSlot = document.createComment('tools-anchor');
    tools.before(toolsSlot);
    const homeText = document.createElement('span');
    homeText.textContent = '首页';
    home.append(homeText);
    nav.prepend(home);
    cases.after(tools);
    bar.append(nav, sheet);
    sheet.append(actions);

    const group = () => tabs.querySelector('[data-workspace-group="case-manager"]');
    cases.onclick = () => {
      if (window.StellaOffline?.offline) return window.StellaOfflineView.open('cases');
      // Reuse single-page selection and the multi-page case overview.
      const existing = group();
      if (existing) existing.click();
      else activateCaseHome();
    };
    pages.onclick = () => openPagesOverview();
    manage.onclick = event => {
      event.stopPropagation();
      const kind = tabs.querySelector('[data-workspace-group].active')?.dataset.workspaceGroup;
      if (kind) showWorkspaceTabMenu(kind, true);
    };
    more.onclick = () => {
      hideAllTabGroupMenus();
      sheet.showModal();
      more.setAttribute('aria-expanded', 'true');
    };
    sheet.addEventListener('keydown', event => event.stopPropagation());
    sheet.addEventListener('close', () => more.setAttribute('aria-expanded', 'false'));
    sheet.addEventListener('click', event => {
      if (event.target === sheet || event.target.closest('button')) {
        // Release the modal before an action opens its own panel or prompt.
        sheet.close();
        more.focus({preventScroll: true});
      }
    }, true);
    function highlight() {
      manage.hidden = !tabs.querySelector('[data-workspace-group].active');
      const active = document.body.classList.contains('main-tab-active') ? home
        : group()?.classList.contains('active') ? cases : pages;
      for (const button of [home, cases, pages]) {
        if (button === active) button.setAttribute('aria-current', 'page');
        else button.removeAttribute('aria-current');
      }
      const count = Array.from(tabs.querySelectorAll('.workspace-tab-count'))
        .reduce((sum, badge) => sum + Number(badge.textContent), 0);
      pages.setAttribute('aria-label', '页面总览，已打开 ' + count + ' 个页面');
    }
    const observer = new MutationObserver(highlight);
    observer.observe(tabs, {childList: true});
    highlight();
    return () => {
      observer.disconnect();
      if (sheet.open) sheet.close();
      manage.remove();
      toolsSlot.replaceWith(tools);
      homeText.remove();
      home.removeAttribute('aria-current');
      actions.append(home);
      bar.append(actions);
      nav.remove();
      sheet.remove();
    };
  }
  function watch() {
    compact.addEventListener('change', update);
    landscape.addEventListener('change', update);
    update();
  }
  watch();
  window.addEventListener('pagehide', () => {
    compact.removeEventListener('change', update);
    landscape.removeEventListener('change', update);
  });
  window.addEventListener('pageshow', event => { if (event.persisted) watch(); });
})();
