(() => {
  'use strict';

  const form = document.getElementById('login');
  const button = form.querySelector('[type="submit"]');
  const reveal = document.getElementById('reveal');
  const password = document.getElementById('password');
  const message = document.getElementById('message');
  const view = new URLSearchParams(location.search).get('view');
  const views = ['website', 'application', 'messages'];
  // A redirect from a bookmarked dashboard may retain the original fragment.
  const requested = views.includes(view) ? view : location.hash.slice(1);
  const returnView = views.includes(requested) ? requested : '';
  if (views.includes(view)) message.textContent = '登录已过期，请重新登录。';

  function showPassword(visible) {
    password.type = visible ? 'text' : 'password';
    reveal.setAttribute('aria-pressed', String(visible));
  }
  reveal.addEventListener('click', () => showPassword(password.type === 'password'));
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) showPassword(false);
  });
  password.addEventListener('input', () => {
    password.removeAttribute('aria-invalid');
    if (message.dataset.state !== 'loading') message.textContent = '';
  });

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (button.disabled) return;
    if (!password.value) {
      message.dataset.state = 'error';
      message.textContent = '请输入管理员密码。';
      password.setAttribute('aria-invalid', 'true');
      password.focus();
      return;
    }
    showPassword(false);
    button.disabled = reveal.disabled = password.readOnly = true;
    message.dataset.state = 'loading';
    message.textContent = '正在登录…';
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch('/api/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: password.value }), signal: controller.signal,
      });
      if (response.ok && (await response.json()).ok === true) {
        password.value = '';
        location.replace(returnView ? '/#' + returnView : '/');
        return;
      }
      const knownErrors = { 401: '管理员密码不正确，请重新输入。', 429: '尝试过于频繁，请等一分钟后再登录。' };
      message.dataset.state = 'error';
      message.textContent = knownErrors[response.status] || '暂时无法登录，请稍后再试。';
      if (response.status === 401) {
        password.value = '';
        password.setAttribute('aria-invalid', 'true');
        password.focus();
      }
    } catch {
      message.dataset.state = 'error';
      message.textContent = controller.signal.aborted ? '登录超时，请重试。' : '连接失败，请检查网络后重试。';
    } finally {
      clearTimeout(timeout);
      button.disabled = reveal.disabled = password.readOnly = false;
    }
  });
})();
