
function closeMainDatabaseDetailsModal() {
  const overlay = document.getElementById('main-db-details-overlay');
  if (overlay) overlay.remove();
}

// 历史备份文件选择弹窗
async function showExportFilesModal() {
  document.getElementById('storage-export-details')?.remove();
  const previousFocus = document.activeElement;
  const overlay = document.createElement('div');
  overlay.id = 'storage-export-details';
  overlay.className = 'storage-export-overlay';
  overlay.innerHTML = `<section role="dialog" aria-modal="true" aria-labelledby="storage-export-title" class="storage-export-dialog">
    <div class="storage-export-head"><strong id="storage-export-title">导出文件 · 完整明细</strong><button class="storage-action-btn" data-action="close">关闭</button></div>
    <p>包括应用打包副本、发布压缩包、验收截图、检查记录及业务导出。可预览或打开所在目录；删除会移除本机这一份文件，已保存到其它位置的副本不受影响。应用包内文件建议按完整目录核对，避免误删仍需使用的发布副本。</p>
    <div class="storage-export-toolbar"><input type="search" aria-label="搜索导出文件" placeholder="搜索文件名、路径或用途"><button class="storage-action-btn" data-action="csv">下载完整清单</button><button class="storage-action-btn" data-action="refresh">刷新</button></div>
    <div data-role="summary" role="status">正在读取完整文件列表…</div>
    <div class="storage-export-list" data-role="list"></div>
    <div data-role="feedback" role="status"></div>
    <div class="storage-export-toolbar"><button class="storage-action-btn" data-action="prev">上一页</button><span data-role="page"></span><button class="storage-action-btn" data-action="next">下一页</button><button class="storage-action-btn" data-action="select">选择本页</button><button class="storage-action-btn" data-action="clear">取消选择</button><button class="storage-action-btn" data-action="delete">删除所选文件</button></div>
    </section>`;
  document.body.appendChild(overlay);
  const $ = selector => overlay.querySelector(selector);
  const feedback = $('[data-role="feedback"]');
  let files = [], page = 0, selected = new Set(), confirmation = '', busy = false, ready = false;
  const pageSize = 50;
  const close = () => { if (!busy) { overlay.remove(); previousFocus?.focus(); } };
  function filtered() {
    const query = $('input').value.trim().toLowerCase();
    return files.filter(f => `${f.name} ${f.purpose}`.toLowerCase().includes(query));
  }
  function resetConfirmation() { confirmation = ''; feedback.textContent = ''; }
  function render() {
    const matches = filtered();
    page = Math.max(0, Math.min(page, Math.ceil(matches.length / pageSize) - 1));
    const visible = matches.slice(page * pageSize, (page + 1) * pageSize);
    $('[data-role="summary"]').textContent = `共 ${files.length} 个文件 · ${(files.reduce((n,f) => n + f.size,0)/1024/1024).toFixed(1)} MB；匹配 ${matches.length} 个；已选 ${selected.size} 个 · ${(files.filter(f => selected.has(f.name)).reduce((n,f) => n+f.size,0)/1024/1024).toFixed(1)} MB`;
    $('[data-role="page"]').textContent = `${matches.length ? page+1 : 0} / ${Math.ceil(matches.length/pageSize)} 页`;
    $('[data-action="prev"]').disabled = busy || page === 0;
    $('[data-action="next"]').disabled = busy || (page+1)*pageSize >= matches.length;
    $('[data-action="delete"]').disabled = busy || !selected.size;
    $('[data-action="delete"]').textContent = confirmation ? '确认永久删除所选文件' : '删除所选文件';
    $('[data-action="csv"]').disabled = !ready || busy;
    $('[data-action="select"]').disabled = !ready || busy;
    $('[data-action="refresh"]').disabled = busy;
    $('[data-role="list"]').innerHTML = visible.map(f => `<div class="storage-export-row"><input type="checkbox" aria-label="选择 ${escapeHtml(f.name)}" data-name="${escapeHtml(f.name)}" ${selected.has(f.name)?'checked':''} ${busy?'disabled':''}><div><strong>${escapeHtml(f.name.split('/').pop())}</strong><div class="storage-export-path">outputs/${escapeHtml(f.name)}</div><small>${escapeHtml(f.purpose)} · ${escapeHtml(f.modified)}</small>${storageFileActions('outputs', f)}</div><div><strong>${escapeHtml(f.size_fmt)}</strong><a class="storage-action-btn" href="/api/storage/exports/download?name=${encodeURIComponent(f.name)}" download>下载查看</a></div></div>`).join('') || '<p>没有匹配文件</p>';
  }
  async function load() {
    try {
      const data = await fetchStorageJson('/api/storage/exports');
      if (!overlay.isConnected) return;
      files = data.files || []; selected.clear(); ready = true; resetConfirmation(); render();
    } catch (error) { feedback.textContent = `列表读取失败：${error.message || '请重试'}`; }
  }
  $('input').oninput = () => { page=0; resetConfirmation(); render(); };
  $('[data-role="list"]').onchange = event => {
    const name = event.target.dataset.name;
    if (!name) return;
    if (event.target.checked && selected.size >= 200) { event.target.checked=false; feedback.textContent='每次最多选择 200 个文件'; return; }
    event.target.checked ? selected.add(name) : selected.delete(name); resetConfirmation(); render();
  };
  overlay.onclick = async event => {
    const action = event.target.closest('[data-action]')?.dataset.action;
    if (!action || busy) return;
    if (action==='close') return close();
    if (action==='refresh') return load();
    if (action==='prev') page--;
    if (action==='next') page++;
    if (action==='clear') selected.clear();
    if (action==='select') filtered().slice(page*pageSize,(page+1)*pageSize).forEach(f => { if(selected.size<200) selected.add(f.name); });
    if (action==='csv') {
      const cell = value => '"' + String(value).replace(/^[=+@-]/,"'$&").replaceAll('"','""') + '"';
      const csv = '\ufeff' + [['文件路径','用途','字节数','大小','修改时间'],...files.map(f=>['outputs/'+f.name,f.purpose,f.size,f.size_fmt,f.modified])].map(row=>row.map(cell).join(',')).join('\r\n');
      const url = URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
      const a=document.createElement('a');a.href=url;a.download='Stella导出文件完整清单.csv';a.dataset.downloadCategory='settings';a.dataset.downloadSource='存储管理';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);return;
    }
    if (action==='delete') {
      const chosen = files.filter(f=>selected.has(f.name));
      if (!chosen.length) return;
      const signature=JSON.stringify(chosen.map(f=>[f.name,f.revision]));
      if (confirmation!==signature) {
        confirmation=signature; render();
        feedback.textContent=`将永久删除 ${chosen.length} 个文件。应用包内单个文件删除可能使该打包副本无法使用；业务导出请先下载留存。核对路径后再次点击确认删除。`;return;
      }
      busy=true;render();
      try {
        const result=await fetchStorageJson('/api/storage/cleanup',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({type:'export_files',files:chosen.map(f=>({name:f.name,revision:f.revision}))})});
        busy=false;await load(); feedback.textContent=result.message || '已处理';
        refreshStorageAfterCleanup(result.message);
      } catch(error) { busy=false;resetConfirmation();render();feedback.textContent=error.message || '删除失败，请刷新核对'; }
      return;
    }
    resetConfirmation();render();
  };
  overlay.addEventListener('keydown',event=>{
    if(event.key==='Escape'){event.preventDefault();close();}
    if(event.key==='Tab'){
      const controls=[...overlay.querySelectorAll('button:not(:disabled),input:not(:disabled),a')];
      const first=controls[0],last=controls[controls.length-1];
      if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}
      else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}
    }
  });
  $('[data-action="close"]').focus();
  await load();
}

