
// 从会话恢复案件详情或系列案后，不能再用默认“案件列表”覆盖已上报的具体名称。
boot().catch(error => {
  window.apexShowStartupState?.(
    '案件工作台未能完成启动',
    error?.message || '请重试连接；如仍无法启动，可重建应用壳。',
    true,
  );
  markCaseManagerInteractive('startup-error');
}).finally(() => {
  if (state.seriesWorkspace) notifySeriesWorkspaceContext();
  else if (state.editing?.tab === 'cases' && state.editing?.item) {
    const item = state.editing.item;
    notifyCaseManagerContext(
      item.title || (state.editing.isNew ? '新建案件' : '当前案件'),
      currentCaseManagerPageLabel(),
      { id: item.id, title: item.title }
    );
  } else notifyCaseManagerContext(currentCaseManagerPageLabel());
});

// Online reading uses the same account and case-picker as the other court tabs.
function courtDownloadProgress(jobId = '') {
  const payload = { type: 'apex:open-court-downloads', version: 1, jobId };
  if (window.parent !== window) window.parent.postMessage(payload, location.origin);
  else window.open('/court-online-downloads' + (jobId ? '?job=' + encodeURIComponent(jobId) : ''), '_blank', 'noopener');
}
function renderCourtReadings(co, status) {
  const filters = [['','全部状态'],['11800006-2','待审查'],['11800006-3','已通过'],['11800006-5','已失效']].map(([value,label]) =>
    `<button class="btn" aria-pressed="${(co.readingStatus || '') === value}" onclick="courtReadingFilter('${value}')">${label}</button>`).join('');
  const cards = co.items.map((item, index) => `<article class="court-card" data-reading-index="${index}">
    ${courtCardSymbol('readings')}
    <header class="court-card-head">
      <div class="court-card-title"><strong title="${esc(item.case_number)}">${esc(item.case_number)}</strong>
        <span class="court-stage-badge ${item.can_download ? 'stage-archived' : item.status === '11800006-2' ? 'stage-pending' : 'stage-closed'}">${esc(item.status_label)}</span>
      </div>
    </header>
    <p class="court-card-body">阅卷有效期：${esc(item.valid_from || '尚未开放')} ${item.valid_until ? '至 '+esc(item.valid_until):''}</p>
    <div class="court-card-foot">
      <div class="court-card-meta"><span>${esc(item.court_name)}</span>${item.linked_case_id ? `<button class="court-meta-link" data-reading-action="open" title="已关联 · ${esc(item.linked_case_title || '案件')}">${courtIcon('link')}<span>已关联：${esc(item.linked_case_title || '案件')}</span></button>`:''}</div>
      <div class="court-card-actions">
        <button class="court-action" data-reading-action="detail">${courtIcon('detail')}申请详情</button>
        <button class="court-action" data-reading-action="link">${courtIcon('link')}${item.linked_case_id?'重新关联':'关联案件'}</button>
        ${item.can_download ? `<button class="court-action" data-reading-action="directory">${courtIcon('folder')}查看卷宗目录</button><button class="court-action emphasized" data-reading-action="download">${courtIcon('download')}一键打包开放卷宗</button>` : ''}
      </div>
    </div>
    <span class="court-foot-hint">${item.can_download ? '官网转换的 PDF 含水印' : '目前没有有效开放的卷宗'}</span>
  </article>`).join('');
  const content = $('content');
  content.innerHTML = `<div class="toolbar court-filter-toolbar">
      ${courtNavigation(co, status, courtCounts(co, status))}
      <div class="court-service-toolbar">
        ${courtSearchControls(co, '搜索案号或法院', true)}
        <div class="court-reading-filters">${filters}</div>
        <div class="court-tools">
          <button class="btn" title="登录官网" aria-label="登录官网" onclick="courtLogin()">${courtIcon('external')}<span>登录官网</span></button>
          <button class="btn" title="前往官网申请阅卷" aria-label="前往官网申请阅卷" onclick="courtReadingOfficial()">${courtIcon('memo')}<span>前往官网申请阅卷</span></button>
          <button class="btn" title="下载进度" aria-label="下载进度" onclick="courtDownloadProgress()">${courtIcon('download')}<span>下载进度</span></button>
          <button class="btn primary" title="刷新记录" aria-label="刷新记录" onclick="state.courtOnline.readingRefresh=true;loadCourtOnline()">${courtIcon('sync')}<span>刷新记录</span></button>
        </div>
      </div>
    </div>
    ${co.readingWarning ? `<p class="court-reading-warning" role="status">${esc(co.readingWarning)}</p>`:''}
    <div class="record-list court-online-list">${cards || courtEmpty(co.q || co.readingStatus ? '未找到符合筛选条件的阅卷申请' : '暂无阅卷申请记录，可前往官网办理申请。')}
      <div class="court-card-actions court-pagination"><button class="btn" ${co.page<=1?'disabled':''} onclick="courtReadingPage(-1)">上一页</button><span>第 ${esc(co.page)} 页</span><button class="btn" ${co.page*co.pageSize>=co.total?'disabled':''} onclick="courtReadingPage(1)">下一页</button></div>
    </div>`;
  bindCourtKindHoverMenus();
  content.querySelectorAll('[data-reading-index]').forEach(card => {
    const item = co.items[Number(card.dataset.readingIndex)];
    const id = Number(item.id);
    const linkedCaseId = Number(item.linked_case_id || 0);
    const actions = {
      open: () => openDetail('cases', linkedCaseId),
      detail: () => courtReadingDetail(id),
      link: () => courtLinkCase(id, linkedCaseId),
      directory: () => courtReadingDirectory(id),
      download: () => courtReadingDownload(id),
    };
    card.querySelectorAll('[data-reading-action]').forEach(button => {
      button.disabled = !Number.isSafeInteger(id) || id <= 0;
      button.addEventListener('click', actions[button.dataset.readingAction]);
    });
  });
}
function courtReadingFilter(value) { state.courtOnline.readingStatus=value; state.courtOnline.page=1; loadCourtOnline(); }
function courtReadingPage(delta) { state.courtOnline.page+=delta; loadCourtOnline(); }
function courtReadingModal(title, body) {
  $('courtReadingModal')?.remove();
  document.body.insertAdjacentHTML('beforeend', `<div id="courtReadingModal" class="court-link-modal show" role="dialog" aria-modal="true" aria-label="${esc(title)}"><section class="court-link-dialog court-case-detail-dialog"><div class="court-link-head"><strong>${esc(title)}</strong><button class="btn" onclick="closeCourtReadingModal()">关闭</button></div><div class="court-dialog-body" id="courtReadingModalBody">${body}</div></section></div>`);
  $('courtReadingModal').querySelector('button').focus();
}
function closeCourtReadingModal() { $('courtReadingModal')?.remove(); }
async function courtReadingDetail(id) {
  courtReadingModal('阅卷申请详情', '正在加载…');
  const body = $('courtReadingModalBody');
  try {
    const data = await api(`${CO_API}/readings/${id}/detail`);
    if (!body || $('courtReadingModalBody') !== body) return;
    body.innerHTML = `<h3>${esc(data.item.case_number)}</h3><p>${esc(data.item.court_name)}</p><p>申请目的：${esc(data.purpose || '—')}</p><p>申请查阅内容：${esc(data.requested_content || '—')}</p><p>审核意见：${esc(data.review_comment || '—')}</p><h4>申请材料</h4><p>以下文件为申请时提交的材料。</p>${data.materials.map(f=>`<p>PDF · ${esc(f.name)}</p>`).join('')}${data.materials.length ? '<button class="btn" data-reading-material-download>申请材料打包测试</button>':''}`;
    body.querySelector('[data-reading-material-download]')?.addEventListener('click', () => courtReadingDownload(id, 'application-test'));
  } catch(e) { if (body && $('courtReadingModalBody') === body) body.textContent=e.message; }
}
let courtReadingFiles = [];
let courtReadingFilePage = 0;
let courtReadingCategoryPage = 0;
let courtReadingCategories = [];
let courtReadingDirectoryId = 0;
async function courtReadingDirectory(id) {
  courtReadingModal('开放卷宗目录', '正在读取开放目录…');
  const body = $('courtReadingModalBody');
  try {
    const data = await api(`${CO_API}/readings/${id}/directory`);
    if (!body || $('courtReadingModalBody') !== body) return;
    courtReadingFiles=data.files || []; courtReadingFilePage=0; courtReadingCategoryPage=0; courtReadingDirectoryId=id;
    const groups = new Map();
    courtReadingFiles.forEach(file => {
      if (!file.category_path) return;
      if (!groups.has(file.category_path)) groups.set(file.category_path, []);
      groups.get(file.category_path).push(file.remote_id);
    });
    courtReadingCategories = Array.from(groups, ([path, fileIds]) => ({path, fileIds}));
    body.innerHTML=`<p>${esc(data.notice || '仅列出已开放下载的卷宗文件')} · ${courtReadingFiles.length} 个文件</p><p>官网转换的 PDF 含水印。同一类别的单页 PDF 将按目录顺序合并；不符合合并条件的文件保留原件。</p><div id="courtReadingCategories"></div><div id="courtReadingFiles"></div>`;
    courtReadingRenderCategories();
    courtReadingRenderFiles();
  } catch(e) { if (body && $('courtReadingModalBody') === body) body.textContent=e.message; }
}
function courtReadingRenderCategories() {
  const el=$('courtReadingCategories'); if (!el) return;
  const start=courtReadingCategoryPage*50;
  el.innerHTML=courtReadingCategories.length ? `<h4>按卷宗类别下载</h4>` + courtReadingCategories.slice(start,start+50).map((group,i)=>`<div class="court-card-actions"><span style="flex:1">${esc(group.path)} · ${group.fileIds.length} 个文件</span><button class="btn" onclick="courtReadingDownloadCategory(${start+i})">合并下载</button></div>`).join('') + `<div class="court-card-actions"><button class="btn" ${start===0?'disabled':''} onclick="courtReadingCategoryPage--;courtReadingRenderCategories()">上一页</button><span>第 ${courtReadingCategoryPage+1} 页</span><button class="btn" ${start+50>=courtReadingCategories.length?'disabled':''} onclick="courtReadingCategoryPage++;courtReadingRenderCategories()">下一页</button></div><h4>全部文件</h4>` : '';
}
function courtReadingDownloadCategory(index) {
  const group=courtReadingCategories[index];
  if (group) courtReadingDownload(courtReadingDirectoryId, 'dossier', null, group.path);
}
function courtReadingRenderFiles() {
  const el=$('courtReadingFiles'); if (!el) return;
  const start=courtReadingFilePage*50;
  el.innerHTML=courtReadingFiles.slice(start,start+50).map((f,i)=>`<div class="court-card-actions"><span style="flex:1">${esc(f.relative_path)} · ${f.size_bytes===null?'大小待确认':(f.size_bytes/1024/1024).toFixed(2)+' MB'}</span><button class="btn" onclick="courtReadingDownloadFile(${start+i})">下载</button></div>`).join('') + (courtReadingFiles.length ? `<div class="court-card-actions"><button class="btn" ${start===0?'disabled':''} onclick="courtReadingFilePage--;courtReadingRenderFiles()">上一页</button><button class="btn" ${start+50>=courtReadingFiles.length?'disabled':''} onclick="courtReadingFilePage++;courtReadingRenderFiles()">下一页</button><button class="btn primary" data-reading-download-all>打包全部开放卷宗</button></div>`:'');
  el.querySelector('[data-reading-download-all]')?.addEventListener('click', () => courtReadingDownload(courtReadingDirectoryId));
}
function courtReadingDownloadFile(index) { courtReadingDownload(courtReadingDirectoryId,'dossier',[courtReadingFiles[index].remote_id]); }
async function courtReadingDownload(id, source='dossier', fileIds=null, categoryPath=null) {
  try {
    const body={source}; if(fileIds) body.file_ids=fileIds; if(categoryPath) body.category_path=categoryPath;
    const data=await api(`${CO_API}/readings/${id}/downloads`, {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    toast('下载任务已创建'); courtDownloadProgress(data.id);
  } catch(e) { toast(e.message || '无法创建下载任务'); }
}
document.addEventListener('keydown', event=>{if(event.key==='Escape') closeCourtReadingModal();});

async function courtReadingOfficial() { try { await api(`${CO_API}/browser/open-reading`,{method:'POST'}); } catch(e) { toast(e.message || '请先登录法院官网'); } }

// Each persisted reminder owns its own local shortcuts, independent of case folders.
function matterLocalLinksSection(tab, id) {
  return `<section class="matter-block matter-local-links" id="matterLocalLinks" data-matter="${esc(tab)}" data-item-id="${Number(id)}"><h3>本地文件与文件夹</h3><p class="muted">正在读取绑定…</p></section>`;
}
function currentMatterLinks(tab, id) {
  const host = $('matterLocalLinks');
  return host?.dataset.matter === tab && Number(host.dataset.itemId) === Number(id) ? host : null;
}
async function loadMatterLocalLinks(tab, id) {
  const host = currentMatterLinks(tab, id);
  if (!host) return;
  if (isOfflineReadonly()) { host.innerHTML = '<h3>本地文件与文件夹</h3><p class="muted">请联网后在本机 Stella 中打开或管理绑定。</p>'; return; }
  try {
    const data = await api(`/api/case-manager/matters/${tab}/${id}/local-links`, {bypassOffline:true});
    if (currentMatterLinks(tab, id) !== host) return;
    if (tab === 'preservations' && state.editing?.tab === tab && Number(state.editing.item?.id) === Number(id)) {
      const item = state.editing.item;
      const count = data.items.filter(link => link.reference_role && link.exists).length;
      if (item.renewal_material_count !== count) {
        item.renewal_material_count = count;
        const renewal = $('preservationRenewalDetail');
        if (renewal) renewal.innerHTML = preservationRenewalDetailContent(item);
      }
    }
    host.innerHTML = `<div class="matter-files-head"><h3>${caseHomeIcon('clip',18)}本地文件与文件夹</h3>
      <div><button class="btn" type="button" data-matter-select="file">${caseHomeIcon('plus',14)}绑定文件</button><button class="btn" type="button" data-matter-select="folder">${caseHomeIcon('folder',15)}绑定文件夹</button></div></div>
      ${data.items.map((link, index) => {
        const roleLabel = link.reference_role === 'judicial_preservation' ? '司法送达 · 续封参考' :
          tab === 'preservations' && Object.hasOwn(PRESERVATION_RENEWAL_MATERIALS, link.reference_role)
            ? PRESERVATION_RENEWAL_MATERIALS[link.reference_role] : '';
        return `<article class="matter-file" data-matter-link-index="${index}">
          ${caseHomeIcon(link.kind === 'folder' ? 'folder' : 'doc', 21)}
          <div><button type="button" ${link.exists ? '' : 'disabled'} data-matter-open>${esc(link.name)}</button>
            ${roleLabel ? `<small>${esc(roleLabel)}</small>` : ''}
            <p>${esc(link.path)}</p>
            ${link.exists ? '' : '<p class="danger">原位置不存在，请重新绑定。</p>'}</div>
          <button type="button" class="btn" title="解除绑定后保留原文件" data-matter-remove>解除绑定</button>
        </article>`;
      }).join('') || '<p class="matter-empty">尚未绑定文件或文件夹</p>'}
      <details class="matter-path"><summary>粘贴本地路径${caseHomeIcon('right', 13)}</summary>
        <div class="matter-local-path-entry"><input class="input" id="matterLocalPath" aria-label="本地绝对路径" placeholder="文件或文件夹的绝对路径"><button class="btn" type="button" data-matter-save>绑定路径</button></div>
      </details>`;
    host.querySelectorAll('[data-matter-link-index]').forEach(card => {
      const linkId = Number(data.items[Number(card.dataset.matterLinkIndex)].id);
      card.querySelector('[data-matter-open]').addEventListener('click', () => openMatterLocalLink(tab, id, linkId));
      card.querySelector('[data-matter-remove]').addEventListener('click', () => removeMatterLocalLink(tab, id, linkId));
    });
    host.querySelectorAll('[data-matter-select]').forEach(button => {
      button.addEventListener('click', () => selectMatterLocalLink(tab, id, button.dataset.matterSelect, button));
    });
    const save = host.querySelector('[data-matter-save]');
    save.addEventListener('click', () => saveMatterLocalLink(tab, id, null, save));
  } catch (e) { if (currentMatterLinks(tab,id) === host) host.innerHTML = `<h3>本地文件与文件夹</h3><p class="muted">${esc(e.message || '读取失败')}</p>`; }
}
async function saveMatterLocalLink(tab, id, path = null, button = null) {
  path = path || $('matterLocalPath')?.value?.trim();
  if (!path) return toast('请选择文件或文件夹，或粘贴本地绝对路径');
  if (button) button.disabled = true;
  try {
    await api(`/api/case-manager/matters/${tab}/${id}/local-links`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({path})});
    toast('已绑定到本事项');
    await loadMatterLocalLinks(tab,id);
  } catch(e) { toast(e.message || '绑定失败'); }
  finally { if(button) button.disabled = false; }
}
async function selectMatterLocalLink(tab, id, kind, button) {
  button.disabled = true;
  try {
    const result = await api(`/api/case-manager/matters/${tab}/${id}/local-links/select?kind=${kind}`, {method:'POST'});
    if (!result.cancelled && result.path) await saveMatterLocalLink(tab,id,result.path);
  } catch(e) { toast(e.message || '选择失败，请粘贴路径'); }
  finally { button.disabled = false; }
}
async function openMatterLocalLink(tab, id, linkId) {
  try { await api(`/api/case-manager/matters/${tab}/${id}/local-links/${linkId}/open`, {method:'POST'}); }
  catch(e) { toast(e.message || '打开失败'); await loadMatterLocalLinks(tab,id); }
}
async function removeMatterLocalLink(tab,id,linkId) {
  try {
    await api(`/api/case-manager/matters/${tab}/${id}/local-links/${linkId}`, {method:'DELETE'});
    await loadMatterLocalLinks(tab,id);
  } catch(e) { toast(e.message || '解除绑定失败'); }
}

async function openMatterLocalFiles(tab, id, encodedItem, button = null) {
  if (!requireOnlineAction()) return;
  hideMatterLocalMenu();
  if (button) button.disabled = true;
  try {
    const data = await api(`/api/case-manager/matters/${tab}/${id}/local-links`, {bypassOffline:true});
    const links = data.items || [];
    if (!links.length) {
      await openDetail(tab,id,encodedItem);
      $('matterLocalLinks')?.scrollIntoView({block:'nearest'});
    } else if (links.length === 1 && links[0].exists) {
      await openMatterLocalLink(tab,id,links[0].id);
    } else {
      if (button) button.disabled = false;
      showMatterLocalMenu(tab,id,encodedItem,links,button);
    }
  } catch(e) { toast(e.message || '读取本地文件失败'); }
  finally { if (button) button.disabled = false; }
}
let matterLocalMenuAnchor = null;
function hideMatterLocalMenu(restoreFocus = false) {
  const host = $('matterLocalMenu');
  host?.classList.remove('show');
  matterLocalMenuAnchor?.setAttribute('aria-expanded','false');
  if (restoreFocus && matterLocalMenuAnchor?.isConnected) matterLocalMenuAnchor.focus();
  matterLocalMenuAnchor = null;
}
function showMatterLocalMenu(tab,id,encodedItem,links,button) {
  let host = $('matterLocalMenu');
  if (!host) {
    host = document.createElement('div');
    host.id = 'matterLocalMenu';
    host.className = 'case-folder-menu-host matter-local-menu apf-picker';
    host.setAttribute('role','dialog');
    host.setAttribute('aria-label','选择要打开的本地文件或文件夹');
    document.body.appendChild(host);
    host.addEventListener('keydown', e => {
      const buttons = [...host.querySelectorAll('button:not(:disabled)')];
      const index = buttons.indexOf(document.activeElement);
      if (e.key === 'Escape') { e.preventDefault(); hideMatterLocalMenu(true); }
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault(); buttons[(index + (e.key === 'ArrowDown' ? 1 : -1) + buttons.length) % buttons.length]?.focus();
      }
    });
    host.addEventListener('focusout', () => setTimeout(() => {
      if (!host.contains(document.activeElement)) hideMatterLocalMenu();
    },0));
  }
  // Only the binding ID is sent back when the user opens an existing link.
  host.innerHTML = links.map(link => {
    const folder = link.kind === 'folder';
    return ApexFilePicker.row({path:link.id, name:link.name, is_directory:folder}, {
      title:link.path, selectable:false, column:true, openable:true, openDisabled:!link.exists,
      openLabel:(folder ? '文件夹 ' : '文件 ') + link.name + (link.exists ? '' : '，位置失效'),
      meta:link.exists ? '' : '位置失效',
    });
  }).join('');
  ApexFilePicker.attach(host, {
    open(key) {
      const link = links.find(entry => String(entry.id) === key);
      if (!link?.exists) return;
      hideMatterLocalMenu();
      openMatterLocalLink(tab, id, link.id);
    },
  });
  const manage = document.createElement('button');
  manage.type = 'button'; manage.className = 'btn matter-local-manage'; manage.textContent = '管理绑定';
  manage.addEventListener('click', async () => {
    hideMatterLocalMenu(); await openDetail(tab,id,encodedItem);
    $('matterLocalLinks')?.scrollIntoView({block:'nearest'});
  });
  host.appendChild(manage);
  host.classList.add('show');
  matterLocalMenuAnchor = button;
  button?.setAttribute('aria-expanded','true');
  const rect = button?.getBoundingClientRect() || {right:window.innerWidth / 2, top:window.innerHeight / 2, bottom:window.innerHeight / 2};
  host.style.left = `${Math.max(12,Math.min(rect.right-host.offsetWidth,window.innerWidth-host.offsetWidth-12))}px`;
  host.style.top = `${Math.max(12,rect.bottom+6+host.offsetHeight > window.innerHeight-12 ? rect.top-host.offsetHeight-6 : rect.bottom+6)}px`;
  host.querySelector('button:not(:disabled)')?.focus();
}
document.addEventListener('pointerdown', e => {
  const host = $('matterLocalMenu');
  if (host?.classList.contains('show') && !host.contains(e.target) && !e.target.closest('.matter-local-trigger')) hideMatterLocalMenu();
},true);
window.addEventListener('resize', () => hideMatterLocalMenu());
document.addEventListener('scroll', e => {
  if (!$('matterLocalMenu')?.contains(e.target)) hideMatterLocalMenu();
},true);

