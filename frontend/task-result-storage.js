(() => {
  'use strict';
  const host = document.getElementById('task-result-storage');
  if (!host) return;
  const section = host.closest('.settings-section');
  const agents = {codex:'Codex', workbuddy:'WorkBuddy', kimi:'Kimi', harness:'DeepSeek Harness'};
  let generation = 0;

  function node(tag, text = '', cls = '') {
    const el = document.createElement(tag);
    el.textContent = text;
    el.className = cls;
    return el;
  }
  function button(text, action, cls) {
    const el = node('button', text, cls);
    el.type = 'button';
    el.addEventListener('click', action);
    return el;
  }
  function size(bytes) {
    const unit = Math.min(3, Math.floor(Math.log2(Math.max(bytes, 1)) / 10));
    return (bytes / 1024 ** unit).toLocaleString('zh-CN', {maximumFractionDigits:1}) +
      ' ' + ['B', 'KB', 'MB', 'GB'][unit];
  }
  async function request(agent, body) {
    const response = await fetch('/api/' + agent + '/tasks/storage', {
      method:'POST', cache:'no-store', credentials:'same-origin',
      headers:{'Content-Type':'application/json', 'X-Stella-Tasks':'1'}, body:JSON.stringify(body)
    });
    const data = await response.json();
    if (!response.ok) throw new Error(response.status === 403 ? '未连接或无权限' :
      (typeof data.detail === 'string' ? data.detail : '读取失败，请刷新重试。'));
    return data;
  }
  function editor(agent, data, box) {
    const form = node('fieldset');
    const dates = node('div', '', 'trs-line');
    const result = node('div', '', 'trs-result');
    result.setAttribute('role','status');
    const filters = {};
    function change(key, value) {
      if (value === '' || value === undefined) delete filters[key];
      else filters[key] = value;
      result.replaceChildren();
    }
    for (const [key, label] of [['from','创建日期从'],['to','至']]) {
      const input = node('input');
      input.type = 'date';
      input.setAttribute('aria-label',label);
      input.addEventListener('input', () => change(key, input.value));
      const field = node('label',label);
      field.append(input);
      dates.append(field);
    }
    const cases = node('div', '', 'trs-cases');
    const menu = node('div');
    menu.hidden = true;
    const search = node('input');
    search.type = 'search';
    search.placeholder = '搜索案名或案件编号';
    search.setAttribute('aria-label',search.placeholder);
    const list = node('div', '', 'trs-options');
    function toggle(open) {
      menu.hidden = !open;
      choose.setAttribute('aria-expanded', String(open));
      if (open) { result.replaceChildren(); search.value = ''; showCases(); search.focus(); }
    }
    const choose = button('全部案件', () => toggle(menu.hidden));
    function showCases() {
      const q = search.value.trim().toLowerCase();
      const rows = data.cases.filter(c => (c.name + ' ' + c.id).toLowerCase().includes(q));
      list.replaceChildren();
      function add(name, id) {
        list.append(button(name, () => {
          change('case_id',id);
          choose.textContent = name;
          toggle(false);
          choose.focus();
        }));
      }
      add('全部案件');
      let start = 0;
      function more() {
        for (const item of rows.slice(start, start + 15)) {
          add(item.id ? item.name + ' · #' + item.id : item.name, item.id);
        }
        start += 15;
        if (start < rows.length) list.append(button('显示更多案件', e => {e.currentTarget.remove(); more();}));
      }
      more();
      if (!rows.length) list.append(node('small','没有匹配的案件'));
    }
    search.addEventListener('input',showCases);
    menu.append(search,list);
    cases.append(node('span','关联案件'),choose,menu);
    const types = node('div','','trs-line');
    types.append(node('span','任务类型'));
    for (const type of ['', ...data.types]) {
      const item = button(type || '全部类型', () => {
        change('type',type);
        for (const option of types.querySelectorAll('button')) option.setAttribute('aria-pressed',String(option === item));
      });
      item.setAttribute('aria-pressed',String(!type));
      types.append(item);
    }
    async function run(confirmation) {
      toggle(false);
      const deleting = !!confirmation;
      const id = generation;
      form.disabled = true;
      result.textContent = deleting ? '正在清理…' : '正在核对记录…';
      try {
        const reply = await request(agent,{op:deleting ? 'clear':'preview', filters, confirmation});
        if (id !== generation) return;
        if (deleting) {
          const msg = '已清理 ' + agents[agent] + ' 的 ' + reply.count + ' 条本机会话。';
          load(msg + (reply.compacted === false ? '部分空间将在数据库内复用。' : ''));
          window.openStorageModal?.(true);
          return;
        }
        if (!form.isConnected) return;
        const range = filters.from || filters.to ? (filters.from || '不限') + ' 至 ' + (filters.to || '不限') : '全部日期';
        const scope = [agents[agent], range, choose.textContent, filters.type || '全部类型'];
        result.replaceChildren(node('strong', '可清理 ' + reply.count + ' 条 · ' + size(reply.bytes)),
          node('small',scope.join(' · ')),
          node('small','已跳过 ' + reply.stars + ' 条收藏、' + reply.busy + ' 条进行中的记录。'));
        if (reply.count) {
          result.append(node('p','将永久删除以上本机副本。原件、已另存的成果和操作记录不受影响，有效期内的临时会话仍可查看。'),
            button('取消', () => result.replaceChildren()),
            button('确认清理 ' + reply.count + ' 条', () => run(reply.confirmation), 'trs-danger'));
        }
      } catch (error) {
        result.textContent = error.message || '操作未完成，请刷新。';
      } finally { form.disabled = false; }
    }
    const actions = node('div','','trs-line');
    actions.append(button('重置', () => editor(agent,data,box)), button('预览清理', () => run(), 'trs-primary'));
    form.append(dates,cases,types,actions,result);
    box.replaceChildren(form);
  }
  async function load(message = '') {
    const id = ++generation;
    const head = node('div','','trs-line');
    head.append(node('strong','AI 会话记录'),button('刷新统计', () => load()));
    host.replaceChildren(head);
    if (message) host.append(node('p',message));
    host.append(node('small','统计当前账号在本机保存的会话内容，不含索引、原件和独立成果文件。实际释放空间以磁盘统计为准。'));
    const box = node('div');
    for (const [agent, name] of Object.entries(agents)) {
      if (['kimi','harness'].includes(agent) && !window.StellaTaskCenter?.[agent]) continue;
      const row = node('div','','trs-line trs-summary');
      const stats = node('span','正在统计…');
      row.append(node('b',name),stats);
      host.append(row);
      request(agent,{op:'summary'}).then(data => {
        if (id !== generation) return;
        stats.textContent = data.count + ' 条 · ' + size(data.bytes) + ' · 收藏 ' + data.stars + ' 条';
        if (!data.count) return;
        const open = button('管理记录', () => {
          const show = open.getAttribute('aria-expanded') !== 'true';
          for (const el of host.querySelectorAll('.trs-summary button')) {
            el.setAttribute('aria-expanded','false');
            el.textContent = '管理记录';
          }
          box.replaceChildren();
          if (!show) return;
          open.setAttribute('aria-expanded','true');
          open.textContent = '收起管理';
          row.after(box);
          editor(agent,data,box);
        });
        open.setAttribute('aria-expanded','false');
        row.append(open);
      }).catch(error => { stats.textContent = error.message || '暂时无法统计'; });
    }
  }
  section.addEventListener('settings:opened', () => load());
  section.addEventListener('settings:closed', () => { ++generation; host.replaceChildren(); });
})();
