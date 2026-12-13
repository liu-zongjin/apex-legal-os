
const caseFolderRecoveryChoices = new Map();
const caseFolderClaimedNotices = new Map();

async function refreshVisibleCaseFolder(caseId, context = '') {
  const panel = $(context === 'seriesChild' ? 'seriesChildFolderPanel' : 'caseAutomationPanel');
  if (!panel || panel.dataset.folderCaseId !== String(Number(caseId))) return;
  if (context === 'seriesChild') await renderSeriesChildFolderPanel(caseId);
  else await loadCaseAutomationPanel(caseId);
}

function caseFolderRecoveryMarkup(caseId, binding, context = '') {
  if (!binding.bound || binding.available) return '';
  const recovery = binding.recovery || {};
  const candidates = recovery.candidates || [];
  caseFolderRecoveryChoices.set(context === 'seriesChild' ? 'seriesChild' : 'case', {caseId:Number(caseId), old_path:binding.real_path, candidates});
  const choose = `selectCaseFolder(${Number(caseId)}, '${context}')`;
  const message = recovery.parent_available === false
    ? '原位置暂时无法访问，请检查磁盘连接，或手动选择文件夹。'
    : candidates.length
      ? '原文件夹无法访问。以下文件夹可能是原来的案件文件夹，请核对后确认。'
      : '未找到可确认的原文件夹，请检查磁盘连接或手动选择。';
  return `<div class="case-folder-recovery" role="status"><p>${esc(message)}</p>
    ${candidates.length ? `<ul>${candidates.map((candidate, index) => `<li><div><strong>${esc(candidate.name)}</strong><small>${esc(candidate.path)} · ${esc(candidate.reason)}</small></div><button class="btn" type="button" onclick="confirmCaseFolderRecovery(${Number(caseId)}, ${index}, '${context}')">确认绑定</button></li>`).join('')}</ul>` : ''}
    ${recovery.truncated ? '<p>原目录项目较多，仅检查了前 2000 项；可手动选择。</p>' : ''}
    <button class="btn" type="button" onclick="${choose}">手动选择文件夹</button></div>`;
}

async function confirmCaseFolderRecovery(caseId, index, context = '') {
  if (!requireOnlineAction()) return;
  const slot = context === 'seriesChild' ? 'seriesChild' : 'case';
  const choice = caseFolderRecoveryChoices.get(slot);
  const candidate = choice?.candidates?.[index];
  if (!candidate || choice.caseId !== Number(caseId)) return toast('候选文件夹已变化，请重新检查');
  try {
    await api(`/api/case-manager/cases/${Number(caseId)}/folder-binding/recover`, {
      method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({old_path:choice.old_path, path:candidate.path, device_id:candidate.device_id, inode:candidate.inode})
    });
    caseFolderRecoveryChoices.delete(slot);
    toast('案件文件夹已重新绑定');
    await refreshVisibleCaseFolder(caseId, context);
  } catch (e) {
    toast(e.message || '绑定失败，请重新检查');
    await refreshVisibleCaseFolder(caseId, context);
  }
}

async function showCaseFolderRecoveryNotice(panel, caseId, binding, context = '') {
  const id = Number(caseId);
  const isVisible = () => panel.isConnected && panel.getClientRects().length
    && document.visibilityState !== 'hidden'
    && panel.closest('#drawer, #seriesSide')?.classList.contains('show')
    && panel.dataset.folderCaseId === String(id);
  let notice = caseFolderClaimedNotices.get(id);
  if (notice && notice.new_path !== binding.real_path) {
    caseFolderClaimedNotices.delete(id);
    notice = null;
  }
  if (!isVisible()) return;
  if (!notice && binding.recovery_notice?.token) {
    try {
      const result = await api(`/api/case-manager/cases/${id}/folder-binding/recovery-notice`, {
        method:'POST', headers:{'Content-Type':'application/json'},
        body: JSON.stringify({token:binding.recovery_notice.token})
      });
      notice = result.notice;
      if (notice) {
        caseFolderClaimedNotices.set(id, notice);
        if (caseFolderClaimedNotices.size > 32) caseFolderClaimedNotices.delete(caseFolderClaimedNotices.keys().next().value);
      }
    } catch (_) { return; }
  }
  if (!notice || !isVisible()) return;
  if (panel.dataset.folderCasePath !== notice.new_path) { caseFolderClaimedNotices.delete(id); return; }
  const element = document.createElement('div');
  element.className = 'case-folder-recovery case-folder-recovery-notice';
  element.setAttribute('role', 'status');
  element.innerHTML = `<p>检测到原路径文件夹名称变化，Stella 已自动路由至新文件夹。若路由有误，请手动修改。</p><small>${esc(notice.old_path)} → ${esc(notice.new_path)}</small><div><button class="btn" type="button" onclick="selectCaseFolder(${id}, '${context}')">手动修改</button><button class="btn" type="button" onclick="this.closest('.case-folder-recovery').remove()">知道了</button></div>`;
  panel.querySelector('.case-folder-summary')?.after(element);
  caseFolderClaimedNotices.delete(id);
}

