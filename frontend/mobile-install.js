// A browser shortcut is separate from the phone's offline cache and desktop pairing.
(() => {
  'use strict';
  const root = document.documentElement;
  if (window !== window.top || location.pathname !== '/' ||
      !(root.dataset.phoneSync === 'lan' || root.classList.contains('stella-mobile'))) return;
  const display = matchMedia('(display-mode: standalone), (display-mode: fullscreen), (display-mode: minimal-ui)');
  if (navigator.standalone || display.matches || document.referrer.startsWith('android-app://')) return;

  const ua = navigator.userAgent;
  const apple = /iPhone|iPad|iPod/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  const embedded = /MicroMessenger|QQ\/|Weibo|; wv\)/i.test(ua);
  const iphone = root.dataset.phoneSync === 'lan' && /iPhone/.test(ua) && !embedded;
  async function prepareHome() {
    if (!iphone || document.hidden) return;
    const size = [window.screen.width, window.screen.height].sort((a, b) => a - b).join('x') + '@' + window.devicePixelRatio;
    try {
      await fetch('/phone-pair/home', {
        method:'POST', cache:'no-store', keepalive:true, headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action:'prepare', screen:size}), signal:AbortSignal.timeout(6000)
      });
    } catch { /* Retry on return to Safari or network recovery. */ }
  }
  if (iphone) {
    prepareHome();
    document.addEventListener('visibilitychange', prepareHome);
    window.addEventListener('online', prepareHome);
    window.addEventListener('pageshow', event => { if (event.persisted) prepareHome(); });
  }
  if (root.dataset.phoneSync === 'lan') {
    let approval, lastId, expiry;
    window.stellaHomeRequest = request => {
      if (!request) {
        if (approval?.dataset.done !== 'true' && !approval?.querySelector('button:disabled')) approval?.remove();
        return;
      }
      if (request.id === lastId || !/^\d{6}$/.test(request.code)) return;
      lastId = request.id;
      clearTimeout(expiry);
      approval?.remove();
      const card = approval = document.createElement('dialog');
      card.id = 'mi-approval';
      card.setAttribute('aria-labelledby', 'mi-question');
      card.innerHTML = `
        <h2 id="mi-question">允许主屏幕上的 Stella 连接？</h2>
        <p>只在你刚从这部手机的主屏幕发起连接、且两边数字完全一致时确认。确认后可访问案件等资料。</p>
        <strong></strong>
        <div><button type="button" autofocus>拒绝</button><button type="button">确认连接</button></div>`;
      card.querySelector('strong').textContent = request.code;
      const [deny, approve] = card.querySelectorAll('button');
      const respond = async action => {
        approve.disabled = deny.disabled = true;
        try {
          const response = await fetch('/phone-pair/home', {
            method:'POST', cache:'no-store', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({action, id:request.id}), signal:AbortSignal.timeout(6000)
          });
          if (!response.ok) throw new Error();
          if (action === 'deny') return card.remove();
          card.dataset.done = 'true';
          card.querySelector('h2').textContent = '已确认连接';
          card.querySelector('p').textContent = '切回主屏幕上的 Stella 即可继续。';
          card.querySelector('strong').remove();
          deny.remove();
          approve.disabled = false;
          approve.textContent = '完成';
          approve.onclick = () => card.remove();
        } catch {
          card.querySelector('p').textContent = '未能确认，请返回主屏幕重新发起。';
          approve.remove();
          deny.disabled = false;
          deny.textContent = '关闭';
          deny.onclick = () => card.remove();
        }
      };
      deny.onclick = () => respond('deny');
      approve.onclick = () => respond('approve');
      card.oncancel = event => { event.preventDefault(); if (!deny.disabled && deny.isConnected) deny.click(); else card.remove(); };
      document.body.append(card);
      card.showModal();
      expiry = setTimeout(() => card.remove(), 120000);
    };
  }
  const key = 'stella.home-screen.dismissed.v1';
  const icon = document.querySelector('link[rel="apple-touch-icon"]')?.href || '/apple-touch-icon.png';
  const share = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15V3m-4 4 4-4 4 4M7 10H4v11h16V10h-3"/></svg>';
  const add = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="M7 12h10m-5-5v10"/></svg>';
  const more = '<svg viewBox="0 0 24 24" aria-hidden="true"><path stroke-width="3.4" d="M12 5v.1m0 6.9v.1m0 6.9v.1"/></svg>';
  const settings = document.createElement('button');
  settings.type = 'button';
  settings.id = 'mobile-install-settings';
  settings.className = 'settings-manual-shortcut';
  settings.innerHTML = add + '添加到主屏幕';
  document.querySelector('#settings-modal-overlay .settings-quick-actions')?.append(settings);
  const banner = document.createElement('aside');
  banner.id = 'mobile-install-banner';
  banner.setAttribute('aria-label', '添加到主屏幕');
  banner.innerHTML = `
    <button type="button" class="mi-action">
      <img width="44" height="44" alt="">
      <span><strong>把 Stella 添加到主屏幕</strong><small>下次轻点图标就能打开</small></span>
      <b>步骤</b>
    </button>
    <button type="button" class="mi-close" aria-label="关闭添加提示"><i class="apex-close-icon" aria-hidden="true"></i></button>`;
  let promptEvent, sheet, dismissed, installing = false;
  const canInstall = window.isSecureContext && typeof navigator.install === 'function';
  const installLabel = banner.querySelector('b');
  installLabel.textContent = canInstall ? '安装' : '步骤';
  try { dismissed = localStorage.getItem(key) === '1'; } catch { /* The current page still works. */ }
  if (!dismissed) {
    banner.querySelector('img').src = icon;
    document.querySelector('#tab-page-main > .topbar')?.after(banner);
  }
  function dismiss() {
    banner.remove();
    try { localStorage.setItem(key, '1'); } catch { /* Storage may be disabled. */ }
  }
  function installed() {
    promptEvent = null;
    sheet?.close();
    settings.remove();
    dismiss();
  }
  function showSteps() {
    if (!sheet) {
      const steps = apple ? [
        `点 Safari 地址栏旁的共享（分享）按钮。找不到时，先点页面菜单。<div class="mi-example">共享${share}</div>`,
        `向下滑动，点这一项。没有时，到底部「编辑操作」中添加。<div class="mi-example">添加到主屏幕${add}</div>`,
        '打开「作为网页 App 打开」，点右上角的「添加」。<div class="mi-example">Stella<span>添加</span></div>'
      ] : [
        `轻点浏览器右上角的${more}<strong>更多</strong>。`,
        '选择<strong>添加到主屏幕</strong>或<strong>安装应用</strong>。部分版本显示「安装并创建快捷方式」。',
        '按提示点<strong>安装</strong>、<strong>添加</strong>或<strong>创建快捷方式</strong>。'
      ];
      sheet = document.createElement('dialog');
      sheet.id = 'mobile-install-sheet';
      sheet.setAttribute('aria-labelledby', 'mi-title');
      sheet.innerHTML = `
        <div class="mi-heading"><img width="48" height="48" alt="">
          <div><h2 id="mi-title" tabindex="-1" autofocus>把 Stella 添加到主屏幕</h2><p>${apple ? '请在 Safari 菜单中找到图示选项' : '下次轻点图标就能打开'}</p></div>
        </div>
        ${embedded ? '<p>请先用手机相机重新扫描电脑上的新二维码，在' + (apple ? ' Safari ' : '系统浏览器') + '中确认连接。</p>' : ''}
        <ol>${steps.map(step => '<li>' + step + '</li>').join('')}</ol>
        ${iphone ? '<p>点开主屏幕上的 Stella 即可自动连接。请使用可信网络，同一部手机的浏览器和图标共用授权。</p>' : '<p>添加后，请在电脑在线时轻点图标，等同步完成。</p>'}
        <button type="button">知道了</button>`;
      sheet.querySelector('img').src = icon;
      sheet.querySelector('button').onclick = () => sheet.close();
      sheet.addEventListener('click', event => {
        if (event.target === sheet && event.clientY < sheet.getBoundingClientRect().top) sheet.close();
      });
      sheet.addEventListener('keydown', event => event.stopPropagation());
      sheet.addEventListener('close', dismiss);
      document.body.append(sheet);
    }
    sheet.showModal();
  }
  async function requestInstall() {
    if (installing) return;
    prepareHome();
    if (!canInstall && !promptEvent) return showSteps();
    installing = true;
    const invitation = promptEvent;
    promptEvent = null;
    try {
      if (canInstall) {
        await navigator.install();
        installed();
        return;
      }
      installLabel.textContent = '步骤';
      await invitation.prompt();
      const choice = await invitation.userChoice;
      if (choice.outcome === 'accepted') dismiss();
    } catch (error) {
      if (settings.isConnected && error.name !== 'AbortError') showSteps();
    } finally { installing = false; }
  }
  settings.onclick = requestInstall;
  banner.querySelector('.mi-action').onclick = requestInstall;
  banner.querySelector('.mi-close').onclick = dismiss;
  window.addEventListener('beforeinstallprompt', event => {
    if (!settings.isConnected || typeof event.prompt !== 'function') return;
    event.preventDefault();
    promptEvent = event;
    installLabel.textContent = '安装';
  });
  window.addEventListener('appinstalled', installed, {once: true});
  display.addEventListener('change', () => { if (display.matches) installed(); });
})();
