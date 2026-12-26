(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const categoryNames = { litigation: '诉讼 / 仲裁', non_litigation: '非诉', criminal: '刑事' };
  const stateNames = { confirmed: '已入卷', excluded: '不入卷', review: '待确认', suggested: '建议分类', learned: '已学习建议', ambiguous: '分类有歧义', unmatched: '待分类', template: '疑似空白模板', changed: '文件已变化', missing: '文件缺失' };
  const state = { caseId: Number(new URLSearchParams(location.search).get('case_id') || 0), data: null, busy: false, searchTimer: 0, modalAction: null, folder:'', fileQuery:'', selected:new Set(), visibleLimit:80, expanded:new Set() };
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
  const caseName = item => item.series_code && (!item.display_name || item.display_name===item.series_code || item.display_name.startsWith('新子案')) ? item.title.split('·').at(-1) : (item.display_name || item.title);
  const api = async (url, options = {}) => { const response = await fetch(url, {credentials:'same-origin', ...options}); const raw = await response.text(); let data; try { data = JSON.parse(raw); } catch (_) { data = {}; } if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `请求失败 (${response.status})`); return data; };
  const send = (url, method, body) => api(url, {method, headers:{'Content-Type':'application/json'}, body:JSON.stringify(body || {})});
  function toast(message) { const element = $('toast'); element.textContent = message; element.classList.add('show'); clearTimeout(toast.timer); toast.timer = setTimeout(() => element.classList.remove('show'), 4200); }
  function modal(title, body, confirmLabel, action) {
    $('modalTitle').textContent = title;
    $('modalBody').innerHTML = body;
    $('modalConfirm').textContent = confirmLabel;
    state.modalAction = action;
    $('modal').hidden = false;
    updateCasePicker();
    $('modalCancel').focus();
  }
  function closeModal() {
    $('modal').hidden = true;
    state.modalAction = null;
    updateCasePicker();
  }
  $('modalCancel').addEventListener('click', closeModal);
  $('modal').addEventListener('click', event => { if (event.target === $('modal')) closeModal(); });
  document.addEventListener('keydown', event => { if (event.key === 'Escape') { closeModal(); document.querySelectorAll('.material-options').forEach(el => el.remove()); } });
  $('modalConfirm').addEventListener('click', async () => {
    const action = state.modalAction;
    if (state.busy || !action) return;
    $('modalConfirm').disabled = true;
    setBusy(true);
    try {
      await action();
      closeModal();
    } catch (error) {
      toast(error.message);
    } finally {
      setBusy(false);
      $('modalConfirm').disabled = false;
    }
  });

  const casePicker = ApexCasePicker.attach({ input: $('caseSearch'), menu: $('caseResults'), value: state.caseId,
    onSelect: item => {
      if (state.busy || !$('modal').hidden) return;
      state.caseId = Number(item.id); state.folder = ''; state.selected.clear();
      state.data = null;
      state.expanded.clear();
      document.querySelectorAll('.material-options').forEach(element => element.remove());
      $('caseSearch').value = ApexCasePicker.caseName(item);
      $('caseLabel').textContent = $('caseSearch').value;
      $('categoryChoices').replaceChildren();
      $('summary').textContent = '';
      $('workspace').innerHTML = '<div class="empty-state" role="status">正在读取案件归档清单…</div>';
      history.replaceState(null, '', `?case_id=${state.caseId}`);
      parent.postMessage({type:'apex:case-archive-case-selected',version:1,caseId:state.caseId,caseTitle:item.title},location.origin);
      refresh(true);
    } });

  function updateCasePicker() {
    $('caseSearch').disabled = state.busy || !$('modal').hidden;
    if ($('caseSearch').disabled) casePicker.close();
  }
  function setBusy(busy) {
    state.busy = busy;
    updateCasePicker();
    $('scanButton').disabled = busy || !state.caseId;
    $('saveListButton').disabled = busy || !state.data?.bound;
    $('exportButton').disabled = busy || !state.data?.bound;
  }
  let refreshSequence = 0;
  async function refresh(scan = false) {
    if (!state.caseId) return;
    const sequence = ++refreshSequence, caseId = state.caseId;
    setBusy(true);
    try {
      const data = scan ? await send(`/api/case-archive/cases/${caseId}/scan`, 'POST') : await api(`/api/case-archive/cases/${caseId}`);
      if (sequence !== refreshSequence) return;
      state.data = data;
      $('caseSearch').value = state.data.case.display_name;
      casePicker.setValue(state.caseId);
      if (parent !== window) parent.postMessage({type:'apex:case-archive-case-selected',version:1,
        caseId:state.caseId,caseTitle:state.data.case.display_name},location.origin);
      render();
    } catch(error) {
      if (sequence !== refreshSequence) return;
      if (!state.data) $('workspace').innerHTML = '<div class="empty-state">读取归档清单失败，请点击“重新扫描”重试。</div>';
      toast(error.message);
    }
    finally { if (sequence === refreshSequence) setBusy(false); }
  }
  $('scanButton').addEventListener('click', () => refresh(true));

  function render() {
    const data = state.data;
    $('caseLabel').textContent = `${data.case.display_name} · ${data.case.case_type || '未标注案件类型'}`;
    $('categoryChoices').innerHTML = Object.entries(categoryNames).map(([code,name]) => `<button type="button" data-category="${code}" class="${data.category === code ? 'active' : ''}" aria-pressed="${data.category === code}">${name}</button>`).join('');
    if (!data.bound) {
      $('summary').textContent = '尚未连接案件文件夹';
      $('workspace').innerHTML = `<div class="empty-state"><strong>${esc(data.message || '请先绑定案件文件夹')}</strong><p>工作台直接读取案件管理中绑定的本地文件夹。</p><button class="button primary" id="goBind" type="button">前往案件管理绑定</button></div>`;
      $('goBind').onclick = () => {
        const caseId = state.caseId;
        if (parent !== window) parent.postMessage({type:'apex:open-case-manager',version:1,caseId},location.origin);
        else location.href = `/case-manager?case_id=${caseId}&tab=cases`;
      };
      return;
    }
    const confirmed = data.materials.filter(m => m.state === 'confirmed').length;
    const unresolved = data.materials.filter(m => !['confirmed','excluded'].includes(m.state)).length;
    $('summary').textContent = `${confirmed} 份入卷 · ${unresolved} 份待核对`;
    const browser = $('archiveFileBrowser');
    if (browser && Number(browser.dataset.caseId) === state.caseId) {
      $('checklistSlot').innerHTML = renderChecklist(data);
      $('exportsSlot').innerHTML = renderExports(data);
      $('savesSlot').innerHTML = renderSaves(data);
      $('materialsCount').textContent = `${data.materials.length} 份`;
      sendArchiveStatuses();
    } else {
      $('workspace').innerHTML = `<div id="checklistSlot">${renderChecklist(data)}</div><div class="right-column">${renderMaterials(data)}<div id="savesSlot">${renderSaves(data)}</div><div id="exportsSlot">${renderExports(data)}</div></div>`;
      $('archiveFileBrowser')?.addEventListener('load',sendArchiveStatuses);
    }
  }

  function renderChecklist(data) {
    const rows = data.checklist.map((item,index) => {
      const count = data.counts?.[item.code] || 0;
      const na = item.applicability === 'na';
      const generated = (data.category==='litigation' && item.code==='li_15') || (data.category==='non_litigation' && item.code==='no_7');
      const files = data.materials.filter(m=>m.state==='confirmed' && m.item_code===item.code).sort((a,b)=>(a.position||9999)-(b.position||9999)||a.path.localeCompare(b.path,'zh-CN'));
      const expanded = state.expanded.has(item.code);
      return `<div class="check-row ${na?'na':''}" data-code="${esc(item.code)}"><span class="number">${index+1}</span><div><button class="check-title" data-action="expand" aria-expanded="${expanded}" type="button">${files.length ? (expanded?'▾':'▸') : '·'} ${esc(item.name)}</button><small>${generated ? '生成案卷时自动编写' : na ? '不适用' : count ? `${count} 份已确认材料` : '待补或待核对'}</small>${expanded ? `<div class="check-files">${files.map(m=>`<div class="check-file-row"><button class="check-file-preview" type="button" data-action="preview" data-path="${esc(m.path)}" title="预览 ${esc(m.name)}">${esc(m.name)}</button><button class="check-file-remove" type="button" data-action="unassign" data-path="${esc(m.path)}" aria-label="将 ${esc(m.name)} 移出归档清单" title="移出归档清单">移出</button></div>`).join('') || '<small>此类暂无已入卷文件</small>'}</div>` : ''}</div><div class="check-actions"><span class="pill ${count||generated?'good':na?'':'alert'}">${generated?'自动生成':na?'不适用':count?'已齐':'待补'}</span>${generated?'':`<button class="button small" data-action="toggle-na" title="切换适用状态" type="button" aria-pressed="${na}">${na?'恢复':'不适用'}</button>`}</div></div>`;
    }).join('');
    return `<section class="panel"><div class="panel-head"><div><h2>归档清单</h2><p class="note">按律所样本排列；材料可逐案调整。</p></div><button class="button small" data-action="edit-checklist" type="button">编辑清单</button></div><div class="panel-body">${rows}</div></section>`;
  }
  function materialStatus(m) {
    const label = stateNames[m.state] || m.state;
    const details = [m.duplicate_of ? `与 ${m.duplicate_of} 内容重复` : '', m.aggregate ? '疑似已合并卷，需确认版本' : ''].filter(Boolean).join(' · ');
    return `<span class="pill ${m.state==='confirmed'?'good':['changed','missing','ambiguous'].includes(m.state)?'alert':''}">${esc(label)}</span>${details ? `<small>${esc(details)}</small>` : ''}`;
  }
  function sendArchiveStatuses() {
    const frame=$('archiveFileBrowser');
    if (!frame?.contentWindow || !state.data) return;
    const statuses=Object.fromEntries(state.data.materials.map(item=>[item.path,item.state]));
    const categories=(state.data.checklist||[]).filter(item=>item.applicability!=='na'&&!['办案小结','工作小结'].includes(item.name)).map(item=>({code:item.code,name:item.name}));
    frame.contentWindow.postMessage({type:'apex:archive-status',version:1,caseId:state.caseId,statuses,categories},location.origin);
  }
  function renderMaterials(data) {
    const title=encodeURIComponent(data.case.display_name||data.case.title||'案件');
    return `<section class="panel archive-materials"><div class="panel-head"><div><h2>案件材料</h2><p class="note">沿用案件文件的分栏浏览、搜索、多选与预览；选中后归档。</p></div><span class="pill" id="materialsCount">${data.materials.length} 份</span></div><iframe id="archiveFileBrowser" data-case-id="${state.caseId}" src="/case-files?case_id=${state.caseId}&title=${title}&archive_picker=1&ui=20260930b" title="案件文件分栏浏览与归档选择"></iframe></section>`;
  }
  addEventListener('message',event=>{
    const frame=$('archiveFileBrowser');
    if (event.origin!==location.origin || event.source!==frame?.contentWindow || Number(event.data?.caseId)!==state.caseId) return;
    if (event.data.type==='apex:archive-picker-ready') return sendArchiveStatuses();
    if (state.busy || !$('modal').hidden || !Array.isArray(event.data.paths)) return;
    const allowed=new Set((state.data?.materials||[]).filter(item=>item.state!=='confirmed').map(item=>item.path));
    state.selected=new Set(event.data.paths.filter(path=>typeof path==='string' && allowed.has(path)));
    if (event.data.type==='apex:archive-assign') {
      const valid=state.data.checklist.some(item=>item.code===event.data.itemCode&&item.applicability!=='na'&&!['办案小结','工作小结'].includes(item.name));
      if(!valid||!state.selected.size)return;
      const paths=[...state.selected];
      setBusy(true);
      send(`/api/case-archive/cases/${state.caseId}/materials/batch`,'PUT',{paths,item_code:event.data.itemCode})
        .then(data=>{state.data=data;state.selected.clear();render();$('archiveFileBrowser')?.contentWindow?.postMessage({type:'apex:archive-clear-selection',version:1,caseId:state.caseId});toast(`已归档 ${paths.length} 份材料`);})
        .catch(error=>toast(error.message)).finally(()=>setBusy(false));
    }
  });
  function renderExports(data) {
    const rows = (data.exports || []).map(entry => `<div class="export-row"><span>${esc(entry.created_at)}<small class="material-path">${esc(entry.relative_directory)}</small></span><span><a href="/api/case-archive/cases/${state.caseId}/exports/${entry.id}/pdf" download>PDF</a><a href="/api/case-archive/cases/${state.caseId}/exports/${entry.id}/catalog" download>卷内目录</a>${entry.summary_available?`<a href="/api/case-archive/cases/${state.caseId}/exports/${entry.id}/summary" download>办案小结</a>`:''}<a href="/api/case-archive/cases/${state.caseId}/exports/${entry.id}/manifest" download>清单</a></span></div>`).join('');
    return `<section class="panel"><div class="panel-head"><div><h2>导出历史</h2><p class="note">生成的电子案卷版本和记录保存在本地数据库。</p></div></div><div class="exports">${rows || '<p class="note">尚未导出电子案卷。</p>'}</div></section>`;
  }
  function renderSaves(data) {
    const rows=(data.saves||[]).map(entry=>`<div class="export-row"><span>${esc(entry.created_at)}<small class="material-path">${entry.material_count} 份已入卷材料 · ${esc(categoryNames[entry.category]||entry.category)}</small></span><a href="/api/case-archive/cases/${state.caseId}/saves/${entry.id}" download="archive-list-${entry.id}.json">下载清单</a></div>`).join('');
    return `<section class="panel"><div class="panel-head"><div><h2>归档清单保存记录</h2><p class="note">清单快照保存在本地数据库，可随时下载；保存不会生成电子案卷。</p></div></div><div class="exports">${rows||'<p class="note">尚未保存归档清单。</p>'}</div></section>`;
  }

  $('saveListButton').addEventListener('click',async()=>{
    if(!state.data?.bound||state.busy||!$('modal').hidden)return;
    setBusy(true);
    try{await send(`/api/case-archive/cases/${state.caseId}/saves`,'POST');await refresh();toast('归档清单已保存到本地数据库');}
    catch(error){toast(error.message)}finally{setBusy(false)}
  });

  $('categoryChoices').addEventListener('click', event => {
    const code = event.target.closest('[data-category]')?.dataset.category;
    if (state.busy || !$('modal').hidden || !code || !state.data || code === state.data.category) return;
    modal('切换案卷类型', '<p>将改用对应的默认清单。已有材料分类将回到待核对状态；原文件和既有导出版本不受影响。</p>', '切换', async () => {
      const template = await api(`/api/case-archive/templates/${code}`);
      state.data = await send(`/api/case-archive/cases/${state.caseId}/checklist`, 'PUT', {category:code,items:template.items}); render();
    });
  });
  $('workspace').addEventListener('click', async event => {
    const button = event.target.closest('[data-action]'); if (!button || state.busy || !$('modal').hidden) return;
    const action = button.dataset.action;
    if (action === 'edit-checklist') return editChecklist();
    if (action === 'expand') { const code=button.closest('[data-code]').dataset.code; state.expanded.has(code)?state.expanded.delete(code):state.expanded.add(code); return render(); }
    setBusy(true);
    try {
      if (action === 'toggle-na') { const code = button.closest('[data-code]').dataset.code; const items = state.data.checklist.map(i => i.code===code ? {...i,applicability:i.applicability==='na'?'review':'na'} : i); state.data = await send(`/api/case-archive/cases/${state.caseId}/checklist`,'PUT',{category:state.data.category,items}); return render(); }
      const path = button.closest('[data-path]')?.dataset.path;
      const material = state.data.materials.find(m => m.path === path);
      if (!material) return;
      if (action === 'preview') return await preview(material);
      if (action === 'unassign') { state.data = await send(`/api/case-archive/cases/${state.caseId}/materials`,'PUT',{path,state:'review'}); toast('已从归档清单移出，原文件仍保留在案件材料中'); return render(); }
      if (action === 'assign') return showAssignment(button,material);
      if (action === 'exclude') { state.data = await send(`/api/case-archive/cases/${state.caseId}/materials`,'PUT',{path,state:material.state==='excluded'?'review':'excluded'}); return render(); }
      if (action === 'up' || action === 'down') await reorder(material,action==='up'?-1:1);
    } catch(error) { toast(error.message); }
    finally { setBusy(false); }
  });
  async function preview(material) {
    const info=await send(`/api/case-manager/cases/${state.caseId}/local-files/preview`,'POST',{path:material.path});
    const content=info.preview_kind==='pdf' ? `<iframe class="preview-frame" src="${esc(info.url)}" title="${esc(material.name)}"></iframe>` : info.preview_kind==='image'||info.preview_kind==='html_url' ? `<img class="preview-image" src="${esc(info.url)}" alt="${esc(material.name)}">` : info.preview_kind==='thumbnail' ? `<img class="preview-image" src="${esc(info.data_url)}" alt="${esc(material.name)}">` : info.preview_kind==='html' ? `<div class="preview-text">${info.content || ''}</div>` : info.preview_kind==='text' ? `<pre class="preview-text">${esc(info.content)}</pre>` : '<p>此格式暂不支持内嵌预览，请在案件文件中打开。</p>';
    modal(material.name,content,'关闭',async()=>{});
  }
  function showAssignment(anchor, material) {
    const caseId = state.caseId;
    document.querySelectorAll('.material-options').forEach(el => el.remove());
    const popup = document.createElement('div'); popup.className = 'material-options';
    popup.innerHTML = state.data.checklist.filter(item=>item.applicability!=='na'&&!['办案小结','工作小结'].includes(item.name)).map(item => `<button type="button" data-code="${esc(item.code)}">${esc(item.name)}</button>`).join('');
    document.body.appendChild(popup);
    const rect = anchor.getBoundingClientRect(); popup.style.left = `${Math.min(rect.left,window.innerWidth-popup.offsetWidth-12)}px`; popup.style.top = `${Math.min(rect.bottom+4,window.innerHeight-popup.offsetHeight-12)}px`;
    popup.addEventListener('click', async event => {
      const code = event.target.closest('[data-code]')?.dataset.code;
      if (!code || state.busy || state.caseId !== caseId) return;
      popup.remove();
      setBusy(true);
      try {
        state.data = await send(`/api/case-archive/cases/${caseId}/materials`, 'PUT', {
          path: material.path, item_code: code, state: 'confirmed', position: material.position,
        });
        render();
      } catch (error) {
        toast(error.message);
      } finally {
        setBusy(false);
      }
    });
    const dismiss = event => { if (!popup.contains(event.target) && event.target !== anchor) { popup.remove(); document.removeEventListener('pointerdown',dismiss); } }; setTimeout(()=>document.addEventListener('pointerdown',dismiss),0);
  }
  async function reorder(material,direction) {
    const selected = state.data.materials.filter(m => m.state==='confirmed' && m.item_code===material.item_code).sort((a,b)=>(a.position||9999)-(b.position||9999)||a.path.localeCompare(b.path,'zh-CN'));
    const index = selected.findIndex(m=>m.path===material.path); const target=index+direction; if (target<0||target>=selected.length) return;
    [selected[index],selected[target]]=[selected[target],selected[index]];
    const all = state.data.materials.filter(m=>m.state==='confirmed'&&m.item_code!==material.item_code).sort((a,b)=>(a.position||9999)-(b.position||9999));
    state.data=await send(`/api/case-archive/cases/${state.caseId}/order`,'PUT',{paths:[...all,...selected].map(m=>m.path)}); render();
  }
  function editChecklist() {
    const items = state.data.checklist.map(item=>({...item}));
    const summaries = new Set(items.filter(item=>['办案小结','工作小结'].includes(item.name)));
    modal('编辑归档清单', `
      <p>拖动左侧手柄调整顺序。移除已分类项目后，相关材料须重新分类。</p>
      <div id="editRows" data-reorder-list></div>
      <button class="button small" id="addItem" type="button">添加项目</button>`, '保存清单', async()=>{
      state.data = await send(`/api/case-archive/cases/${state.caseId}/checklist`,'PUT',{category:state.data.category,items});
      render();
    });
    const list = $('editRows');
    function draw() {
      list.innerHTML = items.map((item,index)=>{
        const fixed = summaries.has(item);
        return `<div class="edit-item" data-index="${index}">
          ${items.length>1 ? `<button type="button" class="apex-reorder-grip" aria-label="拖动排序 · ${esc(item.name)}"></button>` : ''}
          <input class="row-input" value="${esc(item.name)}" aria-label="第 ${index+1} 项名称" ${fixed?'disabled':''}>
          ${fixed ? '' : '<button class="button small warning" data-edit="remove" type="button" aria-label="移除"><i class="apex-close-icon-sm" aria-hidden="true"></i></button>'}
        </div>`;
      }).join('');
    }
    list.oninput = event => {
      const row = event.target.closest('.edit-item');
      items[Number(row.dataset.index)].name = event.target.value;
      row.querySelector('.apex-reorder-grip')?.setAttribute('aria-label','拖动排序 · '+event.target.value);
    };
    list.addEventListener('apex:reorder', event => {
      const {from,to} = event.detail;
      items.splice(to,0,items.splice(from,1)[0]);
      draw();
      list.children[to].querySelector('.apex-reorder-grip').focus();
    });
    list.onclick = event => {
      const remove = event.target.closest('[data-edit="remove"]');
      if (!remove) return;
      const index = Number(remove.closest('.edit-item').dataset.index);
      items.splice(index,1);
      draw();
      ((list.children[index] || list.lastElementChild)?.querySelector('[data-edit="remove"]') || $('addItem')).focus();
    };
    $('addItem').onclick = () => {
      items.push({code:'custom_'+crypto.randomUUID().replace(/-/g,'').slice(0,14),name:'新项目',applicability:'review'});
      draw();
      list.lastElementChild.querySelector('input').select();
    };
    draw();
  }
  $('exportButton').addEventListener('click', () => {
    if (!state.data?.bound || state.busy || !$('modal').hidden) return;
    const confirmed = state.data.materials.filter(m=>m.state==='confirmed');
    const unresolved = state.data.materials.filter(m=>!['confirmed','excluded'].includes(m.state));
    const missing = state.data.checklist.filter(item=>item.applicability!=='na' && !['办案小结','工作小结'].includes(item.name) && !state.data.counts?.[item.code]);
    const warning = unresolved.length || missing.length ? `<p>仍有 ${unresolved.length} 份材料待核对、${missing.length} 个适用项目尚无已确认材料。它们不会自动入卷。</p>` : '';
    modal('生成电子案卷', `<p>本次将按已确认顺序合并 ${confirmed.length} 份材料，自动生成卷内目录${state.data.category==='criminal'?'':'和办案小结'}并连续编页。原文件不会更改。</p>${warning}`, '生成新版本', async()=>{const result=await send(`/api/case-archive/cases/${state.caseId}/exports`,'POST');toast(`已生成 ${result.pages} 页电子案卷`);await refresh();});
  });
  window.addEventListener('message', event => { if(event.origin===location.origin && event.data?.type==='apex:page-visibility' && event.data.visible===false) { $('caseResults').hidden=true; document.querySelectorAll('.material-options').forEach(el=>el.remove()); } });
  if (state.caseId) refresh(true);
})();
