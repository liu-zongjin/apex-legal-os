/* One file picker for tree, column and search views. Only the host knows what a
   checked path means (one file, a recursive scope, a directory ID or a session). */
(() => {
  'use strict';
  const bindings = new WeakMap();
  const entities = {'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'};
  const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => entities[ch]);
  const attributes = data => Object.entries(data || {}).map(([key, value]) =>
    /^[a-z][a-z0-9-]*$/.test(key) && value != null ? ` data-${key}="${esc(value)}"` : '').join('');
  const chevron = '<svg class="apf-chevron" aria-hidden="true" viewBox="0 0 16 16" fill="none"><path d="m6.25 3.75 4.25 4.25-4.25 4.25" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const folderIcon = '<svg viewBox="0 0 24 24" fill="none" aria-hidden="true"><path fill="currentColor" d="M2 6a2.5 2.5 0 0 1 2.5-2.5H10l2.3 2.25h7.2A2.5 2.5 0 0 1 22 8.25v9A2.75 2.75 0 0 1 19.25 20H4.75A2.75 2.75 0 0 1 2 17.25Z"/><path d="M2 8h20" stroke="white" stroke-opacity=".55" stroke-width="1.4"/></svg>';
  const symbols = {
    pdf: 'M6.5 18c5.8-8.4 3.2-11.7 2.9-9.3-.4 3.6 7.7 9.2 7.6 6.1-.1-1.8-12.4.6-10.5 3.2Z',
    word: 'm7.5 10.5 2 6 2.5-5 2.5 5 2-6',
    sheet: 'M8 10h8v7H8zM8 13.5h8M11 10v7',
    media: 'M10 10v7l5-3.5Z',
    image: 'm7 17 3-4 2.5 3 1.8-2.2L17 17M14.5 10.5h.01',
    file: 'M8.5 11h7m-7 3h7m-7 3H13',
  };
  function fileIcon(name) {
    const ext = String(name).split('.').pop().toLowerCase();
    const type = ext === 'pdf' ? 'pdf' : /^(docx?|rtf|wps)$/.test(ext) ? 'word'
      : /^(xlsx?|csv|numbers)$/.test(ext) ? 'sheet'
      : /^(mp[34]|mov|m4a|wav|avi|mkv)$/.test(ext) ? 'media'
      : /^(png|jpe?g|gif|webp|heic)$/.test(ext) ? 'image' : 'file';
    return `<svg class="apf-${type}" aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" stroke-linejoin="round" stroke-linecap="round" stroke-width="1.55" fill="none">
      <path d="M6 2h8l5.5 5.5V20a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Z" fill="currentColor" fill-opacity=".08"/>
      <path d="M14 2v5.5h5.5" opacity=".75"/><path d="${symbols[type]}"/></svg>`;
  }

  // iconHtml and extraHtml are markup from the application's existing Finder
  // and status renderers. Paths, filenames and metadata never enter handlers.
  function row(item, options = {}) {
    const o = options, folder = !!item.is_directory, path = esc(item.path);
    const name = item.name ?? String(item.path).split('/').pop();
    const title = esc(o.title ?? item.path);
    const check = o.selectable === false ? '<span class="apf-slot" aria-hidden="true"></span>' :
      `<input type="checkbox" class="apf-check ${esc(o.checkClass)}"${attributes(o.checkData)}
        aria-label="${esc(o.checkLabel ?? ('选择' + (folder ? '文件夹 ' : '文件 ') + item.path))}"
        title="${esc(o.checkTitle ?? o.checkLabel ?? item.path)}" ${o.checked ? 'checked' : ''} ${o.mixed ? 'data-mixed' : ''} ${o.disabled ? 'disabled' : ''}>`;
    const toggle = folder && typeof o.expanded === 'boolean' ? ` aria-expanded="${o.expanded}"` : '';
    const openable = o.openable ?? folder;
    const start = openable
      ? `<button type="button" class="apf-body apf-open ${esc(o.openClass)}" ${o.openDisabled ? 'disabled' : ''} data-path="${path}"${attributes(o.openData)}${toggle}
           ${o.openLabel ? 'aria-label="' + esc(o.openLabel) + '"' : ''} ${o.loading ? 'aria-busy="true"' : ''} title="${title}">`
      : '<span class="apf-body">';
    const depth = Math.min(8, Math.max(0, Number(o.depth) || 0));
    return `<div class="apf-row ${folder ? 'apf-folder' : 'apf-document'}${o.column ? ' apf-column' : ''} ${esc(o.rowClass)}"
        data-path="${path}"${attributes(o.data)} style="--apf-depth:${depth}" title="${title}">
      ${check}${start}
        ${o.column ? '' : folder && openable ? chevron : '<span class="apf-spacer" aria-hidden="true"></span>'}
        <span class="apf-icon" aria-hidden="true">${o.iconHtml || (folder ? folderIcon : fileIcon(name))}</span>
        <span class="apf-copy"><span class="apf-name ${esc(o.nameClass)}">${esc(name)}</span>${o.detail ? '<span class="apf-detail">' + esc(o.detail) + '</span>' : ''}</span>
        ${o.extraHtml || ''}${o.meta ? '<span class="apf-meta">' + esc(o.meta) + '</span>' : ''}
        ${o.column && folder && openable ? chevron : ''}
      ${openable ? '</button>' : '</span>'}
    </div>`;
  }

  // Static session sources contain only leaves. Accumulate folder totals in
  // one pass without scanning the whole list again for each directory.
  function tree(paths, expanded, selected, describe) {
    const branch = () => ({dirs:new Map(), files:[], count:0, total:0});
    const root = branch();
    paths.forEach((path, index) => {
      const parts = path.split('/'), name = parts.pop();
      let node = root;
      for (const part of parts) {
        if (!node.dirs.has(part)) node.dirs.set(part, {...branch(), name:part, path:node.path ? node.path + '/' + part : part});
        node = node.dirs.get(part);
        node.total++;
        if (selected.has(path)) node.count++;
      }
      node.files.push({path, name, index, is_directory:false});
    });
    const sort = (a,b) => a.name.localeCompare(b.name,'zh-CN');
    const result = [];
    function walk(node, depth) {
      for (const dir of [...node.dirs.values()].sort(sort)) {
        const {path, name, count, total} = dir;
        const item = {name, path, is_directory:true};
        const info = {depth, count, total, expanded:expanded.has(path), checked:count === total};
        result.push(row(item, {...info, mixed:count > 0 && count < total,
          meta:(count ? '已选 ' + count + ' / ' : '') + total + ' 个文件', ...describe?.(item, info)}));
        if (info.expanded) walk(dir, depth + 1);
      }
      for (const item of node.files.sort(sort)) {
        const info = {depth, index:item.index, checked:selected.has(item.path)};
        result.push(row(item, {...info, ...describe?.(item, info)}));
      }
    }
    walk(root, 0);
    return result.join('');
  }

  function sync(host) {
    for (const box of host.querySelectorAll('.apf-check[data-mixed]')) box.indeterminate = true;
  }

  function attach(host, actions) {
    // Delegation survives replacement of search results, branches or columns.
    sync(host);
    if (bindings.has(host)) {
      bindings.set(host, actions);
      return;
    }
    bindings.set(host, actions);
    const listen = (type, handler) => host.addEventListener(type, event => {
      const entry = event.target.closest('.apf-row');
      if (!entry || !host.contains(entry) || event.defaultPrevented) return;
      const current = bindings.get(host);
      handler(current, entry.dataset.path, event, entry);
    });
    listen('change', (api, path, event, entry) => {
      if (event.target.matches('.apf-check')) api.change?.(path, event.target.checked, event, entry);
    });
    listen('click', (api, path, event, entry) => {
      if (event.target.closest('input, a, button:not(.apf-open), [data-apf-action]')) return;
      const opener = entry.querySelector('.apf-open');
      if (opener?.disabled) return;
      if (opener) api.open?.(path, event, entry);
      else if (api.activate) api.activate(path, event, entry);
      else entry.querySelector('.apf-check:not(:disabled)')?.click();
    });
    listen('dblclick', (api, path, event, entry) => {
      if (!event.target.closest('input, [data-apf-action]')) api.preview?.(path, event, entry);
    });
    listen('contextmenu', (api, path, event, entry) => api.context?.(path, event, entry));
    listen('keydown', (api, path, event, entry) => {
      if (event.altKey || event.metaKey || event.ctrlKey || event.shiftKey) return;
      const opener = entry.querySelector('.apf-open');
      if ((event.key === 'ArrowRight' || event.key === 'ArrowLeft') && opener?.hasAttribute('aria-expanded')) {
        if (opener.getAttribute('aria-expanded') === String(event.key === 'ArrowLeft')) {
          event.preventDefault();
          event.stopPropagation();
          opener.click();
        }
        return;
      }
      if (!['ArrowUp','ArrowDown','Home','End'].includes(event.key)) return;
      const rows = [...entry.parentElement.querySelectorAll(':scope > .apf-row')];
      const step = event.key === 'ArrowUp' || event.key === 'End' ? -1 : 1;
      let i = event.key === 'Home' ? 0 : event.key === 'End' ? rows.length - 1 : rows.indexOf(entry) + step;
      event.preventDefault();
      event.stopPropagation();
      while (rows[i]) {
        const target = (opener === event.target && rows[i].querySelector('.apf-open:enabled')) ||
          rows[i].querySelector('.apf-check:enabled, button:enabled, [tabindex="0"]');
        if (target) return target.focus();
        i += step;
      }
    });
  }
  window.ApexFilePicker = Object.freeze({row, tree, attach, sync, folderIcon, fileIcon});
})();
