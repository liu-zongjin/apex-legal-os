// Reuse the task center's shortcut catalog, ordering controls and local preferences.
(() => {
  const wb = window.StellaWorkBuddy;
  if (!wb?.workspacePins) return;
  let cards = false;
  function render(root,agent,data) {
    const items = wb.workspaceActions(data.shortcuts);
    const sidebar = wb.workspacePins.preferences(items,agent);
    const {pins,savePins,key} = wb.favoriteCards;
    const favorites = {
      label:'常用', limit:6, actions:sidebar.actions, defaults:()=>null,
      load:() => pins(items,data).map(item=>item.id),
      save:(ids,output) => savePins(ids===null ? null : JSON.stringify(ids),data,output)
    };
    root.innerHTML = `
      <div class="tcp-pins-toolbar">
        <div class="tcp-pins-view" role="group" aria-label="编辑快捷操作">
          <button type="button" class="tcp-button" data-pins-view="sidebar">左侧工作区</button>
          <button type="button" class="tcp-button" data-pins-view="cards">常用卡片</button>
        </div>
        <button type="button" class="tcp-link" id="wb-pins-reset">恢复默认</button>
      </div>
      <div class="tcp-row">
        <div class="tcp-copy"><strong id="wb-pins-label"></strong><small id="wb-pins-description"></small></div>
        <button type="button" id="wb-pins-shared" class="settings-switch" role="switch" aria-label="所有 AI 共用工作区">
          <span class="settings-switch-thumb" aria-hidden="true"></span>
        </button>
      </div>
      <div class="wb-pins-body">
        <section>
          <h3>已添加 <small id="wb-pins-count"></small><small id="wb-pins-hint">拖动排序</small></h3>
          <div id="wb-pin-order" role="list" aria-label="已添加的操作" data-reorder-list></div>
          <span id="wb-pins-position" role="status"></span>
        </section>
        <section>
          <input type="search" placeholder="搜索可添加的操作" id="wb-pin-search" aria-label="搜索可添加的操作" autocomplete="off">
          <div id="wb-pin-options"></div>
        </section>
      </div>
      <p id="wb-pins-feedback" role="status"></p>`;
    const controls = wb.workspacePins.bindEditor(root,true);
    const get = name => root.querySelector('#wb-pins-'+name);
    get('reset').prepend(wb.icon('recent'));
    root.querySelector('[data-pins-view="sidebar"]').prepend(wb.icon('pin'));
    root.querySelector('[data-pins-view="cards"]').prepend(wb.icon('save_article'));
    const toggle = get('shared');
    const views = root.querySelectorAll('[data-pins-view]');
    function refresh() {
      const shared = sidebar.shared();
      toggle.hidden = cards;
      toggle.setAttribute('aria-checked',String(shared));
      for (const button of views) button.setAttribute('aria-pressed',String((button.dataset.pinsView==='cards')===cards));
      get('label').textContent = cards ? wb.agentName(agent)+' 的常用卡片' : '所有 AI 共用工作区';
      get('description').textContent = cards ? '每个 AI 单独保存，最多 6 张。已满时，先移除一张再添加其他操作。'
        : shared ? '更改自动应用到所有 AI，各自只显示支持的操作。关闭后恢复各自的排列。'
        : '当前只调整 '+wb.agentName(agent)+' 的入口。首次共用时沿用当前排列。';
      controls.open(cards ? favorites : sidebar);
    }
    toggle.onclick = () => {
      if (sidebar.setShared(!sidebar.shared(),get('feedback'))) refresh();
    };
    for (const button of views) button.onclick = () => {
      cards = button.dataset.pinsView === 'cards';
      refresh();
    };
    refresh();
    const unwatch = sidebar.watch(() => { if (!cards) refresh(); });
    function updateCards(e) {
      if (cards && (!e.key || e.key===key(data))) refresh();
    }
    window.addEventListener('storage',updateCards);
    return () => {
      unwatch();
      window.removeEventListener('storage',updateCards);
    };
  }

  function mount(container,agent) {
    const root = wb.node('div','','tcp-card tcp-pins');
    container.replaceChildren(root);
    const controller = new AbortController();
    let dispose;
    async function load() {
      root.replaceChildren(wb.node('p','正在读取快捷操作…','tcp-note'));
      let data;
      try {
        const response = await fetch('/api/'+agent+'/settings',{cache:'no-store',signal:controller.signal});
        if (response.ok) data = await response.json();
      } catch { /* Offer an in-place retry if the local service is restarting. */ }
      if (controller.signal.aborted) return;
      if (!Array.isArray(data?.shortcuts)) {
        const retry = wb.node('button','重试','tcp-button');
        retry.onclick = load;
        root.replaceChildren(wb.node('p','未能读取快捷操作，请重试。','tcp-note'),retry);
        return;
      }
      dispose = render(root,agent,{...data,agent});
    }
    void load();
    return () => { controller.abort(); dispose?.(); };
  }
  window.StellaTaskPinSettings = {mount};
})();
