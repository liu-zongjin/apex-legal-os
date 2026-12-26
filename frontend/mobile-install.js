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
      <b>查看</b>
    </button>
    <button type="button" class="mi-close" aria-label="关闭添加提示"><i class="apex-close-icon" aria-hidden="true"></i></button>`;
  let promptEvent, sheet, dismissed;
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
        `轻点${share}<strong>分享</strong>。若找不到，先打开浏览器的页面菜单。`,
        `选择${add}<strong>添加到主屏幕</strong>。`,
        '如有「作为网页 App 打开」，请开启它，再点<strong>添加</strong>。'
      ] : [
        `轻点浏览器右上角的${more}<strong>更多</strong>。`,
        '选择<strong>添加到主屏幕</strong>或<strong>安装应用</strong>。部分版本显示「安装并创建快捷方式」。',
        '按提示点<strong>安装</strong>、<strong>添加</strong>或<strong>创建快捷方式</strong>。'
      ];
      sheet = document.createElement('dialog');
      sheet.id = 'mobile-install-sheet';
      sheet.setAttribute('aria-labelledby', 'mi-title');
      sheet.innerHTML = `
        <div class="mi-heading"><img width="56" height="56" alt="">
          <div><h2 id="mi-title" tabindex="-1" autofocus>把 Stella 添加到主屏幕</h2><p>下次轻点图标就能打开</p></div>
        </div>
        ${embedded ? '<p>请先用手机相机重新扫描电脑上的新二维码，在' + (apple ? ' Safari ' : '系统浏览器') + '中确认连接。</p>' : ''}
        <ol>${steps.map(step => '<li>' + step + '</li>').join('')}</ol>
        <p>添加后，请在电脑在线时轻点图标，等同步完成。</p>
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
    if (!promptEvent) return showSteps();
    const invitation = promptEvent;
    promptEvent = null;
    banner.querySelector('b').textContent = '查看';
    try {
      await invitation.prompt();
      const choice = await invitation.userChoice;
      if (choice.outcome === 'accepted') dismiss();
    } catch {
      if (settings.isConnected) showSteps();
    }
  }
  settings.onclick = requestInstall;
  banner.querySelector('.mi-action').onclick = requestInstall;
  banner.querySelector('.mi-close').onclick = dismiss;
  window.addEventListener('beforeinstallprompt', event => {
    if (!settings.isConnected || typeof event.prompt !== 'function') return;
    event.preventDefault();
    promptEvent = event;
    banner.querySelector('b').textContent = '安装';
  });
  window.addEventListener('appinstalled', installed, {once: true});
  display.addEventListener('change', () => { if (display.matches) installed(); });
})();