// Keep the selection layer separate from the buttons and their existing actions.
function updateSegmentGlass(group, selected = group?.querySelector('.jm-seg-item.active')) {
  if (!group || !selected || !selected.offsetWidth) return;
  group.style.setProperty('--segment-x', `${selected.offsetLeft}px`);
  group.style.setProperty('--segment-y', `${selected.offsetTop}px`);
  group.style.setProperty('--segment-width', `${selected.offsetWidth}px`);
  group.style.setProperty('--segment-height', `${selected.offsetHeight}px`);
  group.classList.add('glass-ready');
}
const caseSegmentHost = $('content');
if (caseSegmentHost) {
  const refreshSegments = () => caseSegmentHost.querySelectorAll('.jm-seg').forEach(group => updateSegmentGlass(group));
  caseSegmentHost.addEventListener('click', event => {
    const button = event.target.closest('.jm-seg-item');
    if (button && caseSegmentHost.contains(button)) updateSegmentGlass(button.closest('.jm-seg'), button);
  }, true);
  new MutationObserver(records => {
    if (records.some(record => [...record.addedNodes].some(node => node.nodeType === 1 && (node.matches('.jm-seg') || node.querySelector('.jm-seg'))))) refreshSegments();
  }).observe(caseSegmentHost, {childList: true, subtree: true});
  window.addEventListener('resize', refreshSegments);
  refreshSegments();
}
