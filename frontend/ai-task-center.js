// Display preferences narrow the entry list. Only actual local grants enable a recipient.
(() => {
  if (!['localhost','127.0.0.1','[::1]'].includes(location.hostname)) return;
  const entry = document.getElementById('workbuddy-task-btn');
  const card = document.getElementById('workbuddy-card');
  const key = 'stella.taskAgent';
  const agents = {
    workbuddy:{name:'WorkBuddy',icon:'/static/workbuddy-brand.png'},
    codex:{name:'Codex',icon:'/static/codex-brand.png'},
    kimi:{name:'Kimi',icon:'/static/kimi-brand.png'},
    harness:{name:'DeepSeek Harness',icon:'/static/harness-brand.png'}
  };
  const ids = Object.keys(agents);
  const displayKey = 'stella.taskCenter.display';
  function readDisplay() {
    let saved;
    try { saved = JSON.parse(localStorage.getItem(displayKey)); } catch { /* Defaults on restricted storage. */ }
    const visible = ids.filter(id => Array.isArray(saved?.visible) && saved.visible.includes(id));
    const choices = visible.length ? visible : ids;
    return {visible:choices, custom:!!visible.length, start:choices.includes(saved?.start) ? saved.start : '', toolbar:saved?.toolbar !== false};
  }
  let display = readDisplay(), revision = 0;
  function displayChanged() {
    display = readDisplay();
    center.paint();
    window.dispatchEvent(new Event('apex:task-display'));
  }
  window.addEventListener('storage', event => {
    if (event.key === displayKey || event.key === null) displayChanged();
  });
  const center = window.StellaTaskCenter = {
    name:'AI扩展任务中心', agents, workbuddy:false, codex:false, kimi:false, harness:false,
    get display() { return display; },
    setDisplay(changes) {
      const next = {...display,...changes};
      if (!next.custom) delete next.visible;
      localStorage.setItem(displayKey, JSON.stringify(next));
      displayChanged();
    },
    get connected() {
      return display.visible.filter(id => this[id]);
    },
    get logos() {
      return display.custom || !this.connected.length ? display.visible : this.connected;
    },
    get recipient() {
      const connected = this.connected;
      return connected.length === 1 ? agents[connected[0]].name : 'AI 任务中心';
    },
    preferred() {
      const connected = this.connected;
      if (display.start) return display.start;
      try {
        const saved = localStorage.getItem(key);
        if (connected.includes(saved)) return saved;
      } catch {}
      return connected[0] || display.visible[0];
    },
    choose(agent) {
      try { localStorage.setItem(key,agent); } catch {}
    },
    update(flags) {
      if (typeof flags?.codex !== 'boolean' || typeof flags.workbuddy !== 'boolean') return;
      ++revision;
      for (const id of ids) this[id] = flags[id] === true;
      this.checked = true;
      this.paint();
    },
    paint() {
      const logos = this.logos;
      const name = logos.length === 1
        ? (logos[0] === 'workbuddy' && !display.custom ? 'Workbuddy' : agents[logos[0]].name) + ' 任务中心'
        : this.connected.length || display.custom ? 'AI 扩展任务中心' : 'AI扩展任务中心';
      this.name = name;
      if (entry) {
        entry.hidden = !display.toolbar;
        if (!display.visible.includes(entry.dataset.taskReady)) delete entry.dataset.taskReady;
        entry.setAttribute('aria-label',name);
        entry.title = name;
      }
      for (const label of document.querySelectorAll('[data-ai-title]')) label.textContent = name;
      for (const marks of document.querySelectorAll('[data-ai-marks]')) {
        marks.classList.toggle('ai-dual',logos.length > 1);
        marks.classList.toggle('ai-triple',logos.length >= 3);
        marks.classList.toggle('ai-four',logos.length === 4);
        for (const img of marks.querySelectorAll('[data-logo]')) img.hidden = !logos.includes(img.dataset.logo);
      }
      if (entry && typeof tabState !== 'undefined') {
        const tab = tabState.tabs.find(t => t.type === 'workbuddy_manager');
        if (tab && tab.title !== name) {
          tab.title = name;
          document.querySelector('iframe.workbuddy-frame')?.setAttribute('title',name);
          renderTabs();
        }
      }
    },
    async refresh() {
      const version = ++revision;
      try {
        const res = await fetch('/api/ai-task-center', {cache:'no-store'});
        if (res.ok) {
          const data = await res.json();
          this.codexQuickConnect = res.headers.get('X-Stella-Codex-Quick-Connect') === '1';
          if (version === revision) this.update(data);
        }
      } catch { /* Preserve the last known labels while reconnecting. */ }
    }
  };
  if (entry || card || (window === top && location.pathname === '/case-manager')) {
    if (display.custom || !display.toolbar) center.paint();
    void center.refresh();
    window.addEventListener('focus', () => center.refresh());
    window.addEventListener('apex:app-ready', () => center.refresh(), {once:true});
    window.addEventListener('storage', e => { if (e.key === 'stella.taskState') center.refresh(); });
  }
})();
