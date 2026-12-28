// A read-only viewer shared by mail, court delivery cards and local storage.
(function () {
  'use strict';

  let closeActive = null;

  function open({ url, name, trigger, download, reveal, size }) {
    closeActive?.();
    const mask = document.createElement('div');
    mask.className = 'apex-preview-mask';
    mask.innerHTML = `
      <section class="apex-preview" role="dialog" aria-modal="true" aria-labelledby="apex-preview-title">
        <div class="apex-preview-head">
          <strong id="apex-preview-title"></strong>
          <button type="button" data-download>
            <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 2v10m-4-4 4 4 4-4M3 12v3a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-3"/></svg>
            下载原件
          </button>
          <button type="button" data-close aria-label="关闭预览" title="关闭预览 (Esc)"><i class="apex-close-icon" aria-hidden="true"></i></button>
        </div>
        <div class="apex-preview-stage" tabindex="0" aria-label="预览内容">
          <div class="apex-preview-status" role="status"></div>
          <div class="apex-preview-content"></div>
        </div>
        <div class="apex-preview-tools" hidden>
          <div data-pages hidden>
            <button type="button" data-prev aria-label="上一页" title="上一页 (←)">‹</button>
            <input data-page inputmode="numeric" aria-label="当前页" autocomplete="off">
            <span data-count></span>
            <button type="button" data-next aria-label="下一页" title="下一页 (→)">›</button>
          </div>
          <span data-text hidden>文字预览 · 排版和图片请查看原件</span>
          <div data-zoom hidden>
            <button type="button" data-minus aria-label="缩小">−</button>
            <button type="button" data-scale title="恢复默认大小"></button>
            <button type="button" data-plus aria-label="放大">+</button>
            <button type="button" data-fit></button>
          </div>
        </div>
      </section>`;
    const find = selector => mask.querySelector(selector);
    const title = find('strong'), stage = find('.apex-preview-stage'), content = find('.apex-preview-content');
    const status = find('[role=status]'), tools = find('.apex-preview-tools');
    const pageField = find('[data-page]'), closeButton = find('[data-close]');
    title.textContent = title.title = name;
    let current = 1, total = 1, token = '', zoom = 100, fit = false;
    let request, objectUrl = '';
    const previousOverflow = document.body.style.overflow;
    const background = [...document.body.children].filter(el => !el.inert && !el.matches('script,style,link'));
    document.body.append(mask);
    document.body.style.overflow = 'hidden';
    background.forEach(el => { el.inert = true; });
    closeButton.focus({ preventScroll: true });

    function clearContent() {
      content.replaceChildren();
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      objectUrl = '';
    }
    function close() {
      request?.abort();
      clearContent();
      mask.remove();
      document.body.style.overflow = previousOverflow;
      background.forEach(el => { el.inert = false; });
      window.removeEventListener('keydown', keydown, true);
      window.removeEventListener('pagehide', close);
      closeActive = null;
      if (trigger.isConnected) trigger.focus({ preventScroll: true });
    }
    function resize(value) {
      zoom = Math.max(10, Math.min(300, value));
      content.classList.toggle('is-fit', fit);
      content.style.setProperty('--preview-width', zoom + '%');
      find('[data-minus]').disabled = zoom === 10;
      find('[data-plus]').disabled = zoom === 300;
      find('[data-scale]').textContent = fit ? '整页' : zoom + '%';
      find('[data-fit]').textContent = fit ? '适宽' : '整页';
    }
    function changeZoom(delta) {
      // Zoom from the displayed page size, including after a window resize.
      const image = content.firstElementChild;
      if (!image) return;
      const visible = fit ? Math.round(image.clientWidth * 100 / content.clientWidth) : zoom;
      if (visible <= 10 && delta < 0) return;
      fit = false;
      resize(delta ? visible + delta : 100);
    }
    function showStatus(message) {
      if (reveal) message = message.replace(/请下载后.*$/, '请打开所在目录查看原件').replace('或下载原件', '或打开所在目录');
      status.textContent = message;
      status.hidden = !message;
    }
    async function load(page) {
      if (!Number.isInteger(page) || page < 1 || page > total) return;
      if (size > 50 * 1024 * 1024) {
        showStatus('文件超过 50 MB，请下载后查看');
        return;
      }
      request?.abort();
      request = new AbortController();
      const { signal } = request;
      const endpoint = new URL(url, location.href);
      if (token) {
        endpoint.searchParams.set('preview_id', token);
        endpoint.searchParams.set('page', page);
      }
      clearContent();
      stage.scrollTop = stage.scrollLeft = 0;
      showStatus(total > 1 ? '正在加载第 ' + page + ' 页…' : '正在加载预览…');
      try {
        const response = await fetch(endpoint, { cache: 'no-store', signal });
        const type = (response.headers.get('Content-Type') || '').split(';')[0];
        if (!response.ok) {
          const error = type === 'application/json' ? await response.json() : null;
          if (signal.aborted) return;
          tools.hidden = true;
          showStatus(typeof error?.detail === 'string' ? error.detail : '无法打开预览，请稍后重试或下载原件');
          return;
        }
        if (type === 'text/plain') {
          const text = await response.text();
          if (signal.aborted) return;
          const pre = document.createElement('pre');
          pre.textContent = text;
          content.append(pre);
          find('[data-text]').hidden = false;
        } else if (/^image\/(png|jpeg|webp|gif)$/.test(type)) {
          const blob = await response.blob();
          if (signal.aborted) return;
          const image = new Image();
          image.src = objectUrl = URL.createObjectURL(blob);
          await image.decode();
          if (signal.aborted) return;
          token = response.headers.get('X-Preview-Id') || '';
          current = page;
          total = Number(response.headers.get('X-Preview-Pages')) || 1;
          image.alt = name + (total > 1 ? ' · 第 ' + page + ' 页' : '');
          content.append(image);
          find('[data-pages]').hidden = total < 2;
          pageField.value = String(page);
          find('[data-count]').textContent = '/ ' + total;
          find('[data-prev]').disabled = page <= 1;
          find('[data-next]').disabled = page >= total;
          find('[data-zoom]').hidden = false;
          if (!response.headers.has('X-Preview-Pages')) fit = true;
          resize(zoom);
        } else {
          showStatus('无法显示预览，请重新登录或下载原件查看');
          return;
        }
        showStatus('');
        tools.hidden = false;
      } catch (error) {
        if (signal.aborted) return;
        clearContent();
        tools.hidden = true;
        showStatus('预览加载失败，请稍后重试或下载原件');
      }
    }
    function keydown(event) {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopImmediatePropagation();
        close();
      } else if (event.key === 'Tab') {
        const stops = [...mask.querySelectorAll('button:enabled,input,[tabindex="0"]')].filter(el => el.getClientRects().length);
        const index = stops.indexOf(document.activeElement);
        if (index < 0 || (event.shiftKey ? index === 0 : index === stops.length - 1)) {
          event.preventDefault();
          stops[event.shiftKey ? stops.length - 1 : 0].focus();
        }
      } else if (event.target !== pageField && total > 1 && !tools.hidden && ['ArrowLeft', 'ArrowRight'].includes(event.key)) {
        event.preventDefault();
        event.stopPropagation();
        load(current + (event.key === 'ArrowLeft' ? -1 : 1));
      }
    }
    closeActive = close;
    closeButton.onclick = close;
    mask.onclick = event => { if (event.target === mask) close(); };
    const fileButton = find('[data-download]');
    if (reveal) fileButton.textContent = '打开所在目录';
    fileButton.hidden = !reveal && !download;
    fileButton.onclick = () => { close(); (reveal || download)(); };
    find('[data-prev]').onclick = () => load(current - 1);
    find('[data-next]').onclick = () => load(current + 1);
    pageField.onfocus = () => pageField.select();
    pageField.onblur = () => { pageField.value = String(current); };
    pageField.onkeydown = event => {
      if (event.key === 'Enter') {
        event.preventDefault();
        const page = Number(pageField.value);
        stage.focus();
        if (page !== current) load(page);
      }
    };
    find('[data-minus]').onclick = () => changeZoom(-25);
    find('[data-plus]').onclick = () => changeZoom(25);
    find('[data-scale]').onclick = () => changeZoom(0);
    find('[data-fit]').onclick = () => { fit = !fit; resize(100); };
    window.addEventListener('keydown', keydown, true);
    window.addEventListener('pagehide', close);
    load(1);
  }

  window.ApexAttachmentPreview = { open, close: () => closeActive?.() };
})();
