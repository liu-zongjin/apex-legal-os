// Stella owns the connection and local history. Never put credentials in client preferences.
(() => {
  const wb = window.StellaWorkBuddy;
  if (!wb) return;
  const get = id => document.getElementById('harness-' + id);
  const cx = id => document.getElementById('cx-' + id);
  const active = () => document.body.dataset.agent === 'harness';
  const methods = {stella:'Stella 的 DeepSeek 密钥', key:'专用 API Key', account:'DeepSeek 账号'};
  let config = {}, selected, ui, watch, generation = 0;
  const authLabel = () => methods[config.auth_mode] || '未选择认证方式';
  const readOnly = () => active() && !(config.enabled && (config.registered ?? true) && !config.changed_account);
  const hostTab = window.frameElement?.closest('.tab-page');
  const post = (route, data = {}) => ui.request('POST','/api/harness/' + route,data);
  const settings = () => ui.request('GET','/api/harness/settings');

  function configure(agent, data) {
    ++generation;
    clearTimeout(watch);
    get('key').value = '';
    get('remove').hidden = true;
    get('setup').hidden = agent !== 'harness';
    config = agent === 'harness' ? data : {};
    selected = config.auth_mode || 'stella';
    if (!config.enabled) resetGoal();
  }
  function choose(method) {
    selected = method;
    const locked = !!config.enabled;
    const editing = method === 'key' && !locked;
    const account = method === 'account' && !locked;
    const applied = selected === config.auth_mode;
    for (const button of get('methods').children) {
      button.setAttribute('aria-pressed',String(button.dataset.auth === method));
      button.hidden = locked && button.dataset.auth !== method;
    }
    get('key').value = '';
    get('key-editor').hidden = !editing;
    get('clear').hidden = !config.has_key;
    get('save').textContent = config.has_key ? '替换并使用' : '保存并使用';
    get('login').hidden = !account || (applied && config.signed_in);
    get('logout').hidden = !account || !applied || !config.signed_in;
    get('apply').hidden = locked || applied || account || (editing ? !config.has_key : !config.stella_available);
    get('apply').textContent = editing ? '使用已保存密钥' : '复用 Stella 的官方密钥';
    const tips = {
      stella: config.stella_available ? '仅复用 Stella 中的 DeepSeek 官方 API Key，按官方 API 用量计费。' :
        '请先在 Stella 的 AI 设置中配置 DeepSeek 官方 API Key。中转服务和第三方兼容接口不可用。',
      key: (config.has_key ? '已保存专用密钥。' : '') + '仅供此连接使用，按 DeepSeek 官方 API 用量计费。不会修改 Stella 的其他模型配置。',
      account: '通过官方页面登录，权益和用量以 DeepSeek 账号为准。完成登录后请回来检查连接。'
    };
    get('method-note').textContent = tips[method] + (locked ? '更换认证方式前请先撤销授权。' : '');
    cx('access').hidden = !applied || !config.installed || !config.signed_in || !!config.changed_account;
    cx('check').hidden = !config.installed || !applied;
    cx('auth').hidden = true;
  }

  function displayProgress(data) {
    const value = Math.max(0, Math.min(100, Number(data.install_progress ?? data.progress) || 0));
    get('progress').value = value;
    get('stage').textContent = (data.install_message || data.stage || '正在准备组件') + ' · ' + value + '%';
    get('install').hidden = get('uninstall').hidden = true;
    get('installing').hidden = false;
  }
  // Only poll during an installation and while its page is visible. Ignore stale replies.
  function monitor(startedHere) {
    clearTimeout(watch);
    const id = generation;
    watch = setTimeout(async () => {
      if (id !== generation || !active()) return;
      if (!document.hidden && !get('setup').closest('section').hidden && (!hostTab || hostTab.classList.contains('active'))) {
        try {
          const data = await settings();
          if (id !== generation) return;
          if (data.installing) displayProgress(data);
          else if (!startedHere) return ui.apply(data);
        } catch { /* The install request will surface failures. */ }
      }
      if (id === generation) monitor(startedHere);
    },1000);
  }
  function connection(data, ready) {
    const installed = !!data.installed;
    const damaged = data.managed && !installed;
    const present = installed || damaged;
    const size = present ? data.install_bytes : data.download_bytes;
    const label = size ? (present ? '占用 ' : '预计下载 ') + (size/1048576).toFixed(1) + ' MiB' : '';
    get('size').textContent = [installed ? '已安装' : '',data.version,label].filter(Boolean).join(' · ');
    get('install').textContent = '启用 DeepSeek Harness';
    get('install').hidden = present || data.supported === false;
    get('uninstall').hidden = !present;
    get('installing').hidden = true;
    get('credentials').hidden = !installed;
    get('history').hidden = ready || !data.history_available;
    cx('status').textContent = damaged ? '组件版本过旧或文件缺失，请先卸载组件，再重新启用。' :
      data.changed_account ? '账号已变更。请撤销原授权，再重新连接。' :
      data.supported === false ? data.install_message || '本机暂不支持此组件。' :
      !installed ? '首次启用需要下载并校验组件。卸载后本机历史仍保留。' :
      (ready ? '本机已授权' : data.signed_in ? '已就绪，请选择资料权限' : '请选择认证方式') + ' · ' + authLabel();
    cx('check').className = 'btn-secondary';
    if (!ready) cx('access').className = 'btn-primary';
    choose(selected);
    if (data.installing) { displayProgress(data); monitor(false); }
  }
  function setup(actions) {
    ui = actions;
    const change = (route,data,notice) => ui.run('正在更新 DeepSeek Harness…',async () => {
      const result = await post(route,data);
      ui.apply(result);
      if (route === 'uninstall') ui.updated();
      ui.message.textContent = notice;
    });
    get('history').onclick = () => ui.showPage(ui.activity);
    get('install').onclick = () => ui.run('', async () => {
      displayProgress({});
      monitor(true);
      try {
        const data = await post('install',{authorize_connection:true});
        ui.apply(data);
        ui.message.textContent = data.installed ? '组件已就绪，请核对认证方式并选择资料权限。' : '安装已取消。';
      } catch(error) {
        ++generation;
        clearTimeout(watch);
        const state = await settings().catch(()=>config);
        ui.apply(state);
        if (!state.installed) get('install').textContent = '重试安装 DeepSeek Harness';
        throw error;
      }
    });
    get('cancel').onclick = async () => {
      const id = generation;
      get('cancel').disabled = true;
      try {
        await post('install-cancel');
        if (id === generation) get('stage').textContent = '正在取消安装…';
      } catch(error) {
        if (id === generation) ui.message.textContent = error.message;
      } finally { get('cancel').disabled = false; }
    };
    get('uninstall').onclick = () => { get('remove').hidden = false; get('keep').focus(); };
    get('keep').onclick = () => { get('remove').hidden = true; get('uninstall').focus(); };
    get('confirm').onclick = () => change('uninstall',{confirm:true},'已卸载组件。本机历史和成果已保留。');
    for (const button of get('methods').children) {
      button.onclick = () => { if (!config.enabled && button.dataset.auth !== selected) choose(button.dataset.auth); };
    }
    get('apply').onclick = () => change('auth',{auth_mode:selected},'已选择认证方式，请检查连接。');
    get('save').onclick = () => {
      const key = get('key').value.trim();
      if (!key) return get('key').focus();
      get('key').value = '';
      change('auth',{auth_mode:'key',api_key:key},'已保存专用密钥，请检查连接。');
    };
    get('clear').onclick = () => change('auth',{auth_mode:'key',api_key:''},'已清除专用密钥。');
    get('logout').onclick = () => change('logout',{},'已退出 DeepSeek 账号。');
    get('login').onclick = () => ui.run('正在准备 DeepSeek 登录…',async () => {
      if (config.auth_mode !== 'account') {
        ui.apply(await post('auth',{auth_mode:'account'}));
        if (config.signed_in) {
          ui.message.textContent = '已选择本机登录的 DeepSeek 账号，请检查连接。';
          return;
        }
      }
      const data = await post('login');
      const url = new URL(data.url);
      if (url.origin !== 'https://platform.deepseek.com' || url.pathname !== '/dsh/authorize' ||
          url.username || url.password) throw new Error('未收到 DeepSeek 官方登录地址，请重试。');
      const link = cx('auth');
      link.href = url.href;
      link.hidden = false;
      link.textContent = '未自动打开？继续登录 DeepSeek ↗';
      link.click();
      ui.message.textContent = '登录完成后，请回到这里检查连接。';
    });
  }

  // Only inspect the current instruction, task type, counts and file names.
  // A manual choice (including dismiss) stays put until dispatch or an agent change.
  let limit = 6, continuous = false, manual = false, reason = '';
  function resetGoal() {
    limit = 6; continuous = manual = false; reason = '';
    drawGoal();
  }
  function drawGoal() {
    const toggle = get('toggle');
    toggle.setAttribute('aria-pressed', String(continuous));
    toggle.textContent = continuous ? '连续执行 · 已开启' : '连续执行';
    get('limit').hidden = !continuous;
    get('rounds').textContent = String(limit);
    get('less').disabled = limit <= 2;
    get('more').disabled = limit >= 30;
    get('reason').textContent = continuous ? '轮次上限不代表费用上限。可暂停或停止。' : manual ? '' : reason;
    get('dismiss').hidden = manual || !reason;
  }
  function suggest(show,text,count,kind,names) {
    get('goal').hidden = !show;
    if (!show || manual) return;
    const lookup = /文件名|文件名称|仅列出|只列出|无需核对|不[要必]修改/.test(text);
    const check = /逐[条项笔份]|比对|核[对算]|复核|交叉验证|查漏|一致性|对账/.test(text);
    const revise = /修[订改]|改写|起草|重写|补齐|更新|生成|校正/.test(text);
    const drafting = kind === 'pleadings';
    const documents = /合同|凭证|流水|证据|发票|诉状|答辩状|裁决书/.test(names);
    reason = lookup ? '' : check && revise && count > 1 ? '涉及多份材料交叉核对和修改，建议连续执行。' :
      check && (revise || count >= 3 || (documents && count > 1)) ? '需要逐项核对或修订，建议连续执行。' :
      drafting && count >= 2 ? '需综合多份材料起草并复核文书，建议连续执行。' :
      /先.{1,120}再.{1,120}(最后|然后|复核)/.test(text) ? '任务包含多个连续步骤，建议连续执行。' : '';
    drawGoal();
  }
  get('toggle').onclick = () => { manual = true; continuous = !continuous; drawGoal(); };
  get('dismiss').onclick = () => { manual = true; drawGoal(); };
  get('less').onclick = () => { limit = Math.max(2,limit-1); drawGoal(); };
  get('more').onclick = () => { limit = Math.min(30,limit+1); drawGoal(); };
  wb.harness = {setup,configure,connection,authLabel,readOnly,resetGoal,suggest,rounds:()=>continuous ? limit : 0};
})();