function showTemporaryFilesModal() {
  document.getElementById('storage-temporary-details')?.remove();
  const item = storageDataCache?.items?.find(entry => entry.raw === 'temp_files');
  const rows = item?.temporary_items;
  const priorityBytes = (rows || []).filter(row => row.cleanable && row.level === 'priority').reduce((sum, row) => sum + row.disk_size, 0);
  const overlay = document.createElement('div');
  overlay.id = 'storage-temporary-details';
  overlay.className = 'storage-export-overlay';
  const previousFocus = document.activeElement;
  overlay.innerHTML = `<div class="storage-export-dialog" role="dialog" aria-modal="true" aria-labelledby="temporary-title">
    <div class="storage-export-head"><strong id="temporary-title">临时文件 · 用途与清理建议</strong><button class="storage-action-btn" data-action="close">关闭</button></div>
    <p>占用来自开发打包副本、更新工具及验收产物。先清理不再使用的旧打包副本；最新候选包、回滚材料和未知文件建议保留。所有项目均不默认勾选。</p>
    <p>优先清理项合计 <strong>${formatStorageBytes(priorityBytes)}</strong>；“选择优先清理项”仅勾选旧打包副本，最新候选包和保留项不会被选中。</p>
    <div class="storage-export-toolbar"><input type="search" placeholder="搜索目录、用途或建议" aria-label="搜索临时文件"><button class="storage-action-btn" data-action="priority">选择优先清理项</button></div>
    <div class="storage-export-list" data-list></div>
    <div class="storage-export-toolbar" data-pagination></div>
    <p data-feedback role="status" aria-live="polite">选择后可查看预计释放空间及删除影响。清理前会重新核对文件是否变化或被使用。</p>
    <div class="storage-export-head"><span data-selection></span><button class="storage-action-btn" data-action="delete" disabled>清理所选项目</button></div>
  </div>`;
  const close = () => { overlay.remove(); previousFocus?.focus(); };
  const selected = new Set();
  let page = 0, query = '', confirmed = '', busy = false;
  const feedback = overlay.querySelector('[data-feedback]');
  const deleteButton = overlay.querySelector('[data-action="delete"]');
  const selectedRows = () => (rows || []).filter(row => selected.has(row.name));
  function resetConfirmation() {
    confirmed = ''; deleteButton.textContent = '清理所选项目';
    feedback.textContent = '删除所选目录及其内容后无法撤销；请先确认无需保留安装包或验收记录。';
  }
  function render() {
    const filtered = (rows || []).filter(row => [row.name, row.title, row.recommendation].some(value => value.toLowerCase().includes(query)));
    const pages = Math.max(1, Math.ceil(filtered.length / 40)); page = Math.min(page, pages - 1);
    overlay.querySelector('[data-list]').innerHTML = filtered.slice(page * 40, page * 40 + 40).map(row => {
      const index = rows.indexOf(row);
      const label = row.level === 'priority' ? '优先清理' : row.level === 'optional' ? '按需清理' : '建议保留';
      return `<label class="storage-export-row storage-temporary-row">
        ${row.cleanable ? `<input type="checkbox" data-index="${index}" aria-label="选择 ${escapeHtml(row.name)}" ${selected.has(row.name) ? 'checked' : ''} ${busy ? 'disabled' : ''}>` : '<span aria-hidden="true">—</span>'}
        <div><strong>${escapeHtml(row.title)} · ${label}</strong><div class="storage-export-path">${escapeHtml(row.name)}</div>
        <p>${escapeHtml(row.recommendation)}</p><p>清理影响：${escapeHtml(row.impact)}</p>
        <small>${row.count} 个文件 · 最近修改 ${escapeHtml(new Date(row.modified_at * 1000).toLocaleString('zh-CN'))}</small>${storageFileActions('temp_files', row)}</div>
        <div><strong>${escapeHtml(row.size_fmt)}</strong>${row.disk_size !== row.size ? `<small>整项 ${escapeHtml(row.disk_size_fmt)}<br>含另列缓存或日志</small>` : ''}</div></label>`;
    }).join('') || '<p>没有匹配的临时文件。</p>';
    overlay.querySelector('[data-pagination]').innerHTML = `<span>${filtered.length} 项 · 第 ${page + 1} / ${pages} 页</span><button class="storage-action-btn" data-page="-1" ${page === 0 ? 'disabled' : ''}>上一页</button><button class="storage-action-btn" data-page="1" ${page + 1 === pages ? 'disabled' : ''}>下一页</button>`;
    const chosen = selectedRows();
    overlay.querySelector('[data-selection]').textContent = `已选 ${chosen.length} 项 · 预计释放 ${formatStorageBytes(chosen.reduce((sum, row) => sum + row.disk_size, 0))}`;
    deleteButton.disabled = busy || !chosen.length;
  }
  overlay.querySelector('[data-action="close"]').onclick = () => { if (!busy) close(); };
  overlay.querySelector('input[type="search"]').oninput = event => { query = event.target.value.trim().toLowerCase(); page = 0; render(); };
  overlay.querySelector('[data-action="priority"]').onclick = () => {
    if (busy) return;
    selected.clear(); (rows || []).filter(row => row.cleanable && row.level === 'priority').forEach(row => selected.add(row.name));
    resetConfirmation(); render();
  };
  overlay.addEventListener('click', event => {
    const button = event.target.closest('[data-page]');
    if (button) { page += Number(button.dataset.page); render(); }
  });
  overlay.addEventListener('change', event => {
    if (!event.target.matches('input[data-index]') || busy) return;
    const row = rows[Number(event.target.dataset.index)];
    if (event.target.checked) selected.add(row.name); else selected.delete(row.name);
    const focusedIndex = event.target.dataset.index;
    resetConfirmation(); render();
    overlay.querySelector(`input[data-index="${focusedIndex}"]`)?.focus();
  });
  deleteButton.onclick = async () => {
    const chosen = selectedRows();
    if (!chosen.length || busy) return;
    const signature = JSON.stringify(chosen.map(row => [row.name, row.revision]));
    if (confirmed !== signature) {
      confirmed = signature;
      feedback.textContent = `确认删除 ${chosen.length} 项，预计释放 ${formatStorageBytes(chosen.reduce((sum, row) => sum + row.disk_size, 0))}。` + [...new Set(chosen.map(row => row.impact))].join(' ') + ' 删除后无法撤销。';
      deleteButton.textContent = '确认清理所选项目'; return;
    }
    busy = true; render();
    try {
      const result = await fetchStorageJson('/api/storage/cleanup', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({type: 'temp_files', items: chosen.map(row => ({name: row.name, revision: row.revision}))})
      });
      if (!result.ok) throw new Error(result.message || '清理失败，请关闭明细并刷新后重试');
      close(); refreshStorageAfterCleanup(result.message);
    } catch (error) { feedback.textContent = error.message || '清理失败，请刷新后重试'; }
    finally { busy = false; confirmed = ''; deleteButton.textContent = '清理所选项目'; render(); }
  };
  overlay.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !busy) { event.preventDefault(); close(); }
    if (event.key === 'Tab') {
      const controls = [...overlay.querySelectorAll('button:not(:disabled),input:not(:disabled)')];
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
  });
  document.body.appendChild(overlay);
  if (!Array.isArray(rows)) {
    feedback.textContent = '服务尚未提供细项，请关闭并刷新储存管理后重试。';
    overlay.querySelector('[data-action="priority"]').disabled = true;
  }
  render(); overlay.querySelector('button')?.focus();
}

