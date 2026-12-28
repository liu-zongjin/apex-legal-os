// The composer and Settings use the same catalog and choices. Discovering a
// catalog never sends a test prompt or installs a client.
(() => {
  const strengths = {none:'关闭', minimal:'最低', low:'低', medium:'中', high:'高', xhigh:'很高',
    max:'最大', ultra:'超高', persistent:'持续'};
  const groups = {create_case:'从材料建案',filing:'自动化立案',other:'其他任务'};
  const wbKey = group => 'stella.workbuddy.model.' + group;
  const choiceKey = agent => 'stella.' + agent + '.modelChoice';
  function readChoice(agent) {
    try {
      const saved = JSON.parse(localStorage.getItem(choiceKey(agent)));
      if (typeof saved?.model === 'string') return {model:saved.model,effort:saved.effort || ''};
    } catch { /* An unavailable preference leaves model selection to the client. */ }
    return {};
  }

  async function readCatalog(agent, signal) {
    const direct = window.StellaWorkBuddy.direct(agent);
    const url = direct ? '/api/' + agent + '/check?models_only=1' : '/api/workbuddy/settings';
    const response = await fetch(url, {method:direct ? 'POST' : 'GET', cache:'no-store', signal});
    if (!response.ok) throw new Error('模型目录暂时不可用');
    const data = await response.json();
    if (direct && (data.changed_account || data.signed_in === false)) return null;
    const items = direct ? data.model_options : data.handoff_models;
    if (!Array.isArray(items)) throw new Error('未返回模型目录');
    return items;
  }

  // Announce only successful updates, without storing any duplicate defaults.
  const changes = typeof BroadcastChannel === 'function' ? new BroadcastChannel('apex:task-model-defaults') : null;
  async function setDefault(agent, shortcut, model) {
    const response = await fetch('/api/' + agent + '/tasks/model-default', {
      method:'POST', cache:'no-store', headers:{'X-Stella-Tasks':'1','Content-Type':'application/json'},
      body:JSON.stringify({shortcut,model})
    });
    const data = await response.json().catch(() => null);
    if (!response.ok || !data?.model_defaults || (data.model_defaults[shortcut] || '') !== model) {
      throw new Error(typeof data?.detail === 'string' ? data.detail : '请刷新模型目录后重试。');
    }
    changes?.postMessage({agent, defaults:data.model_defaults});
    return data.model_defaults;
  }

  function mount(container, agent) {
    const {node,workspaceActions,agentName,direct} = window.StellaWorkBuddy;
    const name = agentName(agent);
    const embedded = direct(agent);
    const controller = new AbortController();
    const {signal} = controller;
    const root = node('div','','tcp-models tcp-stack');
    const top = node('div','','tcp-row');
    const status = node('div','','tcp-note');
    status.setAttribute('role','status');
    const refresh = node('button','刷新模型目录','tcp-link');
    refresh.prepend(window.StellaWorkBuddy.icon('recent'));
    const intro=node('div','','tcp-copy');
    intro.append(node('strong','模型选择'),status);
    top.append(intro,refresh);
    const controls = node('div','','tcp-stack');
    root.append(top,controls);
    container.replaceChildren(root);
    let catalog = [], defaults = {}, actions = [];
    const announce = (message, error=false) => {
      status.textContent = message;
      status.classList.toggle('tcp-error',error);
    };
    function row(parent, title, label=title) {
      const box = node('label','','tcp-row');
      const select = node('select','','tcp-select');
      select.setAttribute('aria-label',label);
      const labelText = node('span','','tcp-copy');
      labelText.append(node('strong',title));
      box.append(labelText,select);
      parent.append(box);
      return select;
    }
    function fill(select, options, value) {
      select.replaceChildren(...options.map(([id,title]) => new Option(title,id)));
      select.value = value;
      if (value && select.selectedIndex === -1) {
        const missing = new Option(value + '（请重选）',value);
        missing.disabled = true;
        select.append(missing);
        select.value = value;
      }
      select.title = select.selectedOptions[0]?.label || '';
    }
    function modelList(select, label, value) {
      fill(select,[['',label],...catalog.map(item=>[item.model,item.name])],value);
    }
    function saveLocal(key, value) {
      try {
        if (value) localStorage.setItem(key,value);
        else localStorage.removeItem(key);
        announce('已保存到本机。');
      } catch {
        announce('未能保存，请检查本机存储权限。',true);
      }
    }
    const general = node('div','','tcp-card');
    function renderGeneral() {
      general.replaceChildren();
      if (embedded) {
        let choice = readChoice(agent);
        const model = row(general,'通用模型');
        modelList(model,'跟随 ' + name,choice.model || '');
        const effort = row(general,'思考强度');
        function update() {
          model.value = choice.model || '';
          model.title = model.selectedOptions[0]?.label || '';
          const selected = catalog.find(item=>item.model === choice.model);
          const levels = selected?.efforts || [];
          const options = levels.map(id=>[id,(strengths[id] || id) + (id === selected.default ? '（默认）' : '')]);
          if (!selected?.default) options.unshift(['',levels.length ? '模型默认' : selected ? '此模型不支持调整' : '请先选择模型']);
          fill(effort,options,choice.effort || selected?.default || '');
          effort.disabled = !levels.length;
        }
        model.onchange = () => {
          const selected = catalog.find(item=>item.model === model.value);
          saveLocal(choiceKey(agent),JSON.stringify({model:model.value,effort:selected?.default || ''}));
          choice = readChoice(agent);
          update();
        };
        effort.onchange = () => {
          saveLocal(choiceKey(agent),JSON.stringify({...choice,effort:effort.value}));
          choice = readChoice(agent);
          update();
        };
        update();
      } else {
        for (const [group,title] of Object.entries(groups)) {
          const key = wbKey(group);
          const model = row(general,title,title + ' · 通用模型');
          function sync() {
            let selected = '';
            try { selected = localStorage.getItem(key) || ''; }
            catch { announce('无法读取本机模型偏好。',true); }
            modelList(model,'跟随 WorkBuddy',selected);
          }
          sync();
          model.onchange = () => { saveLocal(key,model.value); sync(); };
        }
      }
    }

    const exceptions = node('div','','tcp-card');
    const task = row(exceptions,'快捷操作');
    const override = row(exceptions,'专用模型');
    const assigned = node('div','','tcp-doc-actions');
    const feedback = node('div','','tcp-note');
    feedback.setAttribute('role','status');
    function showOverride() {
      task.title = task.selectedOptions[0]?.label || '';
      modelList(override,'沿用通用模型',defaults[task.value] || '');
    }
    function renderOverrides() {
      const saved = actions.filter(item => defaults[item.id]);
      fill(task,actions.map(item => [item.id,item.title + (defaults[item.id] ? ' · 已指定' : '')]),
        task.value || saved[0]?.id || actions[0].id);
      showOverride();
      assigned.replaceChildren();
      for (const {id,title} of saved) {
        const label = catalog.find(item=>item.model === defaults[id])?.name || defaults[id];
        const edit = node('button',title + ' · ' + label,'tcp-button');
        edit.onclick = () => { task.value = id; task.onchange(); override.focus(); };
        assigned.append(edit);
      }
      assigned.hidden = !saved.length;
    }
    task.onchange = () => { feedback.textContent = ''; showOverride(); };
    override.onchange = async () => {
      const id = task.value, model = override.value;
      const title = actions.find(item=>item.id===id).title;
      feedback.textContent = '正在保存…';
      feedback.classList.remove('tcp-error');
      refresh.disabled = true;
      exceptions.inert = true;
      try {
        defaults = await setDefault(agent,id,model);
        if (signal.aborted) return;
        renderOverrides();
        feedback.textContent = '「' + title + '」' + (model ? '已指定模型。' : '已恢复通用模型。');
      } catch (error) {
        showOverride();
        feedback.classList.add('tcp-error');
        feedback.textContent = '未保存。' + error.message;
      } finally {
        refresh.disabled = exceptions.inert = false;
      }
    };

    async function load() {
      refresh.disabled = true;
      controls.inert = true;
      announce('正在读取 ' + name + ' 模型目录…');
      try {
        const response = await fetch('/api/' + agent + '/settings',{cache:'no-store',signal});
        if (!response.ok) throw new Error('暂时无法读取连接状态，请重试。');
        const settings = await response.json();
        if (!settings.enabled || !settings.registered || settings.changed_account) {
          controls.replaceChildren();
          return announce('请先连接并授权 ' + name + '，再选择模型。');
        }
        const models = embedded ? await readCatalog(agent,signal) : settings.handoff_models;
        if (signal.aborted) return;
        if (!models) {
          controls.replaceChildren();
          return announce('请检查 ' + name + ' 的登录和授权。',true);
        }
        catalog = models;
        defaults = settings.model_defaults || {};
        actions = workspaceActions(settings.shortcuts || []);
        announce(catalog.length ? '可用模型 ' + catalog.length + ' 个，选择后自动保存。' :
          '暂未读取到模型，可取消指定或刷新目录。');
        renderGeneral();
        renderOverrides();
        feedback.textContent = '';
        const heading=node('div','','tcp-copy');
        heading.append(node('strong','快捷操作专用模型'),node('small',embedded ?
          '优先使用指定模型及其默认思考强度。' :
          '优先使用指定模型。思考强度和上下文窗口在 WorkBuddy 中调整。'));
        const overrides=node('div','','tcp-section');
        overrides.append(heading,exceptions,feedback,assigned);
        controls.replaceChildren(general,overrides);
      } catch (error) {
        if (!signal.aborted) {
          controls.replaceChildren();
          announce('未能更新模型目录，已保留原设置。请检查连接后重试。',true);
        }
      } finally {
        refresh.disabled = controls.inert = false;
      }
    }
    refresh.onclick = load;
    window.addEventListener('storage', event => {
      if (general.isConnected && (embedded ? event.key === choiceKey(agent) :
        Object.keys(groups).some(key=>event.key===wbKey(key)))) renderGeneral();
    },{signal});
    changes?.addEventListener('message', ({data}) => {
      if (data.agent === agent && exceptions.isConnected) {
        defaults = data.defaults;
        renderOverrides();
      }
    },{signal});
    void load();
    return () => controller.abort();
  }
  window.StellaTaskModelSettings = {readCatalog,readChoice,choiceKey,wbKey,groups,strengths,setDefault,changes,mount};
})();