async function loadCaseAutomationPanel(caseId) {
  const panel = $('caseAutomationPanel');
  if (!panel) return;
  const request = panel._folderRequest = {};
  panel.dataset.folderCaseId = String(caseId);
  try {
    const [binding, contracts] = await Promise.all([
      api(`/api/case-manager/cases/${caseId}/folder-binding`),
      api(`/api/case-manager/cases/${caseId}/contracts`)
    ]);
    if ($('caseAutomationPanel') !== panel || panel._folderRequest !== request) return;
    const files = await api(`/api/case-manager/cases/${caseId}/files`);
    if ($('caseAutomationPanel') !== panel || panel._folderRequest !== request) return;
    const archivedFiles = files.items || [];
    const fileRows = archivedFiles.slice(0, 8).map(file => `
      <tr><td>${esc(file.category === 'court_document' ? '法院文书' : '委托合同及授权')}</td>
      <td>${esc(file.relative_path || '')}</td><td>${esc(fmt(file.created_at))}</td>
      <td>${file.exists ? '可用' : '<span class="danger">文件缺失</span>'}</td></tr>`).join('');
    const folderPath = binding.real_path || '';
    const folderName = folderPath ? folderPath.split(/[\\\\/]/).filter(Boolean).pop() : '尚未绑定案件文件夹';
    const folderState = binding.bound
      ? (binding.available ? { text: '已连接', className: '' } : { text: binding.recovery?.candidates?.length ? '待确认' : '暂不可访问', className: 'offline' })
      : { text: '未绑定', className: 'unbound' };
    panel.dataset.folderCaseId = String(caseId);
    panel.dataset.folderCasePath = folderPath;
    if (panel.contains(caseFolderMenuTrigger)) hideCaseFolderMenu(false, true);
    panel.innerHTML = `${!caseId && state.editing?.isNew && !pendingFolder ? `<div class="intake-welcome"><div><span class="intake-eyebrow">从案件材料开始</span><h4>让 AI 帮你填写案件信息</h4><p>选择本地案件文件夹，再勾选起诉状、答辩状或合同等材料。识别后逐项核对，最后保存创建案件。</p></div><button class="btn primary" type="button" onclick="selectIntakeFolder(true)">选择案件材料 →</button></div>` : ''}
      <div class="case-section-head case-folder-head">
        <h3>${caseDetailIcon('folder')}案件文件夹与文书</h3>
        <div class="case-folder-actions">
          ${binding.available ? `<button class="btn case-folder-finder-btn" type="button" onclick="openCaseFolder(${caseId})">在 Finder 中打开</button>` : ''}
          ${!binding.bound ? `<button class="btn case-folder-finder-btn" type="button" onclick="selectCaseFolder(${caseId})">绑定案件文件夹</button>` : ''}
          <div class="case-folder-entry-pair">
            <button class="btn case-folder-workflows-btn" type="button" onclick="openCaseWorkflows(${caseId})">
              <span class="case-folder-workflows-icon" aria-hidden="true"><svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round"><rect x="2.75" y="3.25" width="14.5" height="13.5" rx="2.5"/><path d="M8 3.5v13M8 8.25h9"/></svg></span>
              <span>案件中台</span>
              <svg class="case-folder-workflows-arrow" aria-hidden="true" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M3.25 8h9m-3.5-3.5L12.25 8l-3.5 3.5"/></svg>
            </button>
            <button class="btn case-folder-tools-btn" type="button" aria-label="文书与文件夹工具" aria-haspopup="menu" aria-expanded="false" aria-controls="caseFolderToolsMenu" onclick="toggleCaseFolderMenu(this, ${caseId}, ${!!binding.bound})" onkeydown="handleCaseFolderMenuTriggerKey(event, this, ${caseId}, ${!!binding.bound})">
              <svg aria-hidden="true" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round"><path d="M10 4.5v11M4.5 10h11"/></svg>
            </button>
          </div>
        </div>
      </div>
      <div class="case-folder-summary">
        <div class="case-folder-identity">
          <span class="case-folder-name" title="${esc(folderPath)}">${esc(folderName)}</span>
          <span class="case-folder-status ${folderState.className}">${folderState.text}</span>
        </div>
        ${folderPath ? `<div class="case-folder-location">
          <button type="button" class="case-folder-disclosure" aria-label="完整文件夹路径" title="展开或收起路径" aria-expanded="false" aria-controls="caseFolderPath" onclick="this.setAttribute('aria-expanded', this.getAttribute('aria-expanded') !== 'true')"></button>
          <span id="caseFolderPath" role="button" tabindex="0" data-copy-field="true" aria-label="复制完整文件夹路径" title="点击复制完整路径">${esc(folderPath)}</span>
        </div>` : ''}
      </div>
      ${caseFolderRecoveryMarkup(caseId, binding)}
      ${fileRows ? `<details class="case-archive-list"><summary>已归档 ${archivedFiles.length} 份文书</summary><div class="mini-table-wrap"><table class="mini-table"><thead><tr><th>类别</th><th>归档路径</th><th>生成/归档时间</th><th>状态</th></tr></thead><tbody>${fileRows}</tbody></table></div></details>` : ''}`;
    makeDetailFieldsCopyable(panel);
    showCaseFolderRecoveryNotice(panel, caseId, binding);
  } catch (e) {
    if ($('caseAutomationPanel') !== panel || panel._folderRequest !== request) return;
    if (panel.contains(caseFolderMenuTrigger)) hideCaseFolderMenu(false, true);
    panel.innerHTML = `${!caseId && state.editing?.isNew && !pendingFolder ? `<div class="intake-welcome"><div><span class="intake-eyebrow">从案件材料开始</span><h4>让 AI 帮你填写案件信息</h4><p>选择本地案件文件夹，再勾选起诉状、答辩状或合同等材料。识别后逐项核对，最后保存创建案件。</p></div><button class="btn primary" type="button" onclick="selectIntakeFolder(true)">选择案件材料 →</button></div>` : ''}<h3>案件文件夹与文书</h3><p class="danger">${esc(e.message || '读取失败')}</p>`;
  }
}
function renderCaseFolderUnboundPanel() {
  const panel = $('caseAutomationPanel');
  if (!panel) return;
  const caseId = Number(state.editing?.item?.id || 0);
  const contractAction = caseId ? `openContractWorkspace(${caseId})` : `toast('请先保存案件后再生成合同与授权')`;
  const bundleAction = caseId ? `openCaseDocumentBundleTool(${caseId})` : `toast('请先保存案件后再打开文书合集')`;
  const bindAction = caseId ? `selectCaseFolder(${caseId})` : `selectIntakeFolder()`;
  const pendingFolder = state.editing?.intake?.folderPath || "";
  panel.innerHTML = `${!caseId && state.editing?.isNew && !pendingFolder ? `<div class="intake-welcome"><div><span class="intake-eyebrow">从案件材料开始</span><h4>让 AI 帮你填写案件信息</h4><p>选择本地案件文件夹，再勾选起诉状、答辩状或合同等材料。识别后逐项核对，最后保存创建案件。</p></div><button class="btn primary" type="button" onclick="selectIntakeFolder(true)">选择案件材料 →</button></div>` : ''}<h3>案件文件夹与文书</h3>
    <div class="case-folder-summary">
      <span class="case-folder-name" title="${esc(pendingFolder)}">${esc(pendingFolder ? pendingFolder.split(/[\\/]/).filter(Boolean).pop() : "尚未绑定案件文件夹")}</span>
      <span class="case-folder-status unbound">${pendingFolder ? "待保存案件后绑定" : "未绑定"}</span>
      <div class="case-folder-actions">
        <button class="btn" type="button" onclick="${contractAction}">合同</button>
        <button class="btn" type="button" onclick="${bundleAction}">文书合集</button>
        <button class="btn" type="button" onclick="${bindAction}">${pendingFolder ? '重新选择文件夹' : '绑定案件文件夹'}</button>
        ${!caseId && state.editing?.isNew ? `<button class="btn primary" id="caseIntakeStartBtn" type="button" onclick="beginIntakeRecognition()">识别并填写案件信息</button>` : ''}
      </div>
    </div>
    ${!caseId && state.editing?.isNew ? caseIntakeHtml() : ''}`;
  makeDetailFieldsCopyable(panel);
  if (!caseId && state.editing?.isNew) refreshIntake();
}
let caseFolderMenuTrigger = null;
let caseFolderMenuMotion = null;

