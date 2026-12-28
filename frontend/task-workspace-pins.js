// Only shortcut IDs are saved. The six "常用" cards retain their own order.
(() => {
  const wb = window.StellaWorkBuddy;
  if (!wb) return;
  const {node,icon} = wb;
  const sharedKey = 'stella.workspacePins.shared';
  function read(key) {
    try { return JSON.parse(localStorage.getItem(key)); }
    catch { return null; } // An invalid local preference must not block the workspace.
  }
  function write(key,value,feedback) {
    try { localStorage.setItem(key,JSON.stringify(value)); }
    catch {
      feedback.hidden = false;
      feedback.textContent = '无法保存工作区，请检查本机存储权限。';
      return false;
    }
    return true;
  }

  function preferences(items,agent) {
    const actions = new Map(items.map(item=>[item.id,item]));
    const individualKey = 'stella.workspacePins.' + (agent || 'workbuddy');
    const defaults = () => actions.has('pleadings') ? ['pleadings'] : [];
    function load() {
      const shared = read(sharedKey);
      const saved = shared?.enabled ? shared.ids : read(individualKey);
      return Array.isArray(saved) ? [...new Set(saved)].filter(id=>actions.has(id)) : defaults();
    }
    function save(ids,feedback) {
      const shared = read(sharedKey);
      if (!shared?.enabled) return write(individualKey,ids,feedback);
      // Keep shortcuts like WorkBuddy schedules when another AI edits the shared list.
      const merged = ids.slice();
      if (Array.isArray(shared.ids)) shared.ids.forEach((id,index) => {
        if (typeof id === 'string' && !actions.has(id)) merged.splice(index,0,id);
      });
      return write(sharedKey,{enabled:true,ids:merged},feedback);
    }
    function setShared(enabled,feedback) {
      const saved = read(sharedKey);
      return write(sharedKey,{enabled,ids:Array.isArray(saved?.ids) ? saved.ids : load()},feedback);
    }
    function watch(callback) {
      const changed = e => {
        if (!e.key || e.key===sharedKey || e.key===individualKey) callback();
      };
      window.addEventListener('storage',changed);
      return () => window.removeEventListener('storage',changed);
    }
    return {actions,defaults,load,save,setShared,watch,shared:()=>!!read(sharedKey)?.enabled};
  }

  // The sidebar stages changes until 完成. The settings page persists each edit.
  function bindEditor(root,autosave) {
    const get = name => root.querySelector('#wb-' + name);
    const order = get('pin-order'), options = get('pin-options');
    const query = get('pin-search'), feedback = get('pins-feedback');
    let layout, editing;
    function change(next) {
      feedback.textContent = '';
      if (autosave && !layout.save(next,feedback)) return false;
      editing = next ?? layout.load();
      return true;
    }
    function showOptions() {
      options.replaceChildren();
      const text = query.value.trim().toLowerCase();
      for (const item of layout.actions.values()) {
        if (editing.includes(item.id)) continue;
        if (text && ![item.title,item.group,item.subtitle].join(' ').toLowerCase().includes(text)) continue;
        const button = node('button',item.title);
        button.setAttribute('aria-label','添加到'+(layout.label || '工作区')+' · '+item.title);
        if (layout.limit) button.disabled = editing.length >= layout.limit;
        button.append(icon('add'));
        button.prepend(icon(item.id));
        button.onclick = () => {
          const index = [...options.children].indexOf(button);
          if (!change([...editing,item.id])) return;
          populate();
          order.scrollTop = order.scrollHeight;
          const target = options.children[index] || options.lastElementChild;
          (target && !target.disabled ? target : query).focus({preventScroll:true});
        };
        options.append(button);
      }
      if (!options.childElementCount) options.append(node('p',editing.length===layout.actions.size?'已添加全部操作':'没有匹配的操作'));
    }
    function populate() {
      feedback.textContent = '';
      get('pins-position').textContent = '';
      get('pins-count').textContent = editing.length + (layout.limit ? ' / '+layout.limit : ' 项');
      get('pins-hint').hidden = editing.length < 2;
      order.replaceChildren();
      editing.forEach(id => {
        const {title} = layout.actions.get(id);
        const row = node('div');
        row.setAttribute('role','listitem');
        if (editing.length > 1) {
          const grip = node('button','','apex-reorder-grip');
          grip.title = '拖动排序，也可用上下方向键移动';
          grip.setAttribute('aria-label','移动'+title+'，'+grip.title);
          row.append(grip);
        }
        const remove = node('button','','wb-pin-minus');
        remove.title = '从'+(layout.label || '工作区')+'移除 · '+title;
        remove.setAttribute('aria-label',remove.title);
        remove.append(icon('minus'));
        remove.onclick = () => {
          const index = editing.indexOf(id);
          if (!change(editing.filter(key=>key!==id))) return;
          populate();
          ((order.children[index]||order.lastElementChild)?.querySelector('.wb-pin-minus')||query).focus();
        };
        row.append(icon(id),node('span',title),remove);
        order.append(row);
      });
      if (!editing.length) order.append(node('p','从列表中添加你常用的操作。'));
      showOptions();
    }
    order.addEventListener('apex:reorder', ({detail:{row,from,to}}) => {
      const next = editing.slice();
      const [id] = next.splice(from,1);
      next.splice(to,0,id);
      if (!change(next)) return;
      const target = order.children[to];
      if (to < from) target.before(row);
      else target.after(row);
      row.querySelector('.apex-reorder-grip').focus({preventScroll:true});
      row.scrollIntoView({block:'nearest'});
      get('pins-position').textContent = layout.actions.get(id).title+'已移至第 '+(to+1)+' 位';
    });
    query.oninput = showOptions;
    get('pins-reset').onclick = () => {
      if (!change(layout.defaults())) return;
      query.value = '';
      populate();
    };
    return {
      open(model) {
        layout = model;
        editing = layout.load();
        query.value = '';
        populate();
        order.scrollTop = options.scrollTop = 0;
      },
      save:() => layout.save(editing,feedback)
    };
  }

  wb.workspacePins = {preferences,bindEditor};
  const get = name => document.getElementById('wb-' + name);
  const edit = get('manage-pins'), list = get('pinned'), pleading = get('pleadings');
  if (!edit) return;
  const editor = get('pin-editor'), controls = bindEditor(editor,false);
  let layout, ids = [], unwatch;
  function setPin(button) {
    const id = button.dataset.pinAction;
    const pinned = ids.includes(id);
    button.setAttribute('aria-pressed',String(pinned));
    button.title = (pinned ? '从工作区移除' : '添加到工作区') + ' · ' + layout.actions.get(id).title;
    button.setAttribute('aria-label',button.title);
  }
  function showList() {
    ids = layout.load();
    const y = list.scrollTop, x = list.scrollLeft;
    list.replaceChildren();
    list.hidden = !ids.length;
    for (const id of ids) {
      const item = layout.actions.get(id);
      const button = id === 'pleadings' ? pleading : node('button',item.title);
      if (id !== 'pleadings') button.prepend(icon(id));
      button.dataset.workspaceAction = id;
      if (id !== 'pleadings') button.title = item.subtitle || item.title;
      list.append(button);
    }
    list.scrollTop = y;
    list.scrollLeft = x;
    for (const button of get('grid').querySelectorAll('[data-pin-action]')) {
      if (layout.actions.has(button.dataset.pinAction)) setPin(button);
    }
    wb.updateWorkspaceNav?.();
  }
  function configure(items,agent) {
    unwatch?.();
    layout = preferences(items,agent);
    edit.hidden = !items.length;
    function refresh() {
      if (editor.open) editor.close();
      showList();
      get('pins-info').textContent = layout.shared()
        ? '所有 AI 共用此排列，各自只显示支持的操作。常用卡片保持不变。'
        : '仅更改本机 ' + wb.agentName(agent) + ' 的工作区，常用卡片保持不变。';
    }
    refresh();
    unwatch = layout.watch(refresh);
  }
  function addControl(card,item) {
    if (!layout.actions.has(item.id)) return;
    const button = node('button','','wb-card-pin');
    button.dataset.pinAction = item.id;
    button.append(icon('pin'));
    setPin(button);
    button.onclick = () => {
      const remove = ids.includes(item.id);
      const status = get('results');
      if (!layout.save(remove ? ids.filter(id=>id!==item.id) : [...ids,item.id],status)) return;
      showList();
      status.hidden = false;
      status.textContent = '「' + item.title + '」' + (remove?'已从工作区移除，仍可在快捷操作中找到。':'已添加到工作区。');
      if (!remove) {
        list.scrollTop = list.scrollHeight;
        list.scrollLeft = list.scrollWidth;
      }
    };
    card.append(button);
  }
  edit.onclick = () => {
    controls.open(layout);
    editor.showModal();
    get('pin-search').focus({preventScroll:true});
  };
  get('pins-close').onclick = get('pins-cancel').onclick = () => editor.close();
  get('pins-save').onclick = () => {
    if (!controls.save()) return;
    showList();
    editor.close();
  };
  editor.onclose = () => edit.focus({preventScroll:true});
  Object.assign(wb.workspacePins,{configure,addControl});
})();
