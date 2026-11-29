/* Case stages reuse the shared catalog picker; forms own persistence. */
(function (root) {
  'use strict';
  let catalog, pending, request = 0;
  function load() {
    if (catalog) return Promise.resolve(catalog);
    if (!pending) pending = fetch('/static/apex-case-stage-catalog.json?v=1')
      .then(response => { if (!response.ok) throw new Error('阶段目录暂不可用'); return response.json(); })
      .then(data => (catalog = data))
      .finally(() => { pending = null; });
    return pending;
  }
  function markup(value, attributes = '') {
    const escape = text => String(text || '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
    const current = String(value || '');
    return `<button class="input case-stage-picker-trigger${current ? '' : ' is-empty'}" type="button" value="${escape(current)}" ${attributes} onclick="openCaseStagePicker(this)" aria-haspopup="dialog" aria-expanded="false"><span data-stage-value>${escape(current || '选择或创建阶段')}</span><span aria-hidden="true">⌄</span></button>`;
  }
  function setValue(button, value) {
    button.value = String(value || '');
    const label = button.querySelector('[data-stage-value]');
    if (label) label.textContent = button.value || '选择或创建阶段';
    button.classList.toggle('is-empty', !button.value);
  }
  async function fetchOptions(url) {
    const controller = new AbortController();
    const timer = root.setTimeout(() => controller.abort(), 1500);
    try {
      const response = await fetch(url, {signal: controller.signal});
      return response.ok ? await response.json() : null;
    } catch (_) { return null; }
    finally { root.clearTimeout(timer); }
  }
  async function sharedCustomValues(query = '') {
    const [cases, documents] = await Promise.all([
      fetchOptions(`/api/case-manager/case-stages?q=${encodeURIComponent(query)}&limit=300`),
      fetchOptions('/api/suohan/options?type=stage')
    ]);
    return [...(cases?.items || []), ...(documents?.stage || []).map(item => item.name || item)]
      .map(value => String(value || '').trim()).filter(Boolean);
  }
  async function searchCaseStages(query) {
    return (await fetchOptions(`/api/case-manager/case-stages?q=${encodeURIComponent(query)}&limit=300`))?.items || [];
  }
  async function saveCustom(value) {
    const response = await fetch('/api/suohan/options', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ type: 'stage', name: value })
    });
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail || '自定义阶段保存失败');
    }
  }
  async function open(anchor, options = {}) {
    const sequence = ++request;
    anchor.focus({preventScroll:true});
    const [data, shared] = await Promise.all([load(), sharedCustomValues()]);
    if (sequence !== request || !anchor.isConnected || document.activeElement !== anchor) return;
    const items = data.groups.flatMap(group => group.items.map(item => ({...item, group:group.label})));
    const fixed = new Set(items.map(item => item.label));
    const custom = [...new Set([...(options.customValues || []), ...shared].map(value => String(value || '').trim()).filter(Boolean))]
      .filter(value => !fixed.has(value))
      .map(label => ({label, group:'自定义'}));
    if (options.value && !fixed.has(options.value) && !custom.some(item => item.label === options.value)) {
      custom.unshift({label:options.value, group:'自定义'});
    }
    root.ApexCausePicker.choose(anchor, {
      value:options.value || '', categories:[], itemGroup:'案件阶段', custom:true,
      itemGroups:[...data.groups.map(group => group.label), '自定义'],
      items:async query => {
        let matches = [];
        const words = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
        const hasLocalMatch = words.length && [...items, ...custom].some(item => {
          const searchable = [item.label, item.group, ...(item.aliases || [])].join(' ').toLowerCase();
          return words.every(word => searchable.includes(word));
        });
        if (query && !hasLocalMatch) {
          let timer;
          try {
            matches = await Promise.race([
              (options.searchCustom || searchCaseStages)(query),
              new Promise(resolve => { timer = root.setTimeout(() => resolve([]), 1500); })
            ]);
          } catch (_) { /* Keep the fixed catalog usable. */ }
          finally { root.clearTimeout(timer); }
        }
        const known = new Set(custom.map(item => item.label));
        return [...items, ...custom, ...[...new Set(matches)].filter(value => !fixed.has(value) && !known.has(value)).map(label => ({label, group:'自定义'}))];
      },
      itemNote:item => item.group,
      dialogLabel:'选择案件阶段', searchPlaceholder:'搜索阶段或程序分类',
      clearLabel:'清除阶段', customActionLabel:'创建自定义阶段',
      onChange:options.onChange, onCustom:options.onCustom
    });
  }
  root.ApexCaseStagePicker = {load, open, markup, setValue, saveCustom};
})(window);