function caseFolderMenuHost() {
  let host = $('caseFolderMenuHost');
  if (host) return host;
  host = document.createElement('div');
  host.id = 'caseFolderMenuHost';
  host.className = 'case-folder-liquid-menu';
  host.hidden = true;
  host.innerHTML = `
    <svg class="case-folder-liquid-bridge" aria-hidden="true" focusable="false">
      <defs>
        <filter id="case-folder-liquid-goo" x="-100%" y="-100%" width="300%" height="300%" color-interpolation-filters="sRGB">
          <feGaussianBlur in="SourceGraphic" result="blur"/>
          <feColorMatrix in="blur" type="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 22 -10"/>
        </filter>
        <mask id="case-folder-liquid-cutout" maskUnits="userSpaceOnUse" x="-120" y="-40" width="240" height="180">
          <rect x="-120" y="-40" width="240" height="180" fill="white"/><circle fill="black"/>
        </mask>
      </defs>
      <g class="case-folder-liquid-origin" mask="url(#case-folder-liquid-cutout)">
        <g class="case-folder-liquid-goo"><circle/><path/></g>
      </g>
    </svg>
    <div class="case-folder-liquid-surface" inert>
      <div class="case-folder-liquid-content" id="caseFolderToolsMenu" role="menu" aria-label="文书与文件夹工具"></div>
    </div>`;
  document.body.appendChild(host);
  caseFolderMenuMotion = createCaseFolderLiquidMotion(host, () => focusCaseFolderMenuItem());
  return host;
}

