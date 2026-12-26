// Branding follows saved local grants, never the installed app or the selected tab.
(() => {
  if (!['localhost','127.0.0.1','[::1]'].includes(location.hostname)) return;
  const entry = document.getElementById('workbuddy-task-btn');
  const card = document.getElementById('workbuddy-card');
  const key = 'stella.taskAgent';
  let revision = 0;
  const center = window.StellaTaskCenter = {
    name:'AI扩展任务中心', workbuddy:false, codex:false,
    get recipient() {
      return this.codex === this.workbuddy ? 'AI 任务中心' : this.codex ? 'Codex' : 'WorkBuddy';
    },
    preferred() {
      if (this.workbuddy !== this.codex) return this.codex ? 'codex' : 'workbuddy';
      try { if (this.codex && localStorage.getItem(key) === 'codex') return 'codex'; } catch {}
      return 'workbuddy';
    },
    choose(agent) {
      try { localStorage.setItem(key,agent); } catch {}
    },
    update(flags) {
      if (typeof flags?.codex !== 'boolean' || typeof flags.workbuddy !== 'boolean') return;
      ++revision;
      const {workbuddy, codex} = flags;
      const dual = codex === workbuddy;
      const name = dual ? (codex ? 'AI 扩展任务中心' : 'AI扩展任务中心') :
        codex ? 'Codex 任务中心' : 'Workbuddy 任务中心';
      Object.assign(this, {workbuddy, codex, name});
      if (entry) {
        entry.setAttribute('aria-label',name);
        entry.title = name;
      }
      for (const label of document.querySelectorAll('[data-ai-title]')) label.textContent = name;
      for (const marks of document.querySelectorAll('[data-ai-marks]')) {
        marks.classList.toggle('ai-dual',dual);
        marks.querySelector('[data-logo=workbuddy]').hidden = !dual && !workbuddy;
        marks.querySelector('[data-logo=codex]').hidden = !dual && !codex;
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
          if (version === revision) this.update(data);
        }
      } catch { /* Preserve the last known labels while reconnecting. */ }
    }
  };
  if (entry || card || (window === top && location.pathname === '/case-manager')) {
    void center.refresh();
    window.addEventListener('focus', () => center.refresh());
    window.addEventListener('apex:app-ready', () => center.refresh(), {once:true});
    window.addEventListener('storage', e => { if (e.key === 'stella.taskState') center.refresh(); });
  }
})();