function storageFileActions(category, file) {
  if (!file.revealable && !file.previewable) return '';
  const name = escapeHtml(file.name.split('/').pop());
  return `<span class="storage-file-actions" data-category="${escapeHtml(category)}" data-file-id="${escapeHtml(file.id)}"
      data-revision="${escapeHtml(file.revision)}" data-file-name="${name}">
    ${file.previewable ? `<button type="button" data-inspect="preview" aria-label="预览 · ${name}" onclick="inspectStorageFile(event)">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg>预览</button>` : ''}
    ${file.revealable ? `<button type="button" data-inspect="reveal" aria-label="打开所在目录 · ${name}" onclick="inspectStorageFile(event)">
      <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 7V5a1 1 0 0 1 1-1h6l2 2h9a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7Zm0 2h20"/></svg>打开所在目录</button>` : ''}
    <span role="alert"></span>
  </span>`;
}

function inspectStorageFile(event) {
  event.preventDefault();
  event.stopPropagation();
  const trigger = event.currentTarget;
  const group = trigger.closest('.storage-file-actions');
  const {category, fileId: id, revision, fileName: name} = group.dataset;
  const file = {category, id, revision};
  const feedback = group.querySelector('[role=alert]');
  feedback.textContent = '';
  const folder = group.querySelector('[data-inspect=reveal]');
  async function reveal() {
    if (folder.disabled) return;
    folder.disabled = true;
    try {
      await fetchStorageJson('/api/storage/reveal', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(file)
      });
    } catch (error) {
      feedback.textContent = error.message || '无法打开所在目录，请刷新后重试。';
    } finally {
      folder.disabled = false;
    }
  }
  if (trigger === folder) return reveal();
  if (!window.ApexAttachmentPreview) {
    feedback.textContent = '预览组件未加载，请刷新页面或打开所在目录。';
    return;
  }
  ApexAttachmentPreview.open({url: '/api/storage/preview?' + new URLSearchParams(file),
    name, trigger, reveal: folder ? reveal : null});
}

function showStorageFileDetails(raw, opener = document.activeElement) {
  const item = storageDataCache?.items?.find(entry => entry.raw === raw);
  if (!item) return;
  if (document.getElementById('storage-file-details')) return;
  const managed = item.manual_files || item.kind === 'rebuildable';
  const overlay = document.createElement('div');
  overlay.id = 'storage-file-details';
  overlay.className = 'storage-export-overlay';
  overlay.innerHTML = `<section role="dialog" aria-modal="true" aria-labelledby="storage-detail-title" class="storage-export-dialog storage-details">
    <div class="storage-export-head"><strong id="storage-detail-title">${escapeHtml(item.name)} · ${escapeHtml(item.size_fmt)}</strong>
      <button type="button" id="storage-detail-close" class="btn-icon" aria-label="关闭明细"><i class="apex-close-icon" aria-hidden="true"></i></button></div>
    <div class="storage-managed"></div>
  </section>`;
  let busy = false;
  const close = () => {
    if (busy) return;
    overlay.remove();
    opener?.focus({preventScroll: true});
  };
  overlay.querySelector('#storage-detail-close').onclick = close;
  overlay.addEventListener('keydown', event => {
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(); }
    if (event.key === 'Tab') {
      const controls = [...overlay.querySelectorAll('button:enabled,input:enabled')].filter(node => node.getClientRects().length);
      const first = controls[0], last = controls[controls.length - 1];
      if (document.activeElement === (event.shiftKey ? first : last)) {
        event.preventDefault(); (event.shiftKey ? last : first).focus();
      }
    }
  });
  const host = overlay.querySelector('.storage-managed');
  if (managed) {
    document.body.appendChild(overlay);
    overlay.querySelector('#storage-detail-close').focus();
    return manageStorageFiles(host, item, close, value => { busy = value; });
  }
  const review = raw === 'review_artifacts' && item.kind !== 'system';
  const files = item.files || [];
  const remote = item.file_pages && !files.length;
  const breakdown = item.breakdown || [];
  const remainder = (item.size || 0) - breakdown.reduce((n, row) => n + row.size, 0);
  const sources = breakdown.map(row => `<span>${escapeHtml(row.name)} · ${row.count} 个 <b>${formatStorageBytes(row.size)}</b></span>`);
  if (sources.length && remainder > 0) sources.push(`<span>其余文件 <b>${formatStorageBytes(remainder)}</b></span>`);
  host.outerHTML = `
    <p>${escapeHtml(item.desc)}${review ? '' : '。仅供查看。'}</p>
    ${sources.length ? `<div class="storage-sources">${sources.join('')}</div>` : ''}
    ${remote ? `<form class="storage-export-toolbar"><input type="search" placeholder="输入文件名或路径" aria-label="搜索文件名或路径" maxlength="256">
      <button class="storage-action-btn" type="submit">搜索</button></form>` : ''}
    <div class="storage-export-list" data-files ${!remote && !files.length ? 'hidden' : ''}></div>
    <div class="storage-export-toolbar">
      <span id="storage-detail-feedback" role="status"></span>
      ${remote || files.length > 50 ? `<button type="button" class="storage-action-btn" data-page="-1" disabled>上一页</button>
      <button type="button" class="storage-action-btn" data-page="1" disabled>下一页</button>` : ''}
      ${review ? '<button type="button" class="storage-action-btn" id="storage-detail-delete">删除所选截图</button>' : ''}
    </div>
  `;
  const list = overlay.querySelector('[data-files]');
  const feedback = overlay.querySelector('#storage-detail-feedback');
  const search = overlay.querySelector('input[type=search]');
  const deleteButton = overlay.querySelector('#storage-detail-delete');
  const pagination = overlay.querySelectorAll('[data-page]');
  let page = 1, term = '', loading = false;
  async function load(number) {
    if (loading || busy) return;
    loading = true;
    pagination.forEach(button => { button.disabled = true; });
    let rows = files.slice((number - 1) * 50, number * 50);
    let count = files.length, pages = Math.max(1, Math.ceil(count / 50)), size = item.size;
    if (remote) {
      feedback.textContent = '正在查找文件…';
      const submit = overlay.querySelector('button[type=submit]');
      submit.disabled = true;
      try {
        const params = new URLSearchParams({category: raw, q: term, page: String(number)});
        const data = await fetchStorageJson('/api/storage/files?' + params);
        if (!overlay.isConnected) return;
        ({files: rows, count, pages, page: number, size} = data);
      } catch (error) {
        feedback.textContent = error.message || '暂时无法读取文件，请重新搜索。';
        list.replaceChildren();
        return;
      } finally { submit.disabled = loading = false; }
    }
    page = number;
    list.innerHTML = rows.map((file, index) => `<div class="storage-detail-row"><label>
      ${review && file.cleanable ? `<input type="checkbox" data-index="${index}" aria-label="选择 ${escapeHtml(file.name)}">` : ''}
      <span>${escapeHtml(file.name)}</span><b>${escapeHtml(file.size_fmt)}</b></label>${storageFileActions(raw, file)}</div>`).join('') || '没有匹配文件';
    list.scrollTop = 0;
    if (remote || pages > 1) {
      feedback.textContent = `${count} 个文件 · ${formatStorageBytes(size)} · 第 ${page} / ${pages} 页`;
      pagination.forEach(button => { button.disabled = button.dataset.page === '1' ? page === pages : page === 1; });
    }
    loading = false;
  }
  pagination.forEach(button => { button.onclick = () => load(page + Number(button.dataset.page)); });
  if (search) {
    search.form.onsubmit = event => { event.preventDefault(); if (!loading) { term = search.value.trim(); load(1); } };
  }
  let confirmedSelection = '';
  overlay.addEventListener('change', () => {
    if (deleteButton) { confirmedSelection = ''; feedback.textContent = ''; deleteButton.textContent = '删除所选截图'; }
  });
  if (deleteButton) deleteButton.onclick = async () => {
    const paths = [...list.querySelectorAll('input:checked')].map(input => files[Number(input.dataset.index)].name);
    if (!paths.length) { feedback.textContent = '请先选择截图'; return; }
    const selection = JSON.stringify(paths);
    if (confirmedSelection !== selection) {
      confirmedSelection = selection;
      feedback.textContent = `已选 ${paths.length} 张。删除后无法恢复这些验收截图，不影响业务材料和应用运行。`;
      deleteButton.textContent = '确认删除所选截图';
      return;
    }
    busy = deleteButton.disabled = true;
    try {
      const result = await fetchStorageJson('/api/storage/cleanup', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({type: 'review_artifact_files', paths})
      });
      if (!result.ok) throw new Error(result.message || '清理失败');
      busy = false;
      close(); refreshStorageAfterCleanup(result.message);
    } catch (error) { feedback.textContent = error.message || '清理失败，请刷新后重试'; }
    finally { busy = deleteButton.disabled = false; }
  };
  document.body.appendChild(overlay);
  if (remote || files.length) load(1);
  overlay.querySelector('#storage-detail-close').focus();
}

// A selection belongs to the preview that produced its revisions. Never carry
// hidden selections across filters, refreshes or an unsuccessful deletion.
async function manageStorageFiles(host, item, close, setBusy) {
  const category = item.raw;
  const rebuild = item.kind === 'rebuildable';
  const backup = ['private_backups', 'maintenance_backups'].includes(category);
  const find = selector => host.querySelector(selector);
  const retry = message => {
    host.innerHTML = `<p role="alert">${escapeHtml(message)}</p>
      <button type="button" class="storage-action-btn">重新读取明细</button>`;
    find('button').onclick = () => manageStorageFiles(host, item, close, setBusy);
    find('button').focus();
  };
  host.innerHTML = '<p role="status">正在读取明细…</p>';
  let preview;
  try {
    preview = await fetchStorageJson('/api/storage/files?' + new URLSearchParams({category, manage: 'true'}));
  } catch (error) {
    if (host.isConnected) retry(error.message);
    return;
  }
  if (!host.isConnected) return;
  if (preview.blocked_reason) {
    retry(preview.blocked_reason);
    return;
  }
  const files = preview.files || [];
  const sources = new Map();
  if (category === 'private_backups') {
    for (const file of files) sources.set(file.group, (sources.get(file.group) || 0) + file.size);
  }
  const warning = rebuild ? preview.warning : backup
    ? '删除后无法再用所选备份恢复数据。请确认其他备份可用，或已不再需要这些历史版本。'
    : '所选文件将永久删除，关联记录可能无法再打开原文件。请确认已另存所需材料。';
  const day = row => {
    if (row.backup_time) return row.backup_time.slice(0, 10);
    const local = new Date(row.mtime * 1000);
    return [local.getFullYear(), String(local.getMonth() + 1).padStart(2, '0'), String(local.getDate()).padStart(2, '0')].join('-');
  };
  host.innerHTML = `
    <p data-note></p>
    <div class="storage-manual-filters">
      ${sources.size > 1 ? `<div class="storage-manual-groups" role="group" aria-label="按来源筛选">
        ${[...sources].sort((a,b) => b[1]-a[1]).map(([name, size]) =>
          `<button type="button" class="storage-tab" aria-pressed="false" data-group="${escapeHtml(name)}">${escapeHtml(name)} · ${formatStorageBytes(size)}</button>`).join('')}
      </div>` : ''}
      <input type="search" aria-label="搜索文件名或来源" placeholder="搜索文件名或来源">
      <label>起始日期<span><input type="date" aria-label="起始日期"><span aria-hidden="true">不限</span></span></label>
      <label>至<span><input type="date" aria-label="结束日期"><span aria-hidden="true">不限</span></span></label>
    </div>
    <div class="storage-export-toolbar">
      <button type="button" class="storage-action-btn" data-all>全选筛选结果</button>
      <span data-count></span>
      <button type="button" class="storage-action-btn" data-prev>上一页</button>
      <button type="button" class="storage-action-btn" data-next>下一页</button>
    </div>
    <div class="storage-export-list" data-files></div>
    <div class="storage-export-toolbar">
      <span role="status" data-summary></span>
      <button type="button" class="storage-action-btn" data-action="delete"></button>
      <button type="button" class="storage-action-btn" data-back>返回修改</button>
    </div>`;
  const list = find('[data-files]'), note = find('[data-note]'), filters = find('.storage-manual-filters');
  const [search, start, end] = filters.querySelectorAll('input');
  const all = find('[data-all]'), back = find('[data-back]'), action = find('[data-action=delete]');
  const prev = find('[data-prev]'), next = find('[data-next]');
  let matches = files, page = 0, reviewing = false;
  const selected = new Set();
  const total = rows => formatStorageBytes(rows.reduce((sum, row) => sum + row.size, 0));
  function update() {
    const chosen = rebuild ? files : [...selected];
    all.disabled = !matches.some(row => row.cleanable);
    all.textContent = selected.size && matches.every(row => !row.cleanable || selected.has(row)) ? '取消全选' : '全选筛选结果';
    action.disabled = !chosen.length || (rebuild && !preview.revision);
    find('[data-summary]').textContent = rebuild ? `当前占用 ${formatStorageBytes(preview.size)}` :
      `已选 ${chosen.length} 项 · ${total(chosen)}`;
  }
  function render() {
    const rows = reviewing && !rebuild ? matches.filter(row => selected.has(row)) : matches;
    const pages = Math.max(1, Math.ceil(rows.length / 50));
    filters.hidden = all.hidden = reviewing || rebuild;
    back.hidden = !reviewing;
    action.textContent = reviewing ? (rebuild ? '确认清理' : '确认永久删除') : (rebuild ? '清理前核对' : '核对所选');
    note.textContent = reviewing || rebuild ? warning :
      (backup ? '按备份日期筛选，日期不明时采用修改时间。数据库与配套日志一起管理。' : item.desc + '。按修改日期筛选。') + '更改筛选条件会清空勾选。';
    note.classList.toggle('storage-confirm-note', reviewing);
    prev.hidden = next.hidden = pages === 1;
    prev.disabled = page === 0;
    next.disabled = page + 1 >= pages;
    find('[data-count]').hidden = rebuild;
    find('[data-count]').textContent = `${rows.length} 项 · ${total(rows)}` + (pages > 1 ? ` · 第 ${page+1}/${pages} 页` : '');
    list.innerHTML = rows.slice(page * 50, page * 50 + 50).map((row, i) => {
      const time = row.backup_time ? '备份于 ' + row.backup_time :
        row.mtime ? '修改于 ' + day(row) + ' ' + new Date(row.mtime * 1000).toTimeString().slice(0, 5) : '';
      const subtitle = (backup || rebuild ? [row.group, row.reason, time, row.blocked_reason] :
        [time, row.blocked_reason]).filter(Boolean).join(' · ');
      return `<div class="storage-detail-row"><label>${!reviewing && row.cleanable && !rebuild ? `<input type="checkbox" data-row="${page * 50 + i}" ${selected.has(row) ? 'checked' : ''}>` : ''}
        <span>${escapeHtml(row.name)}<small>${escapeHtml(subtitle)}</small></span><b>${formatStorageBytes(row.size)}</b></label>${storageFileActions(category, row)}</div>`;
    }).join('') || '<p>没有匹配的文件</p>';
    list.scrollTop = 0;
    update();
  }
  let group = '';
  for (const button of filters.querySelectorAll('[data-group]')) {
    button.onclick = () => {
      group = group === button.dataset.group ? '' : button.dataset.group;
      for (const tab of filters.querySelectorAll('[data-group]')) {
        tab.setAttribute('aria-pressed', String(tab.dataset.group === group));
      }
      filterRows();
    };
  }
  filters.oninput = filterRows;
  function filterRows() {
    for (const input of [start, end]) input.nextElementSibling.hidden = !!input.value;
    selected.clear();
    const term = search.value.trim().toLowerCase();
    matches = files.filter(row => (!group || row.group === group) && (!term || [row.name, row.group, row.reason].join(' ').toLowerCase().includes(term)) &&
      (!start.value || day(row) >= start.value) && (!end.value || day(row) <= end.value));
    page = 0;
    render();
    if (start.value && end.value && end.value < start.value) note.textContent = '结束日期不能早于开始日期。';
  }
  list.onchange = event => {
    const row = matches[Number(event.target.dataset.row)];
    if (event.target.checked) selected.add(row);
    else selected.delete(row);
    update();
  };
  all.onclick = () => {
    const eligible = matches.filter(row => row.cleanable);
    if (eligible.length === selected.size) selected.clear();
    else eligible.forEach(row => selected.add(row));
    render();
  };
  prev.onclick = () => { page--; render(); };
  next.onclick = () => { page++; render(); };
  back.onclick = () => { reviewing = false; page = 0; render(); action.focus(); };
  action.onclick = async () => {
    if (!reviewing) {
      reviewing = true;
      page = 0;
      render();
      back.focus();
      return;
    }
    const body = rebuild ? {type: 'rebuildable', category, revision: preview.revision} :
      {type: 'manual_files', category, files: [...selected].map(({id, revision}) => ({id, revision}))};
    setBusy(true);
    host.innerHTML = '<p role="status">正在核对并清理…</p>';
    try {
      const result = await fetchStorageJson('/api/storage/cleanup', {
        method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
      });
      if (!result.ok) throw new Error(result.message || '未能完成清理。');
      setBusy(false);
      close();
      if (typeof showToast === 'function') showToast(result.message || '清理完成', 'success');
    } catch (error) {
      retry(error.message);
    } finally {
      setBusy(false);
      refreshStorageAfterCleanup();
    }
  };
  render();
}

function showHistoryBackupsModal() {
  fetchStorageJson('/api/storage/history-backups')
    .then(data => {
      renderHistoryBackupsModal(data.files || [], data);
    })
    .catch(error => showToast(`历史备份明细加载失败：${error.message || '请稍后再试'}`, 'error'));
}

function renderHistoryBackupsModal(files, data = {}) {
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'history-backups-overlay';

  const fileRows = files.map(f => {
    return `
      <div class="db-backup-item" data-path="${escapeHtml(f.path)}" style="display:grid;grid-template-columns:24px minmax(0,1fr) auto;gap:12px;padding:14px 16px;border-radius:10px;border:1px solid var(--border);margin-bottom:10px;background:var(--bg-soft)">
        <input type="checkbox" class="db-backup-checkbox" data-path="${escapeHtml(f.path)}" data-size="${Number(f.size) || 0}" data-revision="${escapeHtml(f.revision || '')}" aria-label="选择 ${escapeHtml(f.display_name || '历史数据库备份')}" style="width:18px;height:18px;cursor:pointer;accent-color:var(--kb-theme-ink);margin-top:3px">
        <div style="min-width:0">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:5px">
            <span style="font-size:14px;font-weight:800;color:var(--text)">${escapeHtml(f.display_name || f.backup_kind || '历史数据库备份')}</span>
          </div>
          <div style="font-size:13px;line-height:1.55;color:var(--text-muted);margin-bottom:4px">
            ${escapeHtml(backupTimeLabel(f))} · ${escapeHtml(f.file_type || 'SQLite 数据库')}
            ${f.article_count !== null && f.article_count !== undefined ? ` · <strong style="color:var(--text)">文章：</strong>${f.article_count} 篇` : ''}
            · <strong style="color:var(--text)">完整性：</strong>${escapeHtml(f.integrity || '未检查')}
          </div>
          <div style="font-size:13px;line-height:1.55;color:var(--text-muted)">
            ${f.backup_reason ? `<strong style="color:var(--text)">来源：</strong>${escapeHtml(f.backup_reason)}<br>` : ''}
            <strong style="color:var(--text)">保留建议：</strong>${escapeHtml(f.retention_note || f.cleanup_note || '删除后不影响当前知识库运行，但会少一个回滚快照。')}
          </div>
          <small class="backup-original-name">原始文件名 ${escapeHtml(f.name)}</small>
          ${storageFileActions('history_backups', f)}
        </div>
        <span style="font-size:13px;color:var(--text-muted);font-weight:800;white-space:nowrap">${escapeHtml(f.size_fmt || '')}</span>
      </div>`;
  }).join('');

  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:820px;width:96%;max-height:86vh;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,.35)" role="dialog" aria-modal="true" aria-label="历史备份">
      <div style="padding:20px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px">
        <div>
          <div style="font-size:16px;font-weight:800;color:var(--text)">选择要删除的历史备份文件</div>
          <div style="font-size:12px;color:var(--text-muted);margin-top:4px">只删除历史快照；当前运行库 legal_kb.db、文章正文、上传文件和页面功能都不会被删除。</div>
        </div>
        <button onclick="closeHistoryBackupsModal()" class="btn-icon" type="button" aria-label="关闭历史备份"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div style="padding:14px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap">
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;color:var(--text)">
          <input type="checkbox" id="selectAllDbBackups" onchange="toggleSelectAllDbBackups()" style="width:18px;height:18px;cursor:pointer;accent-color:var(--kb-theme-ink)">
          <span style="font-weight:700">全选备份</span>
        </label>
        <span id="selectedDbBackupCount" style="font-size:13px;color:var(--text-muted)">已选 0 个备份</span>
      </div>
      <div style="padding:12px 24px;background:rgba(183,121,31,.08);border-bottom:1px solid var(--border);font-size:13px;color:var(--text);line-height:1.6">
        当前历史备份合计 ${escapeHtml(data.total_size_fmt || '0 B')}。建议至少保留最新一个备份，除非你确定近期不需要回滚。
      </div>
      <div style="flex:1;overflow-y:auto;padding:16px 20px;min-height:220px;max-height:460px">
        ${files.length > 0 ? fileRows : '<div style="padding:40px;text-align:center;color:var(--text-muted);font-size:14px">暂无历史备份文件</div>'}
      </div>
      <div style="padding:16px 24px;border-top:1px solid var(--border);display:flex;gap:12px">
        <button id="cleanSelectedDbBackupsBtn" onclick="cleanSelectedHistoryBackups()" style="flex:1;padding:12px 20px;border-radius:10px;border:none;background:var(--kb-theme-primary);color:white;cursor:pointer;font-size:14px;font-weight:800;transition:opacity .2s">删除所选备份</button>
        <button onclick="closeHistoryBackupsModal()" style="flex:1;padding:12px 20px;border-radius:10px;border:1px solid var(--border);background:transparent;color:var(--text);cursor:pointer;font-size:14px;font-weight:700">取消</button>
      </div>
    </div>`;

  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.74);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);

  document.querySelectorAll('.db-backup-checkbox').forEach(cb => {
    cb.addEventListener('change', updateSelectedDbBackupCount);
  });
  updateSelectedDbBackupCount();
}

