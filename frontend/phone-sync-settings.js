// Register the local panel before settings-accordion collects its sections.
(() => {
  'use strict';
  if (window.top !== window || !['127.0.0.1', 'localhost'].includes(location.hostname)) return;
  const overlay = document.getElementById('settings-modal-overlay');
  const nav = overlay?.querySelector('#phone-sync-navigation');
  const panel = overlay?.querySelector('#phone-sync-panel');
  if (!nav || !panel) return;
  nav.replaceWith(nav.content);
  panel.replaceWith(panel.content);
  const section = overlay.querySelector('#settings-section-phone-sync');
  const get = name => section.querySelector('#phone-sync-' + name);
  const action = name => section.querySelector('[data-action="' + name + '"]');
  const toggle = get('switch');
  const heading = get('state');
  const qr = get('image');
  const devices = get('list');
  let active = false, saving = false, state = null, timer, controller;
  let actionError = '';

  function button(label, run) {
    const node = document.createElement('button');
    node.type = 'button';
    node.className = 'btn-secondary';
    node.textContent = label;
    node.addEventListener('click', run);
    return node;
  }

  function updateDevices(items, enabled) {
    get('authorized').hidden = !enabled && !items.length;
    get('revoke-note').textContent = items.length
      ? '解除后立即停止同步。离线手机下次连接时移除案件缓存，未发送的内容保留在手机上。'
      : '暂无已绑定设备';
    // Keep the focused button stable while the phone is in use.
    const existing = new Map([...devices.children].map(row => [row.dataset.id, row]));
    for (const item of items) {
      let row = existing.get(item.id);
      if (!row) {
        row = document.createElement('div');
        row.className = 'phone-sync-row';
        row.dataset.id = item.id;
        row.innerHTML = '<div class="phone-sync-info"><strong dir="auto"></strong><span></span><span></span></div>';
        const revoke = button('解除授权', () => request('revoke', {id: item.id}));
        revoke.classList.add('phone-sync-danger');
        row.firstElementChild.id = 'phone-sync-device-' + item.id;
        revoke.setAttribute('aria-describedby', row.firstElementChild.id);
        row.append(revoke);
        devices.append(row);
      }
      const created = new Date(item.created_at * 1000).toLocaleString('zh-CN');
      const used = item.last_seen ? new Date(item.last_seen * 1000).toLocaleString('zh-CN') : '尚未使用';
      row.querySelector('strong').textContent = item.name;
      const [createdLine, usedLine] = row.querySelectorAll('span');
      createdLine.textContent = '绑定时间 ' + created;
      usedLine.textContent = '最近使用 ' + used;
      existing.delete(item.id);
    }
    for (const row of existing.values()) row.remove();
  }

  function render(next) {
    const {enabled, ip, url, fingerprint, devices: items, addresses} = next;
    const running = next.running && addresses.includes(ip);
    const noNetwork = !addresses.length;
    const now = Date.now() / 1000;
    const pairing = running && next.pairing?.expires_at > now ? next.pairing : null;
    toggle.setAttribute('aria-checked', String(enabled));
    toggle.disabled = !enabled && noNetwork;
    const title = running ? '手机同步已开启' : enabled ? '手机连接已中断' : '开启手机同步';
    if (heading.textContent !== title) heading.textContent = title;
    get('note').textContent = noNetwork ? '未找到可用的局域网。请接入 Wi-Fi 或个人热点，再重新检查。'
      : enabled ? '请保持电脑唤醒并运行 Stella。关闭同步会断开连接，保留已绑定设备。'
        : '仅在可信网络开启。绑定后，手机可查看和编辑案件、待办和知识笔记。';
    get('error').textContent = actionError || next.error || '';
    action('status').hidden = !noNetwork && !actionError && !next.error;
    action('resume').hidden = !enabled || running || noNetwork || (addresses.length > 1 && !addresses.includes(ip));
    if (enabled && !running && !noNetwork) get('help').open = true;
    get('pair').hidden = !pairing;
    if (!pairing) qr.removeAttribute('src');
    else {
      if (qr.getAttribute('src') !== pairing.qr) qr.src = pairing.qr;
      get('countdown').textContent = Math.ceil(pairing.expires_at - now) + ' 秒后失效';
    }
    get('connection').hidden = !running;
    get('url').textContent = url;
    get('fingerprint').textContent = fingerprint.replace(/^((?:[a-f0-9]{2}:){16})/i, '$1\n');
    action('pair').textContent = pairing ? '刷新二维码' : items.length ? '添加设备' : '重新生成二维码';
    updateDevices(items, enabled);
    get('networks').hidden = !enabled || addresses.length < 2;
    if (state?.ip !== ip || running !== state?.running || addresses.join() !== state?.addresses.join()) {
      get('ips').replaceChildren(...addresses.map(address => {
        const node = button(address, () => request('pair', {ip: address}));
        node.disabled = running && ip === address;
        return node;
      }));
    }
    state = next;
  }

  async function request(command, data = {}) {
    if (!active || saving) return;
    clearTimeout(timer);
    controller?.abort();
    const current = controller = new AbortController();
    const write = command !== 'status';
    saving = write;
    if (write) section.setAttribute('aria-busy', 'true');
    const timeout = setTimeout(() => current.abort(), 15000);
    try {
      const response = await fetch('/api/phone-sync/' + command, {
        method: write ? 'POST' : 'GET', credentials: 'same-origin', cache: 'no-store',
        headers: {'X-Stella-Desktop': '1', ...(write && {'Content-Type': 'application/json'})},
        signal: current.signal, body: write ? JSON.stringify(data) : undefined
      });
      const payload = await response.json();
      const enabledHere = command === 'enable' || command === 'pair';
      if (response.ok && enabledHere) window.dispatchEvent(new Event('stella:phone-sync-enabled'));
      if (controller !== current || !active) return;
      if (!response.ok) throw new Error(payload.detail || '无法完成操作，请重新检查。');
      if (write) actionError = '';
      render(payload);
      if (enabledHere) body.scrollTo({top: 0, behavior: 'instant'});
    } catch (error) {
      if (controller !== current || !active) return;
      get('pair').hidden = true;
      qr.removeAttribute('src');
      get('error').textContent = current.signal.aborted ? '连接超时，请重新检查。' : error.message;
      if (write) actionError = get('error').textContent;
      action('status').hidden = false;
      if (!state) heading.textContent = '暂时无法检查连接';
    } finally {
      clearTimeout(timeout);
      if (controller === current) {
        controller = null;
        saving = false;
        section.removeAttribute('aria-busy');
        if (active) timer = setTimeout(() => request('status'), state?.pairing ? 1000 : 8000);
      }
    }
  }

  toggle.onclick = () => request(state?.enabled ? 'disable' : 'enable');
  action('status').onclick = () => { actionError = ''; request('status'); };
  action('pair').onclick = action('resume').onclick = () => {
    request('pair', {ip: state.addresses.includes(state.ip) ? state.ip : state.addresses[0]});
  };
  const body = overlay.querySelector('.settings-modal-body');
  function syncVisibility() {
    const visible = !document.hidden && overlay.classList.contains('open') && !body.classList.contains('is-searching')
      && section.classList.contains('active');
    if (visible === active) return;
    active = visible;
    if (visible) return request('status');
    clearTimeout(timer);
    // Stop polling immediately. Let an explicit user action finish and wake
    // desktop change notifications even if the panel has just closed.
    if (!saving) {
      controller?.abort();
      controller = null;
    }
    state = null;
    actionError = '';
    toggle.disabled = true;
    heading.textContent = '正在检查连接…';
    get('pair').hidden = get('connection').hidden = get('authorized').hidden = true;
    action('resume').hidden = action('status').hidden = get('networks').hidden = true;
    get('error').textContent = '';
    devices.replaceChildren();
    qr.removeAttribute('src');
  }
  const observer = new MutationObserver(syncVisibility);
  for (const el of [overlay, section, body]) observer.observe(el, {attributes: true, attributeFilter: ['class']});
  document.addEventListener('visibilitychange', syncVisibility);
  syncVisibility();
})();