function focusCaseFolderMenuItem(item) {
  const menu = $('caseFolderToolsMenu');
  item ??= menu.querySelector('[role="menuitem"][tabindex="0"]');
  if (!item) return;
  menu.querySelector('[tabindex="0"]')?.setAttribute('tabindex', '-1');
  item.tabIndex = 0;
  item.focus({preventScroll:true});
  const itemRect = item.getBoundingClientRect();
  const menuRect = menu.getBoundingClientRect();
  if (itemRect.top < menuRect.top || itemRect.bottom > menuRect.bottom) {
    item.scrollIntoView({block:'nearest'});
  }
}

function showCaseFolderMenu(button, caseId, bound, lastItem = false) {
  if (!button.isConnected) return;
  const host = caseFolderMenuHost();
  const menu = $('caseFolderToolsMenu');
  if (caseFolderMenuTrigger === button) {
    const items = [...menu.querySelectorAll('[role="menuitem"]')];
    focusCaseFolderMenuItem(lastItem ? items.at(-1) : items[0]);
    return;
  }
  if (caseFolderMenuTrigger) hideCaseFolderMenu(false, true);
  caseFolderMenuTrigger = button;
  button.setAttribute('aria-expanded', 'true');
  menu.innerHTML = `<div role="group" aria-labelledby="caseFolderDocumentTools">
      <div class="case-folder-menu-label" id="caseFolderDocumentTools">文书工具</div>
      <button role="menuitem" tabindex="-1" type="button" onclick="hideCaseFolderMenu(true);openContractWorkspace(${caseId})"><strong>合同</strong><small>生成合同与授权文书</small></button>
      <button role="menuitem" tabindex="-1" type="button" onclick="hideCaseFolderMenu(true);openCaseDocumentBundleTool(${caseId})"><strong>文书合集</strong><small>整理常用文书</small></button>
      <button role="menuitem" tabindex="-1" type="button" onclick="hideCaseFolderMenu(true);openCaseArchive(${caseId})"><strong>案卷归档</strong><small>查看与整理案卷</small></button>
      <button role="menuitem" tabindex="-1" type="button" onclick="hideCaseFolderMenu(true);openCaseAutomatedFiling(${caseId})"><strong>一张网自动化立案</strong><small>选择案件材料并识别</small></button>
    </div>
    ${bound ? `<div role="group" aria-labelledby="caseFolderBindingTools">
      <div class="case-folder-menu-label" id="caseFolderBindingTools">文件夹</div>
      <button role="menuitem" tabindex="-1" type="button" onclick="hideCaseFolderMenu(true);selectCaseFolder(${caseId})"><strong>重新绑定文件夹</strong></button>
      <button role="menuitem" tabindex="-1" class="case-folder-menu-danger" type="button" onclick="hideCaseFolderMenu(true);unbindCaseFolder(${caseId})"><strong>解绑文件夹</strong></button>
    </div>` : ''}`;
  menu.querySelector(lastItem ? '[role="group"]:last-child button:last-child' : 'button').tabIndex = 0;
  menu.scrollTop = 0;
  host.hidden = false;

  const rect = button.getBoundingClientRect();
  const margin = 12;
  const gap = 8;
  host.style.removeProperty('--case-folder-menu-max-height');
  const availableBelow = window.innerHeight - rect.bottom - gap - margin;
  const availableAbove = rect.top - gap - margin;
  const opensAbove = host.offsetHeight > availableBelow && availableAbove > availableBelow;
  host.style.setProperty('--case-folder-menu-max-height', `${Math.max(48, opensAbove ? availableAbove : availableBelow)}px`);
  const left = Math.max(margin, Math.min(rect.right - host.offsetWidth, window.innerWidth - host.offsetWidth - margin));
  const top = Math.max(margin, opensAbove ? rect.top - gap - host.offsetHeight : rect.bottom + gap);
  host.style.left = `${left}px`;
  host.style.top = `${top}px`;
  caseFolderMenuMotion.position(rect.left + rect.width / 2 - left, rect.top + rect.height / 2 - top, rect.width / 2, opensAbove);
  caseFolderMenuMotion.setOpen(true);
}

