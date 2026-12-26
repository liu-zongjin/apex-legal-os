(function (global) {
  'use strict';
  const instances = new WeakMap(), live = new Set();
  const SORT_KEY = 'apex.casePicker.sort', RECENT_KEY = 'apex.casePicker.recent';
  const labels = { recent: '常用优先', updated: '最近更新', name: '案件名称', client: '按客户' };
  const collator = new Intl.Collator('zh-CN', { numeric: true });
  let uid = 0;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
  const read = (key, fallback) => { try { return JSON.parse(global.localStorage.getItem(key)) ?? fallback; } catch (_) { return fallback; } };
  const write = (key, value) => { try { global.localStorage.setItem(key, JSON.stringify(value)); } catch (_) {} };
  const recentIds = () => { const value = read(RECENT_KEY, []); return Array.isArray(value) ? value.map(Number).filter(id => Number.isFinite(id) && id > 0).slice(0, 8) : []; };
  const storedSort = () => { const value = read(SORT_KEY, 'recent'); return Object.prototype.hasOwnProperty.call(labels, value) ? value : 'recent'; };
  const clients = item => [...new Set((item.clients || []).map(client => client.name).filter(Boolean))];
  // A series display name can be just its code; the saved case title is the full name.
  const caseName = item => {
    const title = String(item.title || item.case_name || '').trim();
    if (title && title !== String(item.series_code || '').trim()) return title;
    const display = String(item.display_name || item.series_display_name || '').trim();
    const code = String(item.series_code || '').trim();
    return display && display !== code ? [code, display].filter(Boolean).join(' · ') : title || display || code || '未命名案件';
  };
  function flatten(items) {
    const seen = new Set(), rows = [];
    (items || []).forEach(root => {
      [root, ...(root.children || root.series_children || []).map(child => ({ ...child, parentTitle: root.title, parentId: root.id, case_kind: 'series_child', clients: child.clients?.length ? child.clients : root.clients }))].forEach(item => {
        if (!item.id || seen.has(Number(item.id))) return;
        seen.add(Number(item.id)); rows.push(item);
      });
    });
    return rows;
  }
  function sortRows(rows, sort, recent = []) {
    const nameCompare = (a, b) => collator.compare(caseName(a), caseName(b)) || Number(a.id) - Number(b.id);
    const updatedCompare = (a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')) || Number(b.id) - Number(a.id);
    const rank = id => { const index = recent.indexOf(Number(id)); return index < 0 ? Infinity : index; };
    return [...rows].sort((a, b) => {
      if (sort === 'recent') return (rank(a.id) - rank(b.id)) || updatedCompare(a, b);
      if (sort === 'updated') return updatedCompare(a, b);
      return nameCompare(a, b);
    });
  }
  function displayRows(rows, sort, recent = []) {
    const sorted = sortRows(rows, sort, recent);
    if (sort === 'client') {
      const groups = new Map();
      sorted.forEach(item => (clients(item).length ? clients(item) : ['未关联客户']).forEach(name => {
        if (!groups.has(name)) groups.set(name, []);
        groups.get(name).push(item);
      }));
      return [...groups.keys()].sort((a, b) => a === '未关联客户' ? 1 : b === '未关联客户' ? -1 : collator.compare(a, b))
        .flatMap(group => groups.get(group).map(item => ({ item, group })));
    }
    return sorted.map(item => ({ item, group: sort === 'recent' ? (recent.includes(Number(item.id)) ? '最近使用' : '全部在办案件') : '' }));
  }
  function highlight(value, query) {
    const raw = String(value || ''), needle = String(query || '').trim().toLocaleLowerCase();
    if (!needle) return esc(raw);
    const hit = raw.toLocaleLowerCase().indexOf(needle);
    return hit < 0 ? esc(raw) : `${esc(raw.slice(0, hit))}<mark>${esc(raw.slice(hit, hit + needle.length))}</mark>${esc(raw.slice(hit + needle.length))}`;
  }
  function caseSymbol(series, child) {
    const kind = series ? '系列案件' : child ? '系列子案' : '普通案件';
    const path = series ? 'M3 8l9-5 9 5-9 5zM3 12l9 5 9-5M3 16l9 5 9-5'
      : child ? 'M5 4v9a3 3 0 0 0 3 3h11m-5-5 5 5-5 5'
      : 'M8 7V5a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2M5 7h14a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2ZM3 12a24 24 0 0 0 18 0m-9 1v2';
    return `<span class="apex-case-symbol${series || child ? ' related' : ''}" role="img" aria-label="${kind}">
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${path}"/></svg></span>`;
  }
  function caseContent(item, query, detailed, group, layout) {
    const title = caseName(item);
    const series = item.case_kind === 'series', child = item.case_kind === 'series_child';
    const numbers = [...new Set((item.case_numbers || []).map(row => row.case_no).filter(Boolean))];
    const compact = value => value.replace(/[\s（）()]/g, '').toLowerCase();
    const needle = query.replace(/^(?:案号|当事人)[：:]\s*/, '');
    const searchNumber = compact(needle);
    const number = (searchNumber && numbers.find(value => compact(value).includes(searchNumber))) || numbers[0];
    const parent = item.parentTitle && !title.includes(item.parentTitle) ? item.parentTitle : '';
    const names = clients(item);
    const kind = series ? '系列案件' : child ? '系列子案' : '';
    const stage = series ? `${(item.children || item.series_children || []).length} 个子案` : item.current_stage;
    const otherNames = names.filter(name => !title.includes(name) && group !== name);
    const caseType = !title.includes(item.case_type) && item.case_type;
    const extraNumbers = numbers.length > 1 && `另 ${numbers.length - 1} 个案号`;
    let fields = [kind, number, extraNumbers, parent, caseType, otherNames.join('、')];
    if (layout === 'association') {
      // Keep the identifying fields together; the details toggle reveals the full record.
      const client = otherNames.find(name => needle && name.includes(needle)) || otherNames[0];
      const clientLabel = otherNames.length > 1 ? `${client}等 ${otherNames.length} 位客户` : client;
      fields = [kind, number, extraNumbers, !number && (parent || clientLabel || caseType)];
    }
    const summary = fields.filter(Boolean).join(' · ') || (item.updated_at ? '更新于 ' + item.updated_at.slice(0, 10) : '');
    const full = [kind, parent, item.case_type, series && item.current_stage, numbers.join('、'), names.join('、')].filter(Boolean).join(' · ');
    const label = [title, stage, full].filter(Boolean).join(' · ');
    const icon = detailed ? caseSymbol(series, child) : `<span class="apex-case-picker-check" aria-hidden="true">
      <svg width="14" height="14" viewBox="0 0 16 16" fill="none"><path d="M3 8.3 6.3 11.5 13 4.5" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg></span>`;
    const content = `${icon}<span class="apex-case-picker-content">
      <strong>${highlight(title, needle)}</strong>
      ${summary ? `<small class="apex-case-summary">${highlight(summary, needle)}</small>` : ''}
      ${full || summary ? `<small class="apex-case-full">${highlight(full || summary, needle)}</small>` : ''}
      ${stage ? `<span class="apex-case-stage">${highlight(stage, needle)}</span>` : ''}
    </span>`;
    return { content, label };
  }
  async function request(url, { signal } = {}) {
    const response = await global.fetch(url, { credentials: 'same-origin', signal });
    if (!response.ok) throw new Error('案件列表读取失败，请重试');
    return response.json();
  }
  async function load(query = '', options = {}) {
    const result = [], send = options.request || request;
    let offset = 0;
    do {
      if (options.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      const page = await send(`/api/case-manager/case-lookup?q=${encodeURIComponent(query)}&limit=200&offset=${offset}`, { signal: options.signal });
      result.push(...(page.items || []));
      if (!page.has_more) break;
      const next = Number(page.next_offset);
      if (next <= offset || !Number.isFinite(next)) throw new Error('案件列表分页异常，请重试');
      offset = next;
    } while (true);
    return result;
  }
  class CasePicker {
    constructor(options) {
      this.options = options;
      this.input = typeof options.input === 'string' ? document.querySelector(options.input) : options.input;
      this.menu = typeof options.menu === 'string' ? document.querySelector(options.menu) : options.menu;
      if (!this.input || !this.menu) throw new Error('案件选择器缺少输入框或候选容器');
      this.uid = ++uid; this.sequence = 0; this.rows = []; this.visible = 60; this.active = -1;
      this.selected = new Set((Array.isArray(options.value) ? options.value : [options.value]).filter(Boolean).map(Number));
      this.sort = storedSort(); this.recent = recentIds(); this.opened = false;
      this.menu.classList.add('apex-case-picker-menu');
      this.menu.classList.toggle('apex-case-picker-inline', !!options.inline);
      this.menu.classList.toggle('apex-case-picker-multi', options.mode === 'multiple');
      if (!this.menu.id) this.menu.id = `apex-case-picker-${this.uid}`;
      // Old containers retain their IDs, but all presentation is owned here.
      this.menu.removeAttribute('role'); this.menu.hidden = true;
      if (!options.inline) { this.home = this.menu.parentNode; document.body.appendChild(this.menu); }
      this.input.setAttribute('role', 'combobox');
      this.input.setAttribute('aria-autocomplete', 'list');
      this.input.setAttribute('aria-expanded', 'false');
      this.input.setAttribute('aria-controls', `${this.menu.id}-list`);
      this.onFocus = () => this.open(false);
      this.onInput = () => {
        this.cancelRequest(); this.opened = false; this.active = -1;
        if (!this.options.inline && this.options.mode !== 'multiple') this.selected.clear();
        this.input.removeAttribute('aria-activedescendant');
        this.display = [];
        if (!this.menu.hidden) this.menu.innerHTML = '<div class="apex-case-picker-state" role="status">正在搜索在办案件…</div>';
        this.options.onInput?.(this.input.value);
        clearTimeout(this.timer); this.timer = setTimeout(() => this.open(true), 180);
      };
      this.onKey = event => this.keyDown(event);
      this.onMenuKey = event => {
        if (event.key !== 'Escape' || event.isComposing || this.options.inline) return;
        event.stopPropagation();
        this.input.focus({ preventScroll: true });
        this.close();
      };
      this.onClick = event => this.click(event);
      this.onPointer = event => { if (event.target.closest('[data-case-index]')) event.preventDefault(); };
      this.input.addEventListener('focus', this.onFocus);
      this.input.addEventListener('click', this.onFocus);
      this.input.addEventListener('input', this.onInput);
      this.input.addEventListener('keydown', this.onKey);
      this.menu.addEventListener('click', this.onClick);
      this.menu.addEventListener('keydown', this.onMenuKey);
      this.menu.addEventListener('pointerdown', this.onPointer);
      instances.set(this.input, this); live.add(this);
    }
    cancelRequest() { ++this.sequence; this.controller?.abort(); }
    async open(useQuery = false) {
      if (this.destroyed || this.input.disabled) return;
      clearTimeout(this.timer);
      const query = useQuery || this.options.inline ? this.input.value.trim() : (this.selected.size ? '' : this.input.value.trim());
      if (this.opened && this.query === query) return;
      this.cancelRequest();
      const sequence = this.sequence;
      this.controller = new AbortController(); this.query = query; this.opened = true;
      this.display = []; this.active = -1;
      this.input.removeAttribute('aria-activedescendant');
      this.sort = storedSort(); this.recent = recentIds();
      this.menu.hidden = false; this.menu.classList.add('is-open');
      this.input.setAttribute('aria-expanded', 'true');
      this.menu.innerHTML = '<div class="apex-case-picker-state" role="status">正在加载在办案件…</div>';
      this.place();
      try {
        const source = this.options.items
          ? (typeof this.options.items === 'function' ? await this.options.items(query) : this.options.items)
          : await load(query, { request: this.options.request, signal: this.controller.signal });
        if (sequence !== this.sequence || this.destroyed) return;
        this.rows = flatten(Array.isArray(source) ? source : source.items);
        if (this.options.filter) this.rows = this.rows.filter(this.options.filter);
        this.visible = 60; this.active = -1; this.render();
        this.input.dispatchEvent(new CustomEvent('apex:case-open', { bubbles: true, detail: { count: this.rows.length } }));
      } catch (error) {
        if (sequence !== this.sequence || this.destroyed || error.name === 'AbortError') return;
        this.menu.innerHTML = `<div class="apex-case-picker-state" role="status">${esc(error.message)}</div><button type="button" class="apex-case-picker-more" data-case-retry>重新加载</button>`;
        this.place(); this.options.onError?.(error);
      }
    }
    render() {
      this.display = displayRows(this.rows, this.sort, this.recent);
      const selected = this.options.selected ? new Set(this.options.selected()) : this.selected;
      const end = Math.min(this.visible, this.display.length);
      let previousGroup = '';
      const html = this.display.slice(0, end).map(({ item, group }, index) => {
        const heading = group && group !== previousGroup && (this.sort === 'client' || index || group === '最近使用')
          ? `<div class="apex-case-picker-group">${esc(group)}</div>` : '';
        previousGroup = group;
        const { content, label } = caseContent(item, this.query, this.options.detailed, group, this.options.layout);
        const checked = selected.has(Number(item.id));
        return `${heading}<button type="button" tabindex="-1" id="apex-case-option-${this.uid}-${index}" role="option" aria-selected="${checked}"
          class="apex-case-picker-option${checked ? ' is-selected' : ''}" data-case-index="${index}" title="${esc(label)}" aria-label="${esc(label)}">${content}</button>`;
      }).join('');
      const multiple = this.options.mode === 'multiple';
      const grouped = this.sort === 'client' && this.display.length > this.rows.length;
      const more = end < this.display.length;
      const count = more && !grouped ? `${end} / ${this.rows.length}` : this.rows.length;
      this.menu.innerHTML = `<div class="apex-case-picker-head">
        <div role="group" aria-label="案件浏览方式">${Object.entries(labels).map(([key, label]) =>
          `<button type="button" data-case-sort="${key}" aria-pressed="${key === this.sort}" class="${key === this.sort ? 'is-on' : ''}">${label}</button>`).join('')}</div>
        <span class="apex-case-picker-tools">
          <span role="status">${this.query ? '匹配案件' : '在办案件'} ${count}</span>
          ${more ? `<button type="button" data-case-more title="已显示 ${end} / ${this.display.length} 项${grouped ? '（多客户案件分别归类）' : ''}">显示更多</button>` : ''}
          ${this.options.allowClear ? `<button type="button" data-case-clear>${esc(this.options.clearLabel || '清除案件')}</button>` : ''}
          ${end ? `<button type="button" data-case-details aria-pressed="${!!this.expanded}" aria-label="完整案件信息" title="展开或收起所有案号、案由和客户">
            <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="1.7" aria-hidden="true"><path d="M3 10h14M7 5l3-3 3 3M7 15l3 3 3-3"/></svg>
            <span>完整信息</span>
          </button>` : ''}
        </span>
      </div>
      <div id="${this.menu.id}-list" class="apex-case-picker-list" role="listbox" aria-label="在办案件" aria-multiselectable="${multiple}">
        ${html || `<div class="apex-case-picker-state" role="status">${this.query ? '没有找到匹配的在办案件，请换个关键词' : '暂无可选的在办案件'}</div>`}
      </div>`;
      this.syncActive(); this.place();
    }
    syncSelection() {
      const selected = this.options.selected ? new Set(this.options.selected()) : this.selected;
      this.menu.querySelectorAll('[data-case-index]').forEach(button => {
        const checked = selected.has(Number(this.display[button.dataset.caseIndex].item.id));
        button.classList.toggle('is-selected', checked);
        button.setAttribute('aria-selected', String(checked));
      });
    }
    click(event) {
      const details = event.target.closest('[data-case-details]');
      if (details) {
        const list = this.menu.querySelector('.apex-case-picker-list');
        const listTop = list.getBoundingClientRect().top;
        const anchor = [...list.children].find(row => row.getBoundingClientRect().bottom > listTop);
        const top = anchor?.getBoundingClientRect().top;
        this.expanded = !this.expanded;
        details.setAttribute('aria-pressed', String(this.expanded));
        if (anchor) list.scrollTop += anchor.getBoundingClientRect().top - top;
        this.place();
        return;
      }
      if (event.target.closest('[data-case-clear]')) {
        this.setValue(null); this.options.onClear?.();
        this.input.dispatchEvent(new CustomEvent('apex:case-change', { bubbles: true, detail: { item: null, ids: [] } }));
        return;
      }
      const sort = event.target.closest('[data-case-sort]');
      if (sort) {
        this.sort = sort.dataset.caseSort;
        write(SORT_KEY, this.sort);
        this.visible = 60; this.active = -1; this.render();
        this.input.focus({ preventScroll: true });
        return;
      }
      if (event.target.closest('[data-case-more]')) {
        const scrollTop = this.menu.querySelector('.apex-case-picker-list').scrollTop;
        this.visible += 60; this.render();
        this.menu.querySelector('.apex-case-picker-list').scrollTop = scrollTop;
        this.input.focus({ preventScroll: true });
        return;
      }
      if (event.target.closest('[data-case-retry]')) { this.opened = false; this.open(true); return; }
      const button = event.target.closest('[data-case-index]');
      if (!button) return;
      const item = this.display[Number(button.dataset.caseIndex)]?.item;
      if (!item) return;
      const selected = this.options.selected ? new Set(this.options.selected()) : this.selected;
      const id = Number(item.id), checked = !selected.has(id);
      this.selected = this.options.mode === 'multiple' ? selected : new Set([id]);
      if (this.options.mode === 'multiple') { if (checked) this.selected.add(id); else this.selected.delete(id); }
      // Freeze the order during selection so a second click still targets the same case.
      write(RECENT_KEY, [id, ...recentIds().filter(value => value !== id)].slice(0, 8));
      if (!this.options.inline && this.options.mode !== 'multiple') this.close();
      this.options.onSelect?.(item, checked);
      this.input.dispatchEvent(new CustomEvent('apex:case-change', { bubbles: true, detail: { item, ids: [...this.selected] } }));
      if (this.opened) this.syncSelection();
    }
    keyDown(event) {
      if (event.isComposing) return;
      if (event.key === 'Escape') { if (!this.options.inline && !this.menu.hidden) { event.stopPropagation(); this.close(); } return; }
      if (event.key === 'ArrowDown' && !this.opened) { event.preventDefault(); this.open(false); return; }
      if (!this.opened || !this.display?.length) return;
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault(); const count = Math.min(this.visible, this.display.length);
        this.active = this.active < 0 ? (event.key === 'ArrowDown' ? 0 : count - 1) : (this.active + (event.key === 'ArrowDown' ? 1 : -1) + count) % count;
        this.syncActive();
      } else if (event.key === 'Enter' && this.active >= 0) { event.preventDefault(); this.menu.querySelector(`[data-case-index="${this.active}"]`)?.click(); }
    }
    syncActive() {
      this.menu.querySelectorAll('[data-case-index]').forEach(button => button.classList.toggle('is-active', Number(button.dataset.caseIndex) === this.active));
      const active = this.menu.querySelector(`[data-case-index="${this.active}"]`);
      if (active) { this.input.setAttribute('aria-activedescendant', active.id); active.scrollIntoView({ block: 'nearest' }); }
      else this.input.removeAttribute('aria-activedescendant');
    }
    place(scrolling = false) {
      if (!this.opened || this.options.inline) return;
      const rect = this.input.getBoundingClientRect(), margin = 8, gap = 4;
      const viewport = global.visualViewport;
      const left = viewport?.offsetLeft || 0, top = viewport?.offsetTop || 0;
      const width = Math.min(Math.max(rect.width, 460), (viewport?.width || global.innerWidth) - margin * 2);
      const right = left + (viewport?.width || global.innerWidth);
      const bottom = top + (viewport?.height || global.innerHeight);
      if (!this.input.isConnected || !rect.width || !rect.height || (scrolling && (rect.bottom <= top || rect.top >= bottom))) {
        this.close();
        return;
      }
      const below = bottom - rect.bottom - margin - gap, above = rect.top - top - margin - gap;
      const flip = below < 260 && above > below;
      const height = Math.min(520, flip ? above : below);
      Object.assign(this.menu.style, {
        width: `${width}px`, maxHeight: `${height}px`,
        left: `${Math.max(left + margin, Math.min(rect.left, right - width - margin))}px`,
        top: flip ? 'auto' : `${rect.bottom + gap}px`,
        bottom: flip ? `${global.innerHeight - rect.top + gap}px` : 'auto',
      });
    }
    setValue(value) { this.selected = new Set((Array.isArray(value) ? value : [value]).filter(Boolean).map(Number)); if (this.opened) this.syncSelection(); }
    close() { this.expanded = false; clearTimeout(this.timer); this.cancelRequest(); this.opened = false; this.active = -1; this.menu.hidden = true; this.menu.classList.remove('is-open'); this.input.setAttribute('aria-expanded', 'false'); this.input.removeAttribute('aria-activedescendant'); }
    destroy() {
      if (this.destroyed) return;
      this.close(); this.destroyed = true;
      this.input.removeEventListener('focus', this.onFocus); this.input.removeEventListener('click', this.onFocus); this.input.removeEventListener('input', this.onInput); this.input.removeEventListener('keydown', this.onKey);
      this.menu.removeEventListener('click', this.onClick); this.menu.removeEventListener('pointerdown', this.onPointer);
      this.menu.removeEventListener('keydown', this.onMenuKey);
      if (this.home) this.menu.remove();
      instances.delete(this.input); live.delete(this);
    }
  }
  document.addEventListener('pointerdown', event => live.forEach(picker => { if (!picker.options.inline && !picker.input.contains(event.target) && !picker.menu.contains(event.target)) picker.close(); }));
  document.addEventListener('scroll', event => live.forEach(picker => { if (!picker.menu.contains(event.target)) picker.place(true); }), true);
  const reposition = () => live.forEach(picker => picker.place());
  global.addEventListener('resize', reposition);
  global.visualViewport?.addEventListener('resize', reposition);
  global.visualViewport?.addEventListener('scroll', reposition);
  document.addEventListener('transitionend', event => live.forEach(picker => {
    if (picker.opened && !picker.options.inline && event.target.contains(picker.input)) picker.place();
  }), true);
  global.addEventListener('message', event => {
    if (event.origin === location.origin && event.data?.type === 'apex:page-visibility' && (event.data.visible === false || event.data.active === false)) {
      live.forEach(picker => { if (!picker.options.inline) picker.close(); });
    }
  });
  new MutationObserver(() => live.forEach(picker => { if (!picker.input.isConnected) picker.destroy(); })).observe(document.documentElement, { childList: true, subtree: true });
  global.ApexCasePicker = { attach: options => { const input = typeof options.input === 'string' ? document.querySelector(options.input) : options.input; return instances.get(input) || new CasePicker(options); }, get: input => instances.get(input), closeAll: () => live.forEach(picker => picker.close()), load, flatten, sortRows, displayRows, caseName };
})(window);