function closeHistoryBackupsModal() {
  const overlay = document.getElementById('history-backups-overlay');
  if (overlay) overlay.remove();
}

function toggleSelectAllDbBackups() {
  const checked = document.getElementById('selectAllDbBackups').checked;
  document.querySelectorAll('.db-backup-checkbox').forEach(cb => cb.checked = checked);
  updateSelectedDbBackupCount();
}

function updateSelectedDbBackupCount() {
  const selected = Array.from(document.querySelectorAll('.db-backup-checkbox:checked'));
  const checked = selected.length;
  const total = document.querySelectorAll('.db-backup-checkbox').length;
  const selectedBytes = selected.reduce((sum, checkbox) => sum + (Number(checkbox.dataset.size) || 0), 0);
  const label = document.getElementById('selectedDbBackupCount');
  if (label) label.textContent = checked > 0
    ? `已选 ${checked} / ${total} 个 · 可释放 ${formatStorageBytes(selectedBytes)}`
    : `已选 0 / ${total} 个备份`;
  const btn = document.getElementById('cleanSelectedDbBackupsBtn');
  if (btn) {
    btn.textContent = checked > 0 ? `删除所选备份 · 释放 ${formatStorageBytes(selectedBytes)}` : '删除所选备份';
    btn.disabled = checked === 0;
    btn.style.opacity = checked > 0 ? '1' : '0.5';
  }
}

