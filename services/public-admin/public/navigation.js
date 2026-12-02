(() => {
  'use strict';

  const copy = {
    website: ['官网访问', '了解有多少浏览器访问官网，以及访客如何使用安装指引。'],
    application: ['应用统计', '了解最近有多少安装发来使用统计，以及它们使用的系统。'],
    messages: ['系统消息', '在这里撰写、预览、发布和撤回应用内公告。'],
  };
  const byId = id => document.getElementById(id);
  const statuses = new Map();
  const status = byId('status');
  const refresh = byId('refresh');
  const nav = document.querySelector('.admin-nav');
  const title = byId('page-title');
  const index = byId('section-index');
  let activeView;

  function showStatus() {
    const entry = statuses.get(activeView) || { text: '正在读取…', state: 'loading' };
    if (status.textContent !== entry.text) status.textContent = entry.text;
    status.dataset.state = entry.state;
    refresh.disabled = entry.state === 'loading';
    const data = byId(activeView + '-data');
    index.hidden = !index.childElementCount || Boolean(data?.hidden);
  }

  window.StellaAdmin = {
    setStatus(view, text, state) {
      statuses.set(view, { text, state });
      if (activeView === view) showStatus();
    },
    showLogin() { location.replace('/login?view=' + encodeURIComponent(activeView)); },
  };

  function selectView(moveFocus) {
    const hash = location.hash.slice(1);
    const view = Object.hasOwn(copy, hash) ? hash : 'website';
    if (view === activeView) return;
    activeView = view;
    document.body.dataset.view = view;
    const panel = byId('view-' + view);
    for (const key of Object.keys(copy)) byId('view-' + key).hidden = key !== view;
    for (const link of nav.querySelectorAll('a[data-view]')) {
      if (link.dataset.view === view) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    [title.textContent, byId('page-description').textContent] = copy[view];
    document.title = copy[view][0] + ' · Stella 管理后台';
    const sections = Array.from(panel.querySelectorAll('[data-section]'));
    index.replaceChildren(...sections.map(section => {
      const link = document.createElement('a');
      link.href = '#' + section.id;
      link.textContent = section.dataset.section;
      link.addEventListener('click', event => {
        event.preventDefault();
        const target = section instanceof HTMLDetailsElement ? section.querySelector('summary') : section;
        if (section instanceof HTMLDetailsElement) section.open = true;
        else section.tabIndex = -1;
        target.focus({ preventScroll: true });
        const top = window.scrollY + section.getBoundingClientRect().top;
        window.scrollTo({ top: top - index.offsetHeight - 16 });
      });
      return link;
    }));
    if (moveFocus) {
      window.scrollTo(0, 0);
      title.focus({ preventScroll: true });
    }
    showStatus();
    document.dispatchEvent(new CustomEvent('apex:admin-view', { detail: view }));
  }

  window.addEventListener('hashchange', () => selectView(true));
  nav.addEventListener('click', event => {
    if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    if (event.target.closest('a')?.dataset.view === activeView) {
      event.preventDefault();
      window.scrollTo(0, 0);
      title.focus({ preventScroll: true });
    }
  });
  document.querySelector('.skip-link').addEventListener('click', event => {
    event.preventDefault();
    title.focus();
  });
  byId('logout').addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      const result = await fetch('/api/logout', { method: 'POST' });
      if (!result.ok && result.status !== 401) throw new Error('logout_failed');
      location.replace('/login');
    } catch {
      status.textContent = '退出失败，请重试';
      status.dataset.state = 'error';
    } finally {
      button.disabled = false;
    }
  });

  selectView(false);
})();
