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
  const durations = get('duration').querySelectorAll('button');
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
    get('count').textContent = items.length;
    get('revoke-note').textContent = items.length
      ? '同一手机的不同地址或独立浏览器可能分别授权。解除授权后，该入口下次连接会移除案件缓存，保留未发送的内容。'
      : '暂无已绑定设备。用手机扫码确认后，设备会显示在这里。';
    // Keep the focused button stable while the phone is in use.
    const existing = new Map([...devices.children].map(row => [row.dataset.id, row]));
    for (const item of items) {
      let row = existing.get(item.id);
      if (!row) {
        row = document.createElement('div');
        row.className = 'phone-sync-row';
        row.dataset.id = item.id;
        row.innerHTML = `<div class="phone-sync-device-icon" aria-hidden="true">
          <svg class="phone-sync-icon" viewBox="0 0 24 24"><rect x="5.5" y="2" width="13" height="20" rx="3"/><path d="M10 5h4m-3 14h2"/></svg>
        </div>
          <div class="phone-sync-device"><strong dir="auto"></strong><span></span><span class="phone-sync-host"></span></div>
        <div class="phone-sync-recent">最近使用<time></time></div>`;
        const revoke = button('解除授权', () => request('revoke', {id: item.id}));
        revoke.classList.add('phone-sync-danger');
        const info = row.querySelector('.phone-sync-device');
        info.id = 'phone-sync-device-' + item.id;
        revoke.setAttribute('aria-describedby', info.id);
        row.append(revoke);
        devices.append(row);
      }
      const created = new Date((item.bound_at || item.created_at) * 1000).toLocaleString('zh-CN');
      const used = item.last_seen ? new Date(item.last_seen * 1000).toLocaleString('zh-CN') : '尚未使用';
      row.querySelector('strong').textContent = item.name;
      row.querySelector('span').textContent = '绑定于 ' + created + (item.expires_at
        ? ' · ' + new Date(item.expires_at * 1000).toLocaleDateString('zh-CN') + ' 到期' : '');
      const host = row.querySelector('.phone-sync-host');
      host.hidden = !item.host;
      host.textContent = item.host ? (item.host.endsWith('.local') ? '名称入口 · ' : '临时 IP · ') + item.host : '';
      host.style.overflowWrap = 'anywhere';
      row.querySelector('time').textContent = used;
      existing.delete(item.id);
    }
    for (const row of existing.values()) row.remove();
  }

  function showPairing(pairing, now) {
    get('pair').hidden = get('instructions').hidden = !pairing;
    get('visual').hidden = get('note').hidden = !!pairing;
    action('pair').querySelector('span').textContent = pairing ? '刷新二维码' : '扫码连接手机';
    if (!pairing) return qr.removeAttribute('src');
    if (qr.getAttribute('src') !== pairing.qr) qr.src = pairing.qr;
    get('countdown').textContent = Math.ceil(pairing.expires_at - now) + ' 秒后失效';
  }

  function render(next) {
    const {enabled, ip, url, fingerprint, devices: items, addresses} = next;
    const running = next.running && addresses.includes(ip);
    const noNetwork = !addresses.length;
    const now = Date.now() / 1000;
    const pairing = running && next.pairing?.expires_at > now ? next.pairing : null;
    section.dataset.state = running ? 'running' : enabled ? 'waiting' : 'off';
    toggle.setAttribute('aria-checked', String(enabled));
    toggle.disabled = !enabled && noNetwork;
    for (const option of durations) {
      option.disabled = false;
      option.setAttribute('aria-pressed', String(Number(option.dataset.days) === (next.grant_days ?? 0)));
    }
    const title = running ? '手机同步已开启' : !enabled ? '开启手机同步'
      : noNetwork ? '等待网络连接' : '正在重新连接';
    if (heading.textContent !== title) heading.textContent = title;
    get('note').textContent = noNetwork
      ? enabled ? '网络恢复后会自动重连，无需重新授权。' : '请先接入局域网或连接手机热点。'
      : enabled && next.hostname ? '换网后请打开 ' + next.hostname + ' 的主屏幕图标。已绑定的浏览器无需重复扫码。'
      : enabled ? '请保持电脑唤醒并运行 Stella。关闭同步会保留手机授权。'
        : '授权后，手机可查看和编辑案件、待办和知识笔记。';
    get('error').textContent = actionError || next.error || '';
    action('status').hidden = !noNetwork && !actionError && !next.error;
    showPairing(pairing, now);
    get('connection').hidden = get('cert').hidden = !running;
    if (get('url').textContent !== url) get('url').textContent = url;
    const named = running && next.hostname && new URL(url).hostname === next.hostname;
    get('fallback').hidden = !named;
    if (pairing) {
      get('instructions').querySelector('p').textContent = (named ? '电脑名称入口，换网后可沿用。' : '临时 IP 入口，换网后可能失效。') +
        '扫码后点「确认连接」，请勿分享二维码。';
    }
    if (pairing && next.hostname && !named) {
      action('pair').querySelector('span').textContent = '改用电脑名称扫码';
    }
    get('address-note').textContent = named ? '换网后可沿用此地址。' : '电脑 IP 地址变化后，备用入口可能需要重新扫码。';
    // Wrap at eight-byte boundaries without modifying the fingerprint or interrupting selection.
    const cert = get('fingerprint');
    if (cert.textContent !== fingerprint) {
      cert.replaceChildren(...(fingerprint.match(/.{1,24}/g) || []).map(text => {
        const span = document.createElement('span');
        span.textContent = text;
        return span;
      }));
    }
    updateDevices(items, enabled);
    get('networks').hidden = !enabled || addresses.length < 2;
    if (state?.url !== url || running !== state?.running || addresses.join() !== state?.addresses.join()) {
      get('ips').replaceChildren(...addresses.map(address => {
        const node = button(address, () => request('pair', {ip: address, use_ip: true}));
        node.disabled = running && address === new URL(url).hostname;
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
      showPairing(null);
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
  for (const option of durations) option.onclick = () => {
    const days = Number(option.dataset.days);
    if (days !== (state?.grant_days ?? 0)) request('duration', {days});
  };
  action('status').onclick = () => { actionError = ''; request('status'); };
  action('ip-pair').onclick = () => request('pair', {ip: state.addresses[0], use_ip: true});
  action('pair').onclick = () => request('pair');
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
    for (const option of durations) option.disabled = true;
    heading.textContent = '正在检查连接…';
    delete section.dataset.state;
    showPairing(null);
    get('connection').hidden = get('cert').hidden = get('authorized').hidden = true;
    action('status').hidden = get('networks').hidden = get('fallback').hidden = true;
    get('error').textContent = '';
    devices.replaceChildren();
  }
  const observer = new MutationObserver(syncVisibility);
  for (const el of [overlay, section, body]) observer.observe(el, {attributes: true, attributeFilter: ['class']});
  document.addEventListener('visibilitychange', syncVisibility);
  syncVisibility();
})();