function cleanSelectedHistoryBackups() {
  const files = [...document.querySelectorAll('.db-backup-checkbox:checked')]
    .map(input => ({category: 'rollback', path: input.dataset.path, revision: input.dataset.revision,
      size: Number(input.dataset.size), display_name: input.getAttribute('aria-label')?.replace('选择 ', '')}));
  if (files.length) showBackupDeletionDialog(files, result => {
    closeHistoryBackupsModal();
    refreshStorageAfterCleanup(result);
  });
}

// 上传文件选择弹窗
let uploadFilesCache = [];

function showUploadFilesModal() {
  closeUploadFilesModal();
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'upload-files-overlay';
  overlay.innerHTML = `<div class="storage-submodal storage-submodal-loading"><span class="storage-spinner"></span><strong>正在读取上传文件</strong><span>会同时检查文章关联，避免误删仍在使用的原件。</span></div>`;
  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.7);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);
  fetchStorageJson('/api/storage/uploads')
    .then(data => {
      if (!overlay.isConnected) return;
      uploadFilesCache = data.files || [];
      renderUploadFilesModal(uploadFilesCache);
    })
    .catch(error => {
      const current = document.getElementById('upload-files-overlay');
      if (current === overlay) current.innerHTML = `<div class="storage-submodal storage-submodal-error"><strong>上传文件读取失败</strong><span>${escapeHtml(error.message || '请稍后重试')}</span><div><button type="button" class="btn-secondary" onclick="closeUploadFilesModal()">关闭</button><button type="button" class="btn-primary" onclick="showUploadFilesModal()">重新加载</button></div></div>`;
    });
}