function hideCaseFolderMenu(restoreFocus = false, immediate = false) {
  const trigger = caseFolderMenuTrigger;
  if (!trigger && !immediate) return;
  caseFolderMenuTrigger = null;
  trigger?.setAttribute('aria-expanded', 'false');
  if (restoreFocus && trigger?.isConnected) trigger.focus({preventScroll:true});
  caseFolderMenuMotion?.setOpen(false, immediate);
}

function toggleCaseFolderMenu(button, caseId, bound) {
  if (caseFolderMenuTrigger === button) hideCaseFolderMenu(true);
  else showCaseFolderMenu(button, caseId, bound);
}

function handleCaseFolderMenuTriggerKey(event, button, caseId, bound) {
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
  event.preventDefault();
  showCaseFolderMenu(button, caseId, bound, event.key === 'ArrowUp');
}

window.addEventListener('resize', () => hideCaseFolderMenu(true, true));
window.addEventListener('blur', () => hideCaseFolderMenu(false, true));
window.ApexLifecycle?.onChange(active => {
  if (!active) hideCaseFolderMenu(false, true);
});
document.addEventListener('scroll', event => {
  if (caseFolderMenuTrigger && !$('caseFolderMenuHost').contains(event.target)) hideCaseFolderMenu(true, true);
}, true);
for (const eventName of ['pointerdown', 'focusin']) {
  document.addEventListener(eventName, event => {
    if (caseFolderMenuTrigger && !caseFolderMenuTrigger.contains(event.target)
        && !$('caseFolderMenuHost').contains(event.target)) hideCaseFolderMenu();
  }, true);
}
document.addEventListener('keydown', event => {
  if (!caseFolderMenuTrigger) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    hideCaseFolderMenu(true);
    return;
  }
  const menu = $('caseFolderToolsMenu');
  if (!menu.contains(event.target)) return;
  if (event.key === 'Tab') {
    hideCaseFolderMenu(true);
    return;
  }
  const items = [...menu.querySelectorAll('[role="menuitem"]')];
  const current = items.indexOf(event.target);
  let next;
  switch (event.key) {
    case 'ArrowDown': next = (current + 1) % items.length; break;
    case 'ArrowUp': next = (current + items.length - 1) % items.length; break;
    case 'Home': next = 0; break;
    case 'End': next = items.length - 1; break;
    default: return;
  }
  event.preventDefault();
  focusCaseFolderMenuItem(items[next]);
}, true);

