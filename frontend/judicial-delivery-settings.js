(() => {
  const section = document.getElementById('settings-section-judicial-delivery');
  if (!section) return;

  const endpoint = '/api/case-manager/judicial-automation/delivery-archive-scope';
  const form = document.getElementById('judicial-delivery-scope-form');
  const hint = document.getElementById('judicial-delivery-scope-hint');
  const status = document.getElementById('judicial-delivery-scope-status');
  const save = document.getElementById('judicial-delivery-scope-save');
  const retry = document.getElementById('judicial-delivery-scope-retry');
  const choices = form.querySelectorAll('[data-delivery-scope]');
  const descriptions = {
    new: '从本次保存起，只处理新送达的材料。',
    recent: '处理保存前 30 天内收到的材料，以及此后的新送达。',
    all: '处理已同步到 Stella 且符合自动归档条件的送达材料。',
  };
  const dateTime = new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'medium', hour12: false });
  let saved;
  let selected;
  let busy = false;

  function render() {
    for (const choice of choices) {
      const active = choice.dataset.deliveryScope === selected;
      choice.classList.toggle('active', active);
      choice.setAttribute('aria-pressed', String(active));
      choice.disabled = busy;
    }
    save.disabled = busy || selected === saved.scope;
    hint.textContent = selected === saved.scope && saved.since
      ? `当前归档起点为 ${dateTime.format(new Date(saved.since))}。`
      : descriptions[selected];
  }

  async function request(options = {}) {
    const response = await fetch(endpoint, { cache: 'no-store', ...options });
    if (!response.ok) throw new Error('自动归档设置请求失败');
    return response.json();
  }

  async function load() {
    if (busy) return;
    busy = true;
    form.hidden = true;
    retry.hidden = true;
    status.textContent = '正在读取自动归档设置…';
    try {
      saved = await request();
      selected = saved.scope;
      form.hidden = false;
      status.textContent = '';
    } catch {
      status.textContent = '暂时无法读取自动归档设置';
      retry.hidden = false;
    } finally {
      busy = false;
      if (!form.hidden) render();
    }
  }

  for (const choice of choices) {
    choice.addEventListener('click', () => {
      selected = choice.dataset.deliveryScope;
      status.textContent = '';
      render();
    });
  }
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (busy || !saved || selected === saved.scope) return;
    busy = true;
    render();
    status.textContent = '正在保存…';
    try {
      saved = await request({
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scope: selected }),
      });
      selected = saved.scope;
      status.textContent = '自动归档时间范围已保存';
    } catch {
      status.textContent = '保存失败，请重试';
    } finally {
      busy = false;
      render();
    }
  });
  section.addEventListener('settings:opened', load);
  retry.addEventListener('click', load);
})();
