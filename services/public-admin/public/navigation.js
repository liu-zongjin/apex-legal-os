(() => {
  'use strict';

  const views = { website: '官网访问', application: '应用统计', messages: '系统消息' };
  const byId = id => document.getElementById(id);
  const statuses = new Map();
  const status = byId('status');
  const refresh = byId('refresh');
  const nav = document.querySelector('.admin-nav');
  const title = byId('page-title');
  const index = byId('section-index');
  const menu = document.querySelector('.section-menu');
  const toggle = byId('section-toggle');
  const compact = matchMedia('(max-width: 820px), (max-width: 960px) and (max-height: 480px)');
  let activeView;
  let sections = [];
  let selected;
  let pending;
  let scheduled = false;

  function expandMenu(open) {
    toggle.setAttribute('aria-expanded', String(open));
    index.hidden = compact.matches && !open;
  }

  toggle.addEventListener('click', () => expandMenu(index.hidden));
  document.addEventListener('click', event => {
    if (compact.matches && !index.hidden && !menu.contains(event.target)) expandMenu(false);
  });
  menu.addEventListener('focusout', event => {
    if (event.relatedTarget && !menu.contains(event.relatedTarget)) expandMenu(false);
  });
  menu.addEventListener('keydown', event => {
    if (event.key === 'Escape' && compact.matches && !index.hidden) {
      expandMenu(false);
      toggle.focus();
    }
  });

  function offset() {
    return compact.matches ? menu.parentElement.offsetHeight + 16 : 32;
  }

  function selectSection(section) {
    if (!section || selected === section) return;
    selected = section;
    const link = index.children[sections.indexOf(section)];
    index.querySelector('[aria-current]')?.removeAttribute('aria-current');
    link.setAttribute('aria-current', 'location');
    byId('section-label').textContent = section.dataset.section;
  }

  function scheduleUpdate() {
    if (scheduled || document.hidden) return;
    scheduled = true;
    requestAnimationFrame(() => {
      scheduled = false;
      if (menu.hidden || toggle.disabled) return;
      const threshold = offset() + 8;
      const atEnd = window.innerHeight + window.scrollY >= document.documentElement.scrollHeight - 2;
      if (atEnd && selected && selected.getBoundingClientRect().top >= threshold - 10) return;
      let current = sections[0];
      for (const section of sections) {
        if (section.getBoundingClientRect().top > threshold) break;
        current = section;
      }
      selectSection(atEnd ? sections.at(-1) : current);
    });
  }

  function jump(section) {
    if (toggle.disabled) return;
    expandMenu(false);
    const details = section instanceof HTMLDetailsElement;
    if (details) section.open = true;
    else section.tabIndex = -1;
    (details ? section.querySelector('summary') : section).focus({ preventScroll: true });
    selectSection(section);
    const top = window.scrollY + section.getBoundingClientRect().top;
    window.scrollTo({ top: top - offset() });
  }

  function showStatus() {
    const entry = statuses.get(activeView) || { text: '正在读取…', state: 'loading' };
    if (status.textContent !== entry.text) status.textContent = entry.text;
    status.dataset.state = entry.state;
    refresh.disabled = entry.state === 'loading';
    const waiting = Boolean(byId(activeView + '-data')?.hidden);
    menu.hidden = !sections.length;
    toggle.disabled = waiting;
    if (waiting) index.setAttribute('aria-busy', 'true');
    else index.removeAttribute('aria-busy');
    for (const link of index.children) {
      if (waiting) link.setAttribute('aria-disabled', 'true');
      else link.removeAttribute('aria-disabled');
      link.tabIndex = waiting ? -1 : 0;
    }
    if (pending && !waiting) {
      jump(pending);
      pending = null;
    }
    scheduleUpdate();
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
    const section = byId(hash)?.closest('[data-section]');
    const view = Object.hasOwn(views, hash) ? hash : section?.closest('[id^="view-"]')?.id.slice(5) || 'website';
    pending = section;
    if (view === activeView) {
      if (!pending) window.scrollTo(0, 0);
      showStatus();
      return;
    }
    activeView = view;
    document.body.dataset.view = view;
    const panel = byId('view-' + view);
    for (const key of Object.keys(views)) byId('view-' + key).hidden = key !== view;
    for (const link of nav.querySelectorAll('a[data-view]')) {
      if (link.dataset.view === view) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    title.textContent = views[view];
    document.title = views[view] + ' · Stella 管理后台';
    sections = Array.from(panel.querySelectorAll('[data-section]'));
    selected = null;
    index.replaceChildren(...sections.map(section => {
      const link = document.createElement('a');
      link.href = '#' + section.id;
      link.textContent = section.dataset.section;
      link.addEventListener('click', event => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        jump(section);
      });
      return link;
    }));
    expandMenu(false);
    selectSection(sections[0]);
    if (moveFocus) {
      window.scrollTo(0, 0);
      title.focus({ preventScroll: true });
    }
    showStatus();
    document.dispatchEvent(new CustomEvent('apex:admin-view', { detail: view }));
  }

  compact.addEventListener('change', () => { expandMenu(false); scheduleUpdate(); });
  window.addEventListener('scroll', scheduleUpdate, { passive: true });
  window.addEventListener('resize', scheduleUpdate);
  document.addEventListener('toggle', scheduleUpdate, true);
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
    const error = byId('logout-error');
    button.disabled = true;
    error.hidden = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const result = await fetch('/api/logout', { method: 'POST', signal: controller.signal });
      if (result.status !== 401 && (!result.ok || !(await result.json()).ok)) throw new Error('logout_failed');
      location.replace('/login');
    } catch {
      error.hidden = false;
      error.textContent = '未能确认退出，请重试。';
    } finally {
      clearTimeout(timeout);
      button.disabled = false;
    }
  });

  // Recheck after the async tables render and after an archive expands.
  const overflowObserver = new ResizeObserver(entries => {
    for (const {target} of entries) {
      if (target.tagName === 'TABLE') {
        const wrap = target.parentElement;
        wrap.toggleAttribute('data-overflow', target.offsetWidth > wrap.clientWidth + 1);
      } else if (target.scrollHeight > target.clientHeight + 1) target.tabIndex = 0;
      else target.removeAttribute('tabindex');
    }
  });
  for (const item of document.querySelectorAll('.table > table, .analytics-grid .panel')) overflowObserver.observe(item);
  selectView(false);
})();