async function selectCaseFolder(caseId, refresh) {
  if (!requireOnlineAction()) return;
  try {
    const selected = await api(`/api/case-manager/cases/${caseId}/folder-binding/select`, {method:'POST'});
    if (selected.cancelled) return;
    await api(`/api/case-manager/cases/${caseId}/folder-binding`, {
      method:'PUT', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({folder_path:selected.folder_path})
    });
    startCaseTimelineDiscovery(caseId);
    toast('案件文件夹已绑定；子目录将在首次保存时创建');
    await refreshVisibleCaseFolder(caseId, refresh);
  } catch (e) { toast(e.message || '绑定失败'); }
}
function startCaseTimelineDiscovery(caseId) {
  api(`/api/case-workflows/cases/${Number(caseId)}/timeline-auto`, {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'})
    .catch(error => console.warn('案件时间轴自动准备未完成', error));
}

async function openSeriesChildFolder(childId) {
  const child = (state.seriesWorkspace?.children || []).find(item => Number(item.id) === Number(childId));
  if (!child) return;
  showSeriesSide(`子案文件夹 · ${child.display_name || child.series_display_name || child.title || ''}`, '为这个子案单独绑定本地文件夹', `
    <section class="series-detail-block"><h3>案件文件夹</h3><div id="seriesChildFolderPanel"><p class="muted">正在读取文件夹绑定…</p></div><p class="series-paste-help">可为每个子案单独绑定本地文件夹；未绑定时电子送达等文件会暂存，不会写入系列案文件夹。</p></section>`,
    `<button class="btn" onclick="closeSeriesSide()">关闭</button>`);
  renderSeriesChildFolderPanel(Number(childId));
}

async function renderSeriesChildFolderPanel(caseId) {
  const panel = $('seriesChildFolderPanel');
  if (!panel) return;
  const id = Number(caseId || 0);
  if (!id) { panel.innerHTML = '<p class="muted">无法识别子案</p>'; return; }
  const request = panel._folderRequest = {};
  panel.dataset.folderCaseId = String(id);
  const seriesId = Number(state.seriesWorkspace?.id || 0);
  try {
    const requests = [api(`/api/case-manager/cases/${id}/folder-binding`)];
    if (seriesId) requests.push(api(`/api/case-manager/cases/${seriesId}/folder-binding`));
    const [binding, seriesBinding] = await Promise.all(requests);
    if ($('seriesChildFolderPanel') !== panel || panel._folderRequest !== request) return;
    const folderPath = binding.real_path || '';
    const folderName = folderPath ? folderPath.split(/[\\/]/).filter(Boolean).pop() : '尚未绑定案件文件夹';
    const folderState = binding.bound
      ? (binding.available ? { text: '已连接', className: '' } : { text: binding.recovery?.candidates?.length ? '待确认' : '暂不可访问', className: 'offline' })
      : { text: '未绑定', className: 'unbound' };
    const seriesReady = Boolean(seriesBinding?.bound && seriesBinding?.available);
    const readonly = isOfflineReadonly();
    let actions = '';
    if (readonly) {
      actions = binding.available ? `<button class="btn primary" type="button" onclick="openCaseFolder(${id})">在 Finder 中打开</button>` : '';
    } else if (binding.bound) {
      actions = `${binding.available ? `<button class="btn primary" type="button" onclick="openCaseFolder(${id})">在 Finder 中打开</button>` : ''}
        <button class="btn" type="button" onclick="selectCaseFolder(${id}, 'seriesChild')">重新绑定</button>
        <button class="btn danger" type="button" onclick="unbindSeriesChildFolder(${id})">解绑</button>`;
    } else {
      actions = `<button class="btn primary" type="button" onclick="selectCaseFolder(${id}, 'seriesChild')">绑定案件文件夹</button>
        ${seriesReady
          ? `<button class="btn" type="button" onclick="bindSeriesChildFolderInSeries(${id})">在系列案文件夹内新建或选择</button>`
          : '<span class="series-paste-help">系列案件尚未绑定文件夹；可先在“系列案公共信息”绑定，或直接选择任意文件夹。</span>'}`;
    }
    panel.dataset.folderCaseId = String(id);
    panel.dataset.folderCasePath = folderPath;
    panel.innerHTML = `<div class="case-folder-summary">
        <span class="case-folder-name" title="${esc(folderPath)}">${esc(folderName)}</span>
        <span class="case-folder-status ${folderState.className}">${folderState.text}</span>
        ${folderPath ? `<details class="case-folder-path"><summary title="${esc(folderPath)}">${esc(folderPath)}</summary><code>${esc(folderPath)}</code></details>` : ''}
        <div class="case-folder-actions">${actions}</div>
      </div>${readonly ? '' : caseFolderRecoveryMarkup(id, binding, 'seriesChild')}`;
    showCaseFolderRecoveryNotice(panel, id, binding, 'seriesChild');
  } catch (e) {
    if ($('seriesChildFolderPanel') === panel && panel._folderRequest === request) panel.innerHTML = `<p class="danger">${esc(e.message || '读取失败')}</p>`;
  }
}

function unbindSeriesChildFolder(caseId) {
  if (!requireOnlineAction()) return;
  openSeriesFolderDialog({ childId: caseId, mode: 'unbind' });
}

function openSeriesFolderDialog(options = {}) {
  const pending = {
    childId: Number(options.childId || 0),
    mode: options.mode === 'unbind' ? 'unbind' : 'create',
    submode: 'new',
    folders: null,
    selectedFolder: '',
    realPath: '',
    boundError: '',
  };
  if (!pending.childId) return;
  state.seriesFolderDialog = pending;
  const isUnbind = pending.mode === 'unbind';
  $('seriesFolderDialogTitle').textContent = isUnbind ? '解绑子案文件夹？' : '在系列案文件夹内绑定';
  $('seriesFolderDialogDescription').textContent = isUnbind
    ? '解绑后电子送达等文件不会再写入该文件夹；已归档的本地文件不会被删除。'
    : '在系列案已绑定的文件夹内新建子文件夹，或选择其中现有的文件夹，绑定为该子案的案件文件夹。';
  const tabs = $('seriesFolderDialogTabs');
  if (tabs) tabs.style.display = isUnbind ? 'none' : '';
  const field = $('seriesFolderDialogField');
  if (field) field.style.display = isUnbind ? 'none' : '';
  const existingField = $('seriesFolderDialogExistingField');
  if (existingField) existingField.style.display = 'none';
  const filter = $('seriesFolderDialogFilter');
  if (filter) filter.value = '';
  const optionList = $('seriesFolderOptionList');
  if (optionList) optionList.innerHTML = '';
  const input = $('seriesFolderDialogInput');
  if (input) input.value = String(options.defaultName || '');
  const confirmButton = $('confirmSeriesFolderDialogButton');
  if (confirmButton) { confirmButton.disabled = false; confirmButton.textContent = isUnbind ? '确认解绑' : '创建并绑定'; }
  $('seriesFolderDialogMask')?.classList.add('show');
  setTimeout(() => {
    if (isUnbind) confirmButton?.focus();
    else { input?.focus(); input?.select(); }
  }, 0);
}

function switchSeriesFolderDialogMode(submode) {
  const pending = state.seriesFolderDialog;
  if (!pending || pending.mode !== 'create') return;
  pending.submode = submode === 'existing' ? 'existing' : 'new';
  const tabNew = $('seriesFolderTabNew'), tabExisting = $('seriesFolderTabExisting');
  if (tabNew) tabNew.classList.toggle('active', pending.submode === 'new');
  if (tabExisting) tabExisting.classList.toggle('active', pending.submode === 'existing');
  const field = $('seriesFolderDialogField');
  if (field) field.style.display = pending.submode === 'new' ? '' : 'none';
  const existingField = $('seriesFolderDialogExistingField');
  if (existingField) existingField.style.display = pending.submode === 'existing' ? '' : 'none';
  const confirmButton = $('confirmSeriesFolderDialogButton');
  if (confirmButton) {
    confirmButton.disabled = pending.submode === 'existing';
    confirmButton.textContent = pending.submode === 'new' ? '创建并绑定' : '绑定为子案文件夹';
  }
  if (pending.submode === 'existing') {
    if (pending.folders === null) loadSeriesFolderOptions();
    else renderSeriesFolderOptionList();
  } else { const input = $('seriesFolderDialogInput'); input?.focus(); }
}

async function loadSeriesFolderOptions() {
  const pending = state.seriesFolderDialog;
  if (!pending) return;
  pending.folders = null;
  pending.selectedFolder = '';
  pending.boundError = '';
  renderSeriesFolderOptionList();
  try {
    const data = await api(`/api/case-manager/cases/${pending.childId}/folder-binding/series-options`);
    if (state.seriesFolderDialog !== pending) return;
    if (!data.bound) pending.boundError = '系列案件尚未绑定文件夹，请先为系列案件绑定总文件夹。';
    else pending.folders = data.folders || [];
    pending.realPath = data.real_path || '';
  } catch (e) {
    if (state.seriesFolderDialog !== pending) return;
    pending.folders = [];
    pending.boundError = e.message || '读取失败';
  }
  renderSeriesFolderOptionList();
}

function renderSeriesFolderOptionList() {
  const host = $('seriesFolderOptionList');
  if (!host) return;
  const pending = state.seriesFolderDialog;
  if (!pending || pending.mode !== 'create' || pending.submode !== 'existing') return;
  const hint = $('seriesFolderExistingHint');
  if (pending.folders === null) {
    host.innerHTML = '<div class="series-folder-option-empty">正在读取总文件夹…</div>';
    if (hint) hint.textContent = '';
    return;
  }
  if (pending.boundError) {
    host.innerHTML = `<div class="series-folder-option-empty">${esc(pending.boundError)}</div>`;
    if (hint) hint.textContent = '';
    return;
  }
  const keyword = String($('seriesFolderDialogFilter')?.value || '').trim().toLowerCase();
  const folders = pending.folders.filter(folder => !keyword || String(folder.name || '').toLowerCase().includes(keyword));
  if (!folders.length) {
    host.innerHTML = `<div class="series-folder-option-empty">${keyword ? '没有匹配的文件夹' : '总文件夹内暂无子文件夹，可切回“新建子文件夹”直接创建。'}</div>`;
    if (hint) hint.textContent = '';
    return;
  }
  host.innerHTML = folders.map(folder => `
    <button type="button" class="series-folder-option ${pending.selectedFolder === folder.name ? 'selected' : ''}" data-name="${esc(folder.name)}" onclick="chooseSeriesFolderOption(this)">
      <span aria-hidden="true">📁</span>
      <span class="series-folder-option-name" title="${esc(folder.path || folder.name)}">${esc(folder.name)}</span>
    </button>`).join('');
  if (hint) hint.textContent = `共 ${folders.length} 个${keyword ? '（已筛选）' : ''} · ${pending.realPath || ''}`;
}

function chooseSeriesFolderOption(option) {
  const pending = state.seriesFolderDialog;
  if (!pending) return;
  pending.selectedFolder = String(option?.dataset?.name || '');
  renderSeriesFolderOptionList();
  const confirmButton = $('confirmSeriesFolderDialogButton');
  if (confirmButton) { confirmButton.disabled = !pending.selectedFolder; confirmButton.focus(); }
}

function closeSeriesFolderDialog() {
  $('seriesFolderDialogMask')?.classList.remove('show');
  state.seriesFolderDialog = null;
}

async function confirmSeriesFolderDialog() {
  const pending = state.seriesFolderDialog;
  if (!pending) return closeSeriesFolderDialog();
  const button = $('confirmSeriesFolderDialogButton');
  if (pending.mode === 'unbind') {
    if (button) { button.disabled = true; button.textContent = '解绑中…'; }
    try {
      await api(`/api/case-manager/cases/${pending.childId}/folder-binding`, {method:'DELETE'});
      toast('已解绑，原有文件未删除');
      closeSeriesFolderDialog();
      await renderSeriesChildFolderPanel(pending.childId);
    } catch (e) {
      if (button) { button.disabled = false; button.textContent = '确认解绑'; }
      toast(e.message || '解绑失败');
    }
    return;
  }
  if (pending.submode === 'existing') {
    const folderName = String(pending.selectedFolder || '').trim();
    if (!folderName) { toast('请选择总文件夹内的文件夹'); return; }
    if (button) { button.disabled = true; button.textContent = '绑定中…'; }
    try {
      await api(`/api/case-manager/cases/${pending.childId}/folder-binding/bind-in-series`, {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name: folderName})
      });
      toast('已把总文件夹内的文件夹绑定为该子案的案件文件夹');
      closeSeriesFolderDialog();
      await renderSeriesChildFolderPanel(pending.childId);
    } catch (e) {
      if (button) { button.disabled = false; button.textContent = '绑定为子案文件夹'; }
      toast(e.message || '绑定失败');
    }
    return;
  }
  const name = String($('seriesFolderDialogInput')?.value || '').trim();
  if (!name) { toast('请填写子文件夹名称'); $('seriesFolderDialogInput')?.focus(); return; }
  if (button) { button.disabled = true; button.textContent = '创建中…'; }
  try {
    await api(`/api/case-manager/cases/${pending.childId}/folder-binding/create-in-series`, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name})
    });
    toast('已在系列案文件夹内创建子案文件夹并绑定');
    closeSeriesFolderDialog();
    await renderSeriesChildFolderPanel(pending.childId);
  } catch (e) {
    if (button) { button.disabled = false; button.textContent = '创建并绑定'; }
    toast(e.message || '创建失败');
  }
}