function renderUploadFilesModal(files) {
  closeUploadFilesModal();
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'upload-files-overlay';

  const fileRows = files.map(f => {
    const displayName = escapeHtml(f.name);
    const folderMatch = String(f.name || '').match(/^(.*\/)([^/]+)$/);
    const folderPart = folderMatch ? escapeHtml(folderMatch[1]) : '';
    const namePart = folderMatch ? escapeHtml(folderMatch[2]) : displayName;
    const folderChip = folderPart
      ? `<span style="flex-shrink:0;font-size:11px;color:var(--kb-theme-ink);background:rgba(var(--kb-theme-rgb), .08);padding:2px 8px;border-radius:999px" title="${folderPart}">${folderPart.length > 24 ? folderPart.slice(0, 22) + '…' : folderPart}</span>`
      : '';
    const linkedCount = Number(f.article_count) || 0;
    const linkedBadge = linkedCount
      ? `<span class="upload-linked-badge" title="${escapeHtml((f.article_titles || []).join('、'))}">已关联 ${linkedCount} 篇文章</span>`
      : '<span class="upload-unlinked-badge">未关联</span>';
    const ambiguousBadge = f.association_ambiguous ? '<span class="upload-ambiguous-badge">重名待确认</span>' : '';
    return `
    <div class="upload-file-item" data-path="${escapeHtml(f.path)}" data-name="${displayName.toLowerCase()}" style="display:flex;align-items:center;gap:12px;padding:11px 14px;border-radius:10px;cursor:pointer;transition:background .2s" onclick="if(!event.target.closest('input,.storage-file-actions')) this.querySelector('.file-checkbox').click()" onmouseover="this.style.background='rgba(var(--kb-theme-rgb), .06)'" onmouseout="this.style.background='transparent'">
      <input type="checkbox" class="file-checkbox" data-path="${escapeHtml(f.path)}" style="width:18px;height:18px;cursor:pointer;accent-color:var(--kb-theme-ink);flex-shrink:0">
      <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:13px" title="${displayName}">${namePart}</span>
      ${folderChip}
      ${linkedBadge}${ambiguousBadge}
      ${storageFileActions('uploads', f)}
      <span style="font-size:12px;color:var(--text-muted);flex-shrink:0;margin-left:8px">${escapeHtml(f.size_fmt)}</span>
    </div>`;
  }).join('');

  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:580px;width:95%;max-height:80vh;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,.3)">
      <div style="padding:20px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center">
        <div>
          <div style="font-size:16px;font-weight:600;color:var(--text)">选择要删除的文章原件</div>
          <div style="font-size:12px;color:var(--text-muted);margin-top:2px">删除后会解除原件关联，文章正文保留。请先确认已另存所需原件。</div>
        </div>
        <button onclick="closeUploadFilesModal()" class="btn-icon" type="button" aria-label="关闭上传文件列表"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div style="padding:14px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center">
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;color:var(--text)">
          <input type="checkbox" id="selectAllUploads" onchange="toggleSelectAllUploads()" style="width:18px;height:18px;cursor:pointer;accent-color:var(--kb-theme-ink)">
          <span style="font-weight:500">全选可见文件</span>
        </label>
        <span id="selectedCount" style="font-size:13px;color:var(--text-muted)">已选 0 个文件</span>
      </div>
      <div class="upload-files-toolbar">
        <label class="storage-search"><span>⌕</span><input type="search" placeholder="搜索文件名或文件夹" oninput="filterUploadFiles(this.value)" aria-label="搜索上传文件"></label>
        <span class="upload-files-hint">${files.length} 个文件 · 删除前请留意“已关联”标记</span>
      </div>
      <div id="uploadFilesList" style="flex:1;overflow-y:auto;padding:12px 16px;min-height:200px;max-height:400px">
        ${files.length > 0 ? fileRows : '<div style="padding:40px;text-align:center;color:var(--text-muted);font-size:14px">暂无上传文件</div>'}
      </div>
      <div style="padding:16px 24px;border-top:1px solid var(--border);display:flex;gap:12px">
        <button id="cleanSelectedBtn" onclick="cleanSelectedUploads()" style="flex:1;padding:12px 20px;border-radius:10px;border:none;background:var(--kb-theme-primary);color:white;cursor:pointer;font-size:14px;font-weight:600;transition:opacity .2s">删除所选</button>
        <button id="cleanAllUploadsBtn" onclick="cleanAllUploads()" style="flex:1;padding:12px 20px;border-radius:10px;border:2px solid #c0392b;background:transparent;color:#c0392b;cursor:pointer;font-size:14px;font-weight:600;transition:all .2s">删除全部原件</button>
      </div>
    </div>`;

  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.7);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);

  // 绑定复选框事件
  overlay.querySelectorAll('.file-checkbox').forEach(cb => {
    cb.addEventListener('change', updateSelectedCount);
  });

  updateSelectedCount();
}

function closeUploadFilesModal() {
  const overlay = document.getElementById('upload-files-overlay');
  if (overlay) overlay.remove();
}

function toggleSelectAllUploads() {
  const checked = document.getElementById('selectAllUploads').checked;
  document.querySelectorAll('#uploadFilesList .upload-file-item').forEach(row => {
    if (!row.hidden && row.style.display !== 'none') row.querySelector('.file-checkbox').checked = checked;
  });
  updateSelectedCount();
}

function filterUploadFiles(value) {
  const query = String(value || '').trim().toLowerCase();
  document.querySelectorAll('#uploadFilesList .upload-file-item').forEach(row => {
    row.style.display = !query || String(row.dataset.name || '').includes(query) ? 'flex' : 'none';
  });
  updateSelectedCount();
}

function updateSelectedCount() {
  const visible = [...document.querySelectorAll('#uploadFilesList .upload-file-item')].filter(row => row.style.display !== 'none');
  const selectAll = document.getElementById('selectAllUploads');
  selectAll.checked = !!visible.length && visible.every(row => row.querySelector('input').checked);
  selectAll.indeterminate = !selectAll.checked && visible.some(row => row.querySelector('input').checked);
  const selected = Array.from(document.querySelectorAll('#uploadFilesList .file-checkbox:checked'));
  const checked = selected.length;
  const total = uploadFilesCache.length;
  document.getElementById('cleanAllUploadsBtn').hidden = !total || visible.length !== total;
  const hiddenCount = selected.filter(cb => cb.closest('.upload-file-item').style.display === 'none').length;
  const selectedFiles = selected.map(cb => uploadFilesCache.find(file => file.path === cb.dataset.path)).filter(Boolean);
  const bytes = selectedFiles.reduce((sum, file) => sum + (Number(file.size) || 0), 0);
  const linked = selectedFiles.filter(file => Number(file.article_count) > 0).length;
  const label = document.getElementById('selectedCount');
  if (label) label.textContent = checked
    ? `已选 ${checked} / ${total} 个${hiddenCount ? `（筛选外 ${hiddenCount} 个）` : ''} · 约 ${formatStorageBytes(bytes)}${linked ? ` · ${linked} 个有关联` : ''}`
    : `已选 0 / ${total} 个文件`;
  const btn = document.getElementById('cleanSelectedBtn');
  if (btn) {
    btn.textContent = checked > 0 ? `删除所选 (${checked})` : '删除所选';
    btn.style.opacity = checked > 0 ? '1' : '0.5';
    btn.disabled = checked === 0 || checked > 200;
    if (checked > 200) btn.textContent = '每次最多选择 200 个';
  }
}

function cleanSelectedUploads() {
  const selected = [...document.querySelectorAll('#uploadFilesList .file-checkbox:checked')];
  const paths = new Set(selected.map(cb => cb.dataset.path));
  const hiddenCount = selected.filter(cb => cb.closest('.upload-file-item').style.display === 'none').length;
  return confirmArticleOriginalDeletion(uploadFilesCache.filter(file => paths.has(file.path)), false, hiddenCount);
}

function cleanAllUploads() {
  return confirmArticleOriginalDeletion(uploadFilesCache, true);
}

async function confirmArticleOriginalDeletion(selected, all, hiddenCount = 0) {
  if (!selected.length) return showToast('请先选择要删除的文件');
  const linked = selected.filter(file => Number(file.article_count) > 0).length;
  const bytes = selected.reduce((sum, file) => sum + (Number(file.size) || 0), 0);
  const revisions = Object.fromEntries(selected.map(file => [file.path, file.revision]));
  const title = all ? '删除全部文章原件？' : '删除所选文章原件？';
  const scope = hiddenCount ? `其中 ${hiddenCount} 个不在当前筛选结果中。` : '';
  const message = `将永久删除 ${selected.length} 个文件，约 ${formatStorageBytes(bytes)}。${scope}` +
    (linked ? `其中 ${linked} 个文件会解除原件关联。` : '') + '文章正文会保留，删除后无法再从文章下载这些原件。';
  if (!await confirmArticleTrashAction(title, message, '删除原件', true)) return;
  closeUploadFilesModal();
  return doClean(all ? 'uploads' : 'files', all ? {revisions} : {paths: Object.keys(revisions), revisions});
}

// 运行日志选择弹窗
let runtimeLogFilesCache = [];
let bridgeLogPathCache = '';

function showRuntimeLogsModal() {
  fetchStorageJson('/api/storage/logs')
    .then(data => {
      runtimeLogFilesCache = data.files || [];
      renderRuntimeLogsModal(data.files || [], data);
    })
    .catch(error => showToast(`运行日志明细加载失败：${error.message || '请稍后再试'}`, 'error'));
}

function renderRuntimeLogsModal(files, data = {}) {
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'runtime-logs-overlay';

  const fileRows = files.map(f => `
    <div class="runtime-log-item" data-path="${escapeHtml(f.path)}" style="display:grid;grid-template-columns:24px minmax(0,1fr) auto;gap:12px;padding:14px 16px;border-radius:10px;border:1px solid var(--border);margin-bottom:10px;background:rgba(248,250,252,.58)">
      <input type="checkbox" class="log-checkbox" data-path="${escapeHtml(f.path)}" ${f.cleanable ? '' : 'disabled'} style="width:18px;height:18px;cursor:${f.cleanable ? 'pointer' : 'not-allowed'};accent-color:var(--kb-theme-ink);margin-top:3px;flex-shrink:0">
      <div style="min-width:0">
        <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:5px">
          <span style="font-size:14px;font-weight:700;color:var(--text)">${escapeHtml(f.title || f.name)}</span>
          <span style="font-size:12px;color:var(--text-muted);font-family:ui-monospace,SFMono-Regular,Menlo,monospace">${escapeHtml(f.name)}</span>
          <span style="font-size:12px;font-weight:700;color:${f.cleanable ? '#b91c1c' : '#64748b'};background:${f.cleanable ? 'rgba(239,68,68,.1)' : 'rgba(100,116,139,.1)'};padding:2px 7px;border-radius:999px">${escapeHtml(f.action || (f.cleanable ? '清空内容' : '建议保留'))}</span>
        </div>
        <div style="font-size:13px;line-height:1.55;color:var(--text-muted);margin-bottom:4px">
          <strong style="color:var(--text)">用途：</strong>${escapeHtml(f.purpose || '记录运行过程和错误信息，用于排查问题。')}
        </div>
        <div style="font-size:13px;line-height:1.55;color:var(--text-muted)">
          <strong style="color:var(--text)">清理影响：</strong>${escapeHtml(f.cleanup_note || '只清空历史日志内容，不影响知识库数据。')}
        </div>
        ${storageFileActions('runtime_logs', f)}
        ${String(f.name || '').endsWith('bridge.log') ? `
          <button type="button" data-bridge-log-sections="1" onclick="showBridgeLogSectionsModal(event)" style="margin-top:10px;padding:8px 12px;border-radius:8px;border:1px solid var(--kb-theme-ink);background:rgba(var(--kb-theme-rgb), .06);color:var(--kb-theme-ink);cursor:pointer;font-size:13px;font-weight:700">
            细分清理 bridge.log
          </button>
        ` : ''}
      </div>
      <span style="font-size:13px;color:var(--text-muted);font-weight:700;white-space:nowrap">${escapeHtml(f.size_fmt || '')}</span>
    </div>`).join('');

  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:760px;width:95%;max-height:84vh;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,.3)">
      <div style="padding:20px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px">
        <div>
          <div style="font-size:16px;font-weight:700;color:var(--text)">选择要清空的运行日志</div>
          <div style="font-size:12px;color:var(--text-muted);margin-top:4px">只清空日志内容，不删除日志文件；不会影响文章、数据库、上传文件和页面功能。</div>
        </div>
        <button onclick="closeRuntimeLogsModal()" class="btn-icon" type="button" aria-label="关闭运行日志"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div style="padding:14px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap">
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;color:var(--text)">
          <input type="checkbox" id="selectAllLogs" onchange="toggleSelectAllRuntimeLogs()" style="width:18px;height:18px;cursor:pointer;accent-color:var(--kb-theme-ink)">
          <span style="font-weight:600">全选可清空日志</span>
        </label>
        <span id="selectedLogCount" style="font-size:13px;color:var(--text-muted)">已选 0 个日志</span>
      </div>
      <div style="padding:12px 24px;background:rgba(183,121,31,.08);border-bottom:1px solid var(--border);font-size:13px;color:var(--text);line-height:1.6">
        建议优先清空体积较大的 <strong>bridge.log</strong> 或 <strong>server.log</strong>。<strong>server.pid</strong> 是重启脚本使用的小文件，页面会展示用途，但不提供勾选清理。
      </div>
      <div id="runtimeLogsList" style="flex:1;overflow-y:auto;padding:16px 20px;min-height:220px;max-height:460px">
        ${files.length > 0 ? fileRows : '<div style="padding:40px;text-align:center;color:var(--text-muted);font-size:14px">暂无运行日志</div>'}
      </div>
      <div style="padding:16px 24px;border-top:1px solid var(--border);display:flex;gap:12px">
        <button id="cleanSelectedLogsBtn" onclick="cleanSelectedRuntimeLogs()" style="flex:1;padding:12px 20px;border-radius:10px;border:none;background:var(--kb-theme-primary);color:white;cursor:pointer;font-size:14px;font-weight:700;transition:opacity .2s">清空所选</button>
        <button onclick="cleanAllRuntimeLogs()" style="flex:1;padding:12px 20px;border-radius:10px;border:2px solid #c0392b;background:transparent;color:#c0392b;cursor:pointer;font-size:14px;font-weight:700;transition:all .2s">清空全部可清理日志</button>
      </div>
    </div>`;

  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.7);display:flex;align-items:center;justify-content:center;z-index:10000;animation:fadeIn .2s';
  document.body.appendChild(overlay);

  document.querySelectorAll('.log-checkbox').forEach(cb => {
    cb.addEventListener('change', updateSelectedLogCount);
  });
  updateSelectedLogCount();
}

