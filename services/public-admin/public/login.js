(() => {
  'use strict';

  const form = document.getElementById('login');
  const button = form.querySelector('button');
  const password = document.getElementById('password');
  const message = document.getElementById('message');
  const view = new URLSearchParams(location.search).get('view');
  const returnView = ['website', 'application', 'messages'].includes(view) ? view : '';
  if (returnView) message.textContent = '登录已过期。请重新登录后继续。';

  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (button.disabled) return;
    button.disabled = true;
    message.dataset.state = 'loading';
    message.textContent = '正在登录…';
    try {
      const response = await fetch('/api/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password: password.value }),
      });
      if (response.ok) {
        password.value = '';
        location.replace(returnView ? '/#' + returnView : '/');
        return;
      }
      const knownErrors = { 401: '管理员密码不正确，请重新输入。', 429: '尝试过于频繁，请等一分钟后再登录。' };
      message.dataset.state = 'error';
      message.textContent = knownErrors[response.status] || '暂时无法登录，请稍后再试。';
      if (response.status === 401) {
        password.value = '';
        password.focus();
      }
    } catch {
      message.dataset.state = 'error';
      message.textContent = '连接失败，请检查网络后重试。';
    } finally {
      button.disabled = false;
    }
  });
})();