function bindSeriesChildFolderInSeries(caseId) {
  if (!requireOnlineAction()) return;
  const child = (state.seriesWorkspace?.children || []).find(item => Number(item.id) === Number(caseId));
  if (!child) return toast('未找到该子案');
  const parentTitle = String(state.seriesWorkspace?.title || '').trim();
  const fullTitle = String(child.title || '').trim();
  let defaultName = parentTitle && fullTitle.startsWith(parentTitle)
    ? fullTitle.slice(parentTitle.length).replace(/^[\s·•\-—_]+/, '')
    : fullTitle;
  if (!defaultName) defaultName = String(child.series_code || `子案-${caseId}`);
  openSeriesFolderDialog({ childId: caseId, mode: 'create', defaultName });
}

async function openCaseFolder(caseId) {
  try { await api(`/api/case-manager/cases/${caseId}/folder-binding/open`, {method:'POST'}); }
  catch (e) { toast(e.message || '无法打开文件夹'); }
}

async function unbindCaseFolder(caseId) {
  if (!confirm('确认解绑案件文件夹？已归档的本地文件不会被删除。')) return;
  try {
    await api(`/api/case-manager/cases/${caseId}/folder-binding`, {method:'DELETE'});
    toast('已解绑，原有文件未删除');
    await loadCaseAutomationPanel(caseId);
  } catch (e) { toast(e.message || '解绑失败'); }
}