function showBridgeLogSectionsModal(event) {
  if (event) {
    event.preventDefault();
    event.stopPropagation();
  }
  const bridgeFile = runtimeLogFilesCache.find(f => f.name === 'bridge.log') || null;
  bridgeLogPathCache = bridgeFile?.path || '';
  const query = bridgeFile && bridgeFile.path ? `?path=${encodeURIComponent(bridgeFile.path)}` : '';
  renderBridgeLogSectionsLoading(bridgeFile);
  fetchStorageJson(`/api/storage/logs/bridge${query}`)
    .then(data => renderBridgeLogSectionsModal(data))
    .catch(err => renderBridgeLogSectionsUnavailable(bridgeFile, err.message));
}

window.showBridgeLogSectionsModal = showBridgeLogSectionsModal;

document.addEventListener('click', function(e) {
  const btn = e.target && e.target.closest ? e.target.closest('[data-bridge-log-sections]') : null;
  if (!btn) return;
  showBridgeLogSectionsModal(e);
});

function renderBridgeLogSectionsLoading(bridgeFile) {
  closeBridgeLogSectionsModal();
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'bridge-log-sections-overlay';
  const sizeText = bridgeFile && bridgeFile.size_fmt ? bridgeFile.size_fmt : '较大';
  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:560px;width:92%;box-shadow:0 20px 60px rgba(0,0,0,.35);padding:30px 28px;text-align:center">
      <div style="width:48px;height:48px;margin:0 auto 18px;border-radius:50%;border:3px solid var(--border);border-top-color:var(--kb-theme-ink);animation:spin .8s linear infinite"></div>
      <div style="font-size:17px;font-weight:800;color:var(--text);margin-bottom:8px">正在分析 bridge.log…</div>
      <div style="font-size:13px;color:var(--text-muted);line-height:1.7">当前日志约 ${escapeHtml(sizeText)}，首次细分需要读取日志内容，请稍等片刻。</div>
      <style>@keyframes spin{to{transform:rotate(360deg)}}</style>
    </div>`;
  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.74);display:flex;align-items:center;justify-content:center;z-index:10001;animation:fadeIn .2s';
  document.body.appendChild(overlay);
}

function renderBridgeLogSectionsUnavailable(bridgeFile, message = '') {
  closeBridgeLogSectionsModal();
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'bridge-log-sections-overlay';
  const sizeText = bridgeFile && bridgeFile.size_fmt ? bridgeFile.size_fmt : '未知大小';
  const canClearWholeFile = !!(bridgeFile && bridgeFile.path && bridgeFile.size > 0);

  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:720px;width:94%;max-height:84vh;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,.35)">
      <div style="padding:20px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px">
        <div>
          <div style="font-size:16px;font-weight:800;color:var(--text)">细分清理 bridge.log</div>
          <div style="font-size:12px;color:var(--text-muted);margin-top:4px">当前 bridge.log 显示为 ${escapeHtml(sizeText)}。</div>
        </div>
        <button onclick="closeBridgeLogSectionsModal()" class="btn-icon" type="button" aria-label="关闭日志详情"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div style="padding:28px 28px 8px">
        <div style="border:1px solid rgba(183,121,31,.28);background:rgba(183,121,31,.08);border-radius:12px;padding:18px 20px;color:var(--text);line-height:1.7;font-size:14px">
          <div style="font-size:16px;font-weight:800;margin-bottom:8px;color:#7c2d12">细分接口还没有加载成功</div>
          <div>页面已经是新版，但当前后端服务还在使用旧接口，所以点进来会看不到分类内容；这不是日志已经清空。</div>
          ${message ? `<div style="margin-top:6px;color:#9a3412">接口返回：${escapeHtml(message)}</div>` : ''}
        </div>
        <div style="margin-top:16px;border:1px solid var(--border);border-radius:12px;padding:16px 18px;background:var(--bg-soft)">
          <div style="font-size:14px;font-weight:800;color:var(--text);margin-bottom:8px">你现在可以怎么做</div>
          <div style="font-size:13px;color:var(--text-muted);line-height:1.75">
            1. 双击“重启法律操作系统.command”，刷新后即可看到按用途拆分的桥接日志类别。<br>
            2. 如果只是想释放空间，也可以先清空整个 bridge.log；这不会影响文章、数据库、上传文件和页面功能。
          </div>
        </div>
      </div>
      <div style="padding:18px 24px 24px;display:flex;gap:12px">
        <button onclick="closeBridgeLogSectionsModal()" style="flex:1;padding:12px 20px;border-radius:10px;border:1px solid var(--border);background:transparent;color:var(--text);cursor:pointer;font-size:14px;font-weight:700">返回运行日志</button>
        <button onclick="cleanWholeBridgeLogFromFallback()" ${canClearWholeFile ? '' : 'disabled'} style="flex:1;padding:12px 20px;border-radius:10px;border:none;background:var(--kb-theme-primary);color:white;cursor:${canClearWholeFile ? 'pointer' : 'not-allowed'};font-size:14px;font-weight:800;opacity:${canClearWholeFile ? '1' : '.45'}">清空整个 bridge.log</button>
      </div>
    </div>`;

  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.74);display:flex;align-items:center;justify-content:center;z-index:10001;animation:fadeIn .2s';
  document.body.appendChild(overlay);
}

function renderBridgeLogSectionsModal(data) {
  closeBridgeLogSectionsModal();
  const sections = data.sections || [];
  const overlay = document.createElement('div');
  overlay.className = 'upload-files-overlay';
  overlay.id = 'bridge-log-sections-overlay';

  const rows = sections.map(s => {
    const canClean = s.cleanable && s.size > 0;
    return `
      <div class="bridge-log-section-item" style="display:grid;grid-template-columns:24px minmax(0,1fr) auto;gap:12px;padding:14px 16px;border-radius:10px;border:1px solid var(--border);margin-bottom:10px;background:${canClean ? 'rgba(248,250,252,.72)' : 'rgba(241,245,249,.58)'}">
        <input type="checkbox" class="bridge-section-checkbox" data-category="${escapeHtml(s.id)}" ${canClean ? '' : 'disabled'} style="width:18px;height:18px;cursor:${canClean ? 'pointer' : 'not-allowed'};accent-color:var(--kb-theme-ink);margin-top:3px">
        <div style="min-width:0">
          <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:5px">
            <span style="font-size:14px;font-weight:800;color:var(--text)">${escapeHtml(s.title)}</span>
            <span style="font-size:12px;font-weight:700;color:${canClean ? '#b91c1c' : '#64748b'};background:${canClean ? 'rgba(239,68,68,.1)' : 'rgba(100,116,139,.1)'};padding:2px 7px;border-radius:999px">${canClean ? '可选择清理' : '暂无内容'}</span>
            <span style="font-size:12px;color:var(--text-muted)">${s.count || 0} 段记录</span>
          </div>
          <div style="font-size:13px;line-height:1.55;color:var(--text-muted);margin-bottom:4px">
            <strong style="color:var(--text)">用途：</strong>${escapeHtml(s.purpose || '')}
          </div>
          <div style="font-size:13px;line-height:1.55;color:var(--text-muted);margin-bottom:${s.sample ? '6px' : '0'}">
            <strong style="color:var(--text)">清理影响：</strong>${escapeHtml(s.cleanup_note || '')}
          </div>
          ${s.sample ? `<div style="font-size:12px;line-height:1.45;color:var(--text-muted);background:rgba(148,163,184,.1);border-radius:8px;padding:8px 10px;overflow:hidden;text-overflow:ellipsis"><strong>示例：</strong>${escapeHtml(s.sample)}</div>` : ''}
        </div>
        <span style="font-size:13px;color:var(--text-muted);font-weight:800;white-space:nowrap">${escapeHtml(s.size_fmt || '0 B')}</span>
      </div>`;
  }).join('');

  overlay.innerHTML = `
    <div style="background:var(--bg-card);border-radius:16px;max-width:820px;width:96%;max-height:86vh;display:flex;flex-direction:column;box-shadow:0 20px 60px rgba(0,0,0,.35)">
      <div style="padding:20px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px">
        <div>
          <div style="font-size:16px;font-weight:800;color:var(--text)">细分清理 bridge.log</div>
          <div style="font-size:12px;color:var(--text-muted);margin-top:4px">按日志用途清理其中某几类记录，不会删除 bridge.log 文件本身。</div>
        </div>
        <button onclick="closeBridgeLogSectionsModal()" class="btn-icon" type="button" aria-label="关闭日志详情"><i class="apex-close-icon" aria-hidden="true"></i></button>
      </div>
      <div style="padding:14px 24px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap">
        <label style="display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px;color:var(--text)">
          <input type="checkbox" id="selectAllBridgeSections" onchange="toggleSelectAllBridgeSections()" style="width:18px;height:18px;cursor:pointer;accent-color:var(--kb-theme-ink)">
          <span style="font-weight:700">全选有内容的类别</span>
        </label>
        <span id="selectedBridgeSectionCount" style="font-size:13px;color:var(--text-muted)">已选 0 个类别</span>
      </div>
      <div style="padding:12px 24px;background:rgba(183,121,31,.08);border-bottom:1px solid var(--border);font-size:13px;color:var(--text);line-height:1.6">
        当前 bridge.log 共 ${escapeHtml(data.total_size_fmt || '0 B')}。如仍在排查 WorkBuddy 连接问题，建议保留最新的“Node 启动失败记录”；若只是释放空间，可以清理体积最大的类别。
      </div>
      <div style="flex:1;overflow-y:auto;padding:16px 20px;min-height:240px;max-height:480px">
        ${sections.length > 0 ? rows : '<div style="padding:40px;text-align:center;color:var(--text-muted);font-size:14px">暂无桥接日志</div>'}
      </div>
      <div style="padding:16px 24px;border-top:1px solid var(--border);display:flex;gap:12px">
        <button id="cleanSelectedBridgeSectionsBtn" onclick="cleanSelectedBridgeLogSections()" style="flex:1;padding:12px 20px;border-radius:10px;border:none;background:var(--kb-theme-primary);color:white;cursor:pointer;font-size:14px;font-weight:800;transition:opacity .2s">清理所选类别</button>
        <button onclick="closeBridgeLogSectionsModal()" style="flex:1;padding:12px 20px;border-radius:10px;border:1px solid var(--border);background:transparent;color:var(--text);cursor:pointer;font-size:14px;font-weight:700">返回运行日志</button>
      </div>
    </div>`;

  overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.74);display:flex;align-items:center;justify-content:center;z-index:10001;animation:fadeIn .2s';
  document.body.appendChild(overlay);

  document.querySelectorAll('.bridge-section-checkbox').forEach(cb => {
    cb.addEventListener('change', updateSelectedBridgeSectionCount);
  });
  updateSelectedBridgeSectionCount();
}

