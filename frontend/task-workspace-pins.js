// The sidebar stores only shortcut IDs. The six "常用" cards retain their own order.
(() => {
  const wb = window.StellaWorkBuddy;
  if (!wb) return;
  const {node,icon} = wb;
  const get = name => document.getElementById('wb-' + name);
  const edit = get('manage-pins'), list = get('pinned'), pleading = get('pleadings');
  const editor = get('pin-editor'), order = get('pin-order'), options = get('pin-options');
  const query = get('pin-search'), feedback = get('pins-feedback');
  let actions = new Map(), key, ids = [], editing = [];
  const defaults = () => actions.has('pleadings') ? ['pleadings'] : [];
  function load() {
    try {
      const saved = JSON.parse(localStorage.getItem(key));
      if (Array.isArray(saved)) return [...new Set(saved)].filter(id => actions.has(id));
    } catch { /* Invalid or unavailable local preferences do not block the task page. */ }
    return defaults();
  }
  function setPin(button) {
    const id = button.dataset.pinAction;
    const pinned = ids.includes(id);
    button.setAttribute('aria-pressed',String(pinned));
    button.title = (pinned ? '从工作区移除' : '添加到工作区') + ' · ' + actions.get(id).title;
    button.setAttribute('aria-label',button.title);
  }
  function showList() {
    const y = list.scrollTop, x = list.scrollLeft;
    list.replaceChildren();
    list.hidden = !ids.length;
    for (const id of ids) {
      const item = actions.get(id);
      const button = id === 'pleadings' ? pleading : node('button',item.title);
      if (id !== 'pleadings') button.prepend(icon(id));
      button.dataset.workspaceAction = id;
      if (id !== 'pleadings') button.title = item.subtitle || item.title;
      list.append(button);
    }
    list.scrollTop = y;
    list.scrollLeft = x;
    for (const button of get('grid').querySelectorAll('[data-pin-action]')) {
      if (actions.has(button.dataset.pinAction)) setPin(button);
    }
    wb.updateWorkspaceNav?.();
  }
  function save(next,output) {
    try { localStorage.setItem(key,JSON.stringify(next)); }
    catch {
      output.hidden = false;
      output.textContent = '无法保存工作区，请检查本机存储权限。';
      return false;
    }
    ids = next;
    showList();
    return true;
  }
  function configure(items,agent) {
    if (editor.open) editor.close();
    actions = new Map(items.map(item=>[item.id,item]));
    key = 'stella.workspacePins.' + (agent || 'workbuddy');
    edit.hidden = !items.length;
    ids = load();
    showList();
    get('pins-info').textContent = '仅更改本机 ' + (agent==='codex'?'Codex':'WorkBuddy') + ' 的工作区，常用卡片保持不变。';
  }
  function addControl(card,item) {
    if (!actions.has(item.id)) return;
    const button = node('button','','wb-card-pin');
    button.dataset.pinAction = item.id;
    button.append(icon('pin'));
    setPin(button);
    button.onclick = () => {
      const remove = ids.includes(item.id);
      const status = get('results');
      if (!save(remove ? ids.filter(id=>id!==item.id) : [...ids,item.id],status)) return;
      status.hidden = false;
      status.textContent = '「' + item.title + '」' + (remove?'已从工作区移除，仍可在快捷操作中找到。':'已添加到工作区。');
      if (!remove) {
        list.scrollTop = list.scrollHeight;
        list.scrollLeft = list.scrollWidth;
      }
    };
    card.append(button);
  }
  function control(label,mark,click) {
    const button = node('button','','wb-pin-'+mark);
    button.title = label;
    button.setAttribute('aria-label',label);
    button.append(icon(mark));
    button.onclick = click;
    return button;
  }
  function showOptions() {
    options.replaceChildren();
    const text = query.value.trim().toLowerCase();
    for (const item of actions.values()) {
      if (editing.includes(item.id)) continue;
      if (text && ![item.title,item.group,item.subtitle].join(' ').toLowerCase().includes(text)) continue;
      const button = node('button',item.title);
      button.setAttribute('aria-label','添加到工作区 · '+item.title);
      button.append(icon('add'));
      button.prepend(icon(item.id));
      button.onclick = () => {
        const index = [...options.children].indexOf(button);
        editing.push(item.id);
        populate();
        order.scrollTop = order.scrollHeight;
        (options.children[index] || options.lastElementChild || query).focus({preventScroll:true});
      };
      options.append(button);
    }
    if (!options.childElementCount) options.append(node('p',editing.length===actions.size?'已添加全部操作':'没有匹配的操作'));
  }
  function populate() {
    feedback.textContent = '';
    get('pins-count').textContent = editing.length + ' 项';
    order.replaceChildren();
    editing.forEach((id,index) => {
      const {title} = actions.get(id);
      const row = node('div');
      const move = offset => {
        const to = index + offset;
        editing.splice(to,0,editing.splice(index,1)[0]);
        populate();
        const target = order.children[to];
        const again = target.querySelector(offset<0?'.wb-pin-up':'.wb-pin-down');
        (again.disabled ? target.querySelector('button:enabled') : again).focus();
      };
      const up = control('上移'+title,'up',()=>move(-1));
      const down = control('下移'+title,'down',()=>move(1));
      up.disabled = !index;
      down.disabled = index===editing.length-1;
      const remove = control('从工作区移除 · '+title,'minus',()=>{
        editing.splice(index,1);
        populate();
        ((order.children[index]||order.lastElementChild)?.querySelector('.wb-pin-minus')||query).focus();
      });
      row.append(icon(id),node('span',title),up,down,remove);
      order.append(row);
    });
    if (!editing.length) order.append(node('p','从列表中添加你常用的操作。'));
    showOptions();
  }
  query.oninput = showOptions;
  edit.onclick = () => {
    editing = ids.slice();
    query.value = '';
    populate();
    editor.showModal();
    order.scrollTop = options.scrollTop = 0;
    query.focus({preventScroll:true});
  };
  get('pins-reset').onclick = () => { editing = defaults(); query.value = ''; populate(); };
  get('pins-close').onclick = get('pins-cancel').onclick = () => editor.close();
  get('pins-save').onclick = () => { if (save(editing,feedback)) editor.close(); };
  editor.onclose = () => edit.focus({preventScroll:true});
  wb.workspacePins = {configure,addControl};
})();