function closeBridgeLogSectionsModal() {
  const overlay = document.getElementById('bridge-log-sections-overlay');
  if (overlay) overlay.remove();
}

function toggleSelectAllBridgeSections() {
  const checked = document.getElementById('selectAllBridgeSections').checked;
  document.querySelectorAll('.bridge-section-checkbox:not(:disabled)').forEach(cb => cb.checked = checked);
  updateSelectedBridgeSectionCount();
}

function updateSelectedBridgeSectionCount() {
  const checked = document.querySelectorAll('.bridge-section-checkbox:checked').length;
  const total = document.querySelectorAll('.bridge-section-checkbox:not(:disabled)').length;
  const label = document.getElementById('selectedBridgeSectionCount');
  if (label) label.textContent = `已选 ${checked} / ${total} 个可清理类别`;
  const btn = document.getElementById('cleanSelectedBridgeSectionsBtn');
  if (btn) {
    btn.textContent = checked > 0 ? `清理所选类别 (${checked})` : '清理所选类别';
    btn.style.opacity = checked > 0 ? '1' : '0.5';
  }
}

async function cleanSelectedBridgeLogSections() {
  const categories = Array.from(document.querySelectorAll('.bridge-section-checkbox:checked')).map(cb => cb.dataset.category);
  if (categories.length === 0) return showToast('请先选择要清理的桥接日志类别');
  if (!await confirmArticleTrashAction('确认清理', `确定要清理选中的 ${categories.length} 个桥接日志类别吗？这只会移除 bridge.log 中对应类别的历史记录。`, '确认清理', true)) return;

  closeBridgeLogSectionsModal();
  closeRuntimeLogsModal();
  const body = document.getElementById('storage-modal-body');
  if (body) body.innerHTML = `
    <div style="padding:60px 24px;text-align:center">
      <div style="width:48px;height:48px;margin:0 auto 16px;border-radius:50%;border:3px solid var(--border);border-top-color:var(--kb-theme-ink);animation:spin .8s linear infinite"></div>
      <div style="font-size:14px;color:var(--text-muted)">正在清理桥接日志…</div>
    </div>
    <style>@keyframes spin{to{transform:rotate(360deg)}}</style>`;

  try {
    const result = await fetchStorageJson('/api/storage/cleanup', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({type: 'bridge_log_sections', categories, path: bridgeLogPathCache || undefined})
    });
    if (result.ok) {
      if (typeof showToast === 'function') showToast(result.message || '桥接日志已清理', 'success');
      refreshStorageAfterCleanup(result.message || '桥接日志已清理');
    } else if (body) {
      body.innerHTML = `<div class="storage-error">${escapeHtml(result.message || '清理失败')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">刷新状态</button></div>`;
    }
  } catch (e) {
    if (body) body.innerHTML = `<div class="storage-error">清理失败：${escapeHtml(e.message || '请稍后重试')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">刷新状态</button></div>`;
  }
}

async function cleanWholeBridgeLogFromFallback() {
  const bridgeFile = runtimeLogFilesCache.find(f => String(f.name || '').endsWith('bridge.log'));
  if (!bridgeFile || !bridgeFile.path) return showToast('没有找到 bridge.log 文件路径', 'warning');
  if (!await confirmArticleTrashAction('确认清理', '确定要清空整个 bridge.log 吗？这只会清空历史桥接日志，不影响知识库数据。', '确认清理', true)) return;

  closeBridgeLogSectionsModal();
  closeRuntimeLogsModal();
  const body = document.getElementById('storage-modal-body');
  if (body) body.innerHTML = `
    <div style="padding:60px 24px;text-align:center">
      <div style="width:48px;height:48px;margin:0 auto 16px;border-radius:50%;border:3px solid var(--border);border-top-color:var(--kb-theme-ink);animation:spin .8s linear infinite"></div>
      <div style="font-size:14px;color:var(--text-muted)">正在清空 bridge.log…</div>
    </div>
    <style>@keyframes spin{to{transform:rotate(360deg)}}</style>`;

  try {
    const result = await fetchStorageJson('/api/storage/cleanup', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({type: 'log_files', paths: [bridgeFile.path]})
    });
    if (result.ok) {
      if (typeof showToast === 'function') showToast(result.message || 'bridge.log 已清空', 'success');
      refreshStorageAfterCleanup(result.message || 'bridge.log 已清空');
    } else if (body) {
      body.innerHTML = `<div class="storage-error">${escapeHtml(result.message || result.detail || '服务器未能清空日志')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">刷新状态</button></div>`;
    }
  } catch (e) {
    if (body) body.innerHTML = `<div class="storage-error">清空失败：${escapeHtml(e.message || '请稍后重试')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">刷新状态</button></div>`;
  }
}

function closeRuntimeLogsModal() {
  const overlay = document.getElementById('runtime-logs-overlay');
  if (overlay) overlay.remove();
}

function toggleSelectAllRuntimeLogs() {
  const checked = document.getElementById('selectAllLogs').checked;
  document.querySelectorAll('.log-checkbox:not(:disabled)').forEach(cb => cb.checked = checked);
  updateSelectedLogCount();
}

function updateSelectedLogCount() {
  const checked = document.querySelectorAll('.log-checkbox:checked').length;
  const total = document.querySelectorAll('.log-checkbox:not(:disabled)').length;
  const label = document.getElementById('selectedLogCount');
  if (label) label.textContent = `已选 ${checked} / ${total} 个可清空日志`;
  const btn = document.getElementById('cleanSelectedLogsBtn');
  if (btn) {
    btn.textContent = checked > 0 ? `清空所选 (${checked})` : '清空所选';
    btn.style.opacity = checked > 0 ? '1' : '0.5';
  }
}

async function cleanSelectedRuntimeLogs() {
  const paths = Array.from(document.querySelectorAll('.log-checkbox:checked')).map(cb => cb.dataset.path);
  if (paths.length === 0) return showToast('请先选择要清空的日志');
  if (!await confirmArticleTrashAction('确认清理', `确定要清空选中的 ${paths.length} 个日志吗？这只会清空历史日志内容，不影响知识库数据。`, '确认清理', true)) return;

  closeRuntimeLogsModal();
  const body = document.getElementById('storage-modal-body');
  if (body) body.innerHTML = `
    <div style="padding:60px 24px;text-align:center">
      <div style="width:48px;height:48px;margin:0 auto 16px;border-radius:50%;border:3px solid var(--border);border-top-color:var(--kb-theme-ink);animation:spin .8s linear infinite"></div>
      <div style="font-size:14px;color:var(--text-muted)">正在清空日志…</div>
    </div>
    <style>@keyframes spin{to{transform:rotate(360deg)}}</style>`;

  try {
    const result = await fetchStorageJson('/api/storage/cleanup', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({type: 'log_files', paths: paths})
    });
    if (result.ok) {
      if (typeof showToast === 'function') showToast(result.message || '日志已清空', 'success');
      refreshStorageAfterCleanup(result.message || '日志已清空');
    } else if (body) {
      body.innerHTML = `<div class="storage-error">${escapeHtml(result.message || '清空失败')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">刷新状态</button></div>`;
    }
  } catch (e) {
    if (body) body.innerHTML = `<div class="storage-error">清空失败：${escapeHtml(e.message || '请稍后重试')}<button class="storage-retry-btn" type="button" onclick="openStorageModal()">刷新状态</button></div>`;
  }
}

async function cleanAllRuntimeLogs() {
  if (!await confirmArticleTrashAction('确认清理', '确定要清空全部可清理日志吗？这只会清空 *.log 历史内容，不会清理 server.pid，也不影响知识库数据。', '确认清理', true)) return;
  closeRuntimeLogsModal();
  doClean('runtime_logs');
}

// 清理确认弹窗入口（分发到对应处理函数）
function showCleanConfirm(type) {
  if (type === 'uploads') {
    showUploadFilesModal();
  } else if (type === 'runtime_logs') {
    showRuntimeLogsModal();
  } else if (type === 'history_backups') {
    showHistoryBackupsModal();
  } else {
    showDistCleanConfirm(type);
  }
}
