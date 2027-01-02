
let caseDetailLoadSequence = 0;
async function openDetail(tab, id, encodedItem = '', inSeriesWorkspace = false) {
  hideCaseFolderMenu(false, true);
  const requestSequence = ++caseDetailLoadSequence;
  clearContractWorkspaceChrome();
  setSeriesChildDetailOverlay(inSeriesWorkspace);
  let item = null;
  if (tab === 'cases') {
    if (globalThis.StellaOfflineView?.openOfflineCase(id)) return;
    const listed = (state.items.cases || []).find(x => Number(x.id) === Number(id)) || offlineCaseById(id);
    if (listed?.case_kind === 'series') return openSeriesWorkspace(id);
    try {
      item = await api(`/api/case-manager/cases?case_id=${id}`);
    } catch (error) {
      if (requestSequence !== caseDetailLoadSequence) return;
      if (['offline', 'timeout'].includes(error.kind) && globalThis.StellaOfflineView?.openOfflineCase(id)) return;
      throw error;
    }
    if (requestSequence !== caseDetailLoadSequence) return;
    if (globalThis.StellaOfflineView?.openOfflineCase(id)) return;
    if (item?.case_kind === 'series') return openSeriesWorkspace(id);
  } else if (encodedItem) {
    if (tab === 'preservations' && !inSeriesWorkspace) item = (state.items[tab] || []).find(record => Number(record.id) === Number(id));
    item ||= JSON.parse(decodeURIComponent(encodedItem));
  } else {
    item = (state.items[tab] || []).find(x => x.id === id);
  }
  if (!item) return;
  if (tab === 'cases') {
    caseHomeTrack(item.id);
    if (item.case_kind === 'series_child') {
      const seriesId = Number(item.parent_series_id || 0);
      const series = seriesId
        ? (isOfflineReadonly() ? offlineSeriesData(seriesId) : await api(`/api/case-manager/series/${seriesId}`))
        : null;
      const child = seriesId && !isOfflineReadonly()
        ? await api(`/api/case-manager/series/${seriesId}/children/${item.id}`)
        : item;
      if (requestSequence !== caseDetailLoadSequence) return;
      return openCaseDetailDrawer(applySeriesDetailMappings(child, series), seriesId);
    }
    return openCaseDetailDrawer(item);
  }
  resetCaseResearchWorkspace();
  $('drawer')?.classList.remove('case-research-active');
  renderCaseResearchFloatHost();
  state.editing = { tab, item, mode: 'detail', inlineSection: '', isNew: false, caseNumbersExpanded: false };
  matterTitle(REMINDER_ICONS[tab], `${tabMeta[tab].label}详情`);
  $('drawerBody').innerHTML = detailHtml(tab, item);
  loadMatterLocalLinks(tab, item.id);
  if (tab === 'preservations' && canBindPreservationRenewalMaterials()) pollPreservationRenewal(state.editing);
  if (tab === 'hearings') loadHearingContactSection(item);
  makeDetailFieldsCopyable($('drawerBody'));
  $('drawerFoot').innerHTML = `
    ${item.updated_at ? `<span class="matter-updated">更新于 ${esc(fmt(item.updated_at))}</span>` : ''}
    ${Number(item.source_message_id) ? `<button class="btn" onclick="closeEditor();switchTab('judicialMessages');openJudicialMessage(${Number(item.source_message_id)})">查看原短信</button>` : ''}
    ${Number(item.case_id || 0) ? `<button class="btn" onclick="closeEditor();switchTab('cases');openDetail('cases', ${Number(item.case_id)})">查看案件信息</button>` : ''}
    ${tab === 'appeals' && item.reminder_status ? '' : `<button class="btn primary" onclick="openEditor('${tab}', state.editing.item)">${caseDetailIcon('memo')}编辑</button>`}
  `;
  $('drawerMask').classList.add('show');
  $('drawer').classList.add('show');
  $('drawer').classList.add('detail-mode');
  $('drawer').classList.remove('edit-wide');
  notifyCaseManagerContext(
    item.title || `${tabMeta[tab]?.label || '记录'}详情`,
    currentCaseManagerPageLabel(),
    null
  );
}

let guideContactsPending = false;

function openContactSyncGuide() {
  switchTab('cases');
  guideContactsPending = true;
  if (!$('contactSyncGuideHint')) $('content').insertAdjacentHTML('beforebegin',
    '<div id="contactSyncGuideHint" class="jm-new-banner" role="status">请选择一个案件，将直接定位到「联系与备忘」。</div>');
}

const CASE_DETAIL_ICONS = {
  case: 'M8 6V4.5A1.5 1.5 0 0 1 9.5 3h5A1.5 1.5 0 0 1 16 4.5V6M5 6h14a2.5 2.5 0 0 1 2.5 2.5v9A2.5 2.5 0 0 1 19 20H5a2.5 2.5 0 0 1-2.5-2.5v-9A2.5 2.5 0 0 1 5 6ZM2.5 11a28 28 0 0 0 19 0M12 12.5v2',
  folder: 'M3 9V6a2 2 0 0 1 2-2h4l2.5 2.5H19a2 2 0 0 1 2 2V11M4 9h16a1.5 1.5 0 0 1 1.5 1.7l-1 7.5a2 2 0 0 1-2 1.8h-13a2 2 0 0 1-2-1.8l-1-7.5A1.5 1.5 0 0 1 4 9Z',
  basic: 'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm2 5h8m-8 4h8m-8 4h5',
  clients: 'M5 4.5h14A2.5 2.5 0 0 1 21.5 7v10a2.5 2.5 0 0 1-2.5 2.5H5A2.5 2.5 0 0 1 2.5 17V7A2.5 2.5 0 0 1 5 4.5Zm1 11a3.5 3.5 0 0 1 6 0M11 10a2 2 0 1 1-4 0 2 2 0 1 1 4 0Zm3.5 0H18m-3.5 4H17',
  parties: 'M12.5 8a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0ZM2.5 19c0-6.5 13-6.5 13 0M16 5a3.3 3.3 0 0 1 0 6.5m1 3c3 .4 4.5 2.2 4.5 4.5',
  numbers: 'M10 3 6 21m12-18-4 18M4 9h17M3 15h17',
  contacts: 'M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2ZM2 8h4m-4 8h4m9-6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Zm-6.5 6.5a4.5 4.5 0 0 1 8 0',
  sync: 'M3.5 10a8.6 8.6 0 0 1 15-3.5L21 9m0-5v5h-5m4.5 5a8.6 8.6 0 0 1-15 3.5L3 15m5 0H3v5',
  history: 'M3 4v5h5M3.5 9a9 9 0 1 1 .5 7M12 7v5l3.5 2',
  ledger: 'M6 3h13v18H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Zm-2 14h15M8 3v14m3.5-9H16',
  memo: 'M19 12v6.5a2 2 0 0 1-2 2H5.5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2H12m-3.5 10.5 1-4L18 3a2.12 2.12 0 0 1 3 3l-8.5 8.5-4 1ZM16.5 4.5l3 3',
  notes: 'M12 6v14c-2.5-2-6-2.5-9.5-1V5C6 3.5 9.5 4 12 6Zm0 0c2.5-2 6-2.5 9.5-1v14c-3.5-1.5-7-1-9.5 1'
};

function caseDetailIcon(name) {
  return `<svg class="case-detail-icon" aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${CASE_DETAIL_ICONS[name]}"/></svg>`;
}

function setCaseDrawerTitle(title) {
  const heading = $('drawerTitle');
  const label = document.createElement('span');
  label.className = 'case-drawer-title';
  label.title = label.textContent = title;
  heading.replaceChildren(label);
  if (state.editing?.isNew) return;
  label.insertAdjacentHTML('beforebegin', `<span class="case-drawer-symbol">${caseDetailIcon('case')}</span>`);
  const stage = state.editing?.item?.current_stage;
  if (stage) {
    const badge = document.createElement('span');
    badge.className = 'case-drawer-stage';
    badge.title = badge.textContent = stage;
    heading.append(badge);
  }
}

let caseDetailNavObserver;
let caseDetailNavFrame = 0;

function renderCaseDetailBody(item, folder = null) {
  const body = $('drawerBody');
  const nav = $('caseDetailNav');
  caseDetailNavObserver?.disconnect();
  state.editing.caseNavTop = null;
  state.editing.caseSectionOffset = null;
  nav.replaceChildren();
  nav.classList.remove('glass-ready');
  body.innerHTML = detailHtml('cases', item);
  // An inline edit keeps the same case, its folder contents and any pending load.
  if (folder) $('caseAutomationPanel').replaceWith(folder);
  makeDetailFieldsCopyable(body);
  if (state.editing.isNew) return;

  // Paired phones cannot read desktop files. Omit the section before building
  // its navigation stops. The new-case intake panel has a separate lifecycle.
  const automation = body.querySelector('#caseAutomationPanel');
  if (phoneLan) automation.remove();
  body.querySelectorAll('[data-case-nav]').forEach((section, index) => {
    section.id ||= `case-detail-${index}`;
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = section.dataset.caseNav;
    button.setAttribute('aria-controls', section.id);
    button.className = 'apex-glass-tab';
    if (section.closest('.case-detail-side')) button.classList.add('case-nav-aside');
    button.onclick = () => jumpToCaseSection(button);
    nav.append(button);
  });
  body.addEventListener('scroll', scheduleCaseDetailNav, {passive: true});
  caseDetailNavObserver ||= new ResizeObserver(entries => {
    const viewport = entries.find(entry => entry.target === body);
    if (viewport) body.querySelector('.case-detail-layout')?.style.setProperty('--case-detail-height', `${viewport.contentRect.height}px`);
    const numbers = body.querySelector('#caseNumberScroll');
    if (numbers) syncCaseNumberStep(numbers);
    scheduleCaseDetailNav();
  });
  caseDetailNavObserver.observe(body);
  caseDetailNavObserver.observe(body.querySelector('.case-detail-layout'));
  if (!phoneLan) caseDetailNavObserver.observe(automation);
  caseDetailNavObserver.observe(body.querySelector('.court-activity-panel'));
  scheduleCaseDetailNav();
}

function caseSectionStops(nav = $('caseDetailNav')) {
  const body = $('drawerBody');
  const stops = [...nav.children].filter(button => button.offsetWidth).map(button => ({
    button, section: $(button.getAttribute('aria-controls'))
  }));
  if (!stops.length) return stops;
  const origin = stops[0].section.getBoundingClientRect().top;
  const max = body.scrollHeight - body.clientHeight;
  // 页尾的短卡片无法全部贴顶。为每张卡保留一段滚动距离，点击和手动滚动共用同一组位置。
  const step = Math.min(44, max / (stops.length - 1));
  let limit = max;
  for (let i = stops.length - 1; i >= 0; i--) {
    const stop = stops[i];
    stop.top = Math.max(0, Math.round(Math.min(stop.section.getBoundingClientRect().top - origin, limit)));
    limit = stop.top - step;
  }
  return stops;
}

function activeCaseSection(stops, top) {
  let active = stops[0];
  for (const stop of stops) {
    if (top <= 0 || stop.top > top) break;
    active = stop;
  }
  return active;
}

function markCaseSection({button, section}) {
  const nav = $('caseDetailNav');
  const previous = nav.querySelector('[aria-current="location"]');
  if (previous !== button || !section.hasAttribute('data-case-current')) {
    previous?.removeAttribute('aria-current');
    previous?.classList.remove('active');
    button.setAttribute('aria-current', 'location');
    button.classList.add('active');
    window.updateApexGlassTabs?.(nav);
    $('drawerBody').querySelector('[data-case-current]')?.removeAttribute('data-case-current');
    section.setAttribute('data-case-current', '');
  }
  if (nav.scrollWidth <= nav.clientWidth) return;
  const bounds = nav.getBoundingClientRect();
  const tab = button.getBoundingClientRect();
  if (tab.left < bounds.left || tab.right > bounds.right) {
    nav.scrollLeft += tab.left - bounds.left - (bounds.width - tab.width) / 2;
  }
}

// Contact editing changes the column width. Keep the same section at the
// same viewport offset even when content above it wraps or loads later.
function positionCaseSection(stop, offset = null) {
  const body = $('drawerBody');
  const delta = stop.section.getBoundingClientRect().top - body.getBoundingClientRect().top;
  const top = offset === null ? stop.top : body.scrollTop + delta - offset;
  if (Math.abs(body.scrollTop - top) >= .5) body.scrollTop = top;
  state.editing.caseNavTop = Math.round(body.scrollTop);
  state.editing.caseSectionOffset = offset;
  markCaseSection(stop);
}

function scheduleCaseDetailNav() {
  if (caseDetailNavFrame) return;
  caseDetailNavFrame = requestAnimationFrame(() => {
    caseDetailNavFrame = 0;
    if (state.editing?.tab !== 'cases' || state.editing.isNew || !$('drawer').classList.contains('show')) return;
    const stops = caseSectionStops();
    if (!stops.length) return;
    const body = $('drawerBody');
    const top = Math.round(body.scrollTop);
    // 文件夹可能在跳转后才加载完成。只在用户尚未滚动时保持目标位置。
    if (state.editing.caseNavTop === top) {
      const target = stops.find(stop => stop.button.hasAttribute('aria-current'));
      if (target) {
        positionCaseSection(target, state.editing.caseSectionOffset);
        return;
      }
    }
    state.editing.caseNavTop = null;
    markCaseSection(activeCaseSection(stops, top));
  });
}

function jumpToCaseSection(button) {
  const section = $(button.getAttribute('aria-controls'));
  const toggle = section.querySelector('.record-section-toggle');
  if (toggle && section.classList.contains('collapsed') && section.querySelector('.record-card')) {
    toggleDetailRecordSection(toggle);
  }
  const stop = caseSectionStops().find(entry => entry.button === button);
  const heading = toggle || section.querySelector('h3');
  if (!toggle) heading.tabIndex = -1;
  heading.focus({preventScroll: true});
  positionCaseSection(stop);
}

function openCaseDetailDrawer(item, seriesId = 0) {
  hideCaseFolderMenu(false, true);
  caseDetailLoadSequence += 1;
  resetCaseResearchWorkspace();
  $('drawer')?.classList.remove('case-research-active');
  renderCaseResearchFloatHost();
  setSeriesChildDetailOverlay(Number(seriesId || 0) > 0);
  state.editing = { tab: 'cases', item, mode: 'detail', inlineSection: '', isNew: false, caseNumbersExpanded: false, seriesDetailMappingSeriesId: Number(seriesId || 0) };
  rememberOpenCaseDetail(item, seriesId);
  setCaseDrawerTitle(item.title || '案件详情');
  renderCaseDetailBody(item);
  $('drawerBody').scrollTop = 0;
  $('drawerFoot').innerHTML = `<div class="case-detail-shortcuts">
    ${['ledger', 'memo', 'notes'].map(key => `<button class="btn case-detail-shortcut" type="button" data-research="${key}" aria-expanded="false" aria-controls="caseResearchFloatHost" onclick="toggleCaseResearchWorkspace(${Number(item.id)}, this.dataset.research)">${caseDetailIcon(key)}${caseResearchLabel(key)}</button>`).join('')}
    ${Number(seriesId || 0) ? '<button class="btn case-detail-shortcut" type="button" onclick="openSeriesDetailMappingPanel()">主表字段映射</button>' : ''}
  </div><button class="btn" onclick="closeEditor()">关闭</button>`;
  $('drawerMask').classList.add('show');
  $('drawer').classList.add('show', 'detail-mode');
  $('drawer').classList.remove('edit-wide');
  if (guideContactsPending) {
    guideContactsPending = false;
    $('contactSyncGuideHint')?.remove();
    const contacts = $('caseDetailNav').querySelector('[aria-controls="case-detail-contacts"]');
    if (contacts) requestAnimationFrame(() => {
      if (contacts.offsetWidth && $('drawer').classList.contains('show')) jumpToCaseSection(contacts);
    });
  }
  if (!phoneLan) loadCaseAutomationPanel(Number(item.id));
  notifyCaseManagerContext(item.title || '案件详情', currentCaseManagerPageLabel(), { id: item.id, title: item.title });
}

function setSeriesChildDetailOverlay(active) {
  const enabled = !!active;
  $('drawerMask')?.classList.toggle('series-child-detail-overlay', enabled);
  $('drawer')?.classList.toggle('series-child-detail-overlay', enabled);
  $('caseResearchFloatHost')?.classList.toggle('series-child-detail-overlay', enabled);
}

function openNewCaseDetail() {
  caseDetailLoadSequence += 1;
  clearContractWorkspaceChrome();
  forgetOpenCaseDetail();
  setSeriesChildDetailOverlay(false);
  resetCaseResearchWorkspace();
  renderCaseResearchFloatHost();
  const item = {
    title: '', case_type: '', current_stage: '', court_contact: '', party_contact: '', memo: '',
    parties: [], case_numbers: [], todos: [], hearings: [], preservations: [], appeals: [], audit_logs: []
  };
  state.editing = { tab: 'cases', item, mode: 'detail', inlineSection: '', isNew: true, caseNumbersExpanded: false };
  $('drawerFoot').innerHTML = `<button class="btn" onclick="closeEditor()">关闭</button>`;
  $('drawerMask').classList.add('show');
  $('drawer').classList.add('show', 'detail-mode');
  $('drawer').classList.remove('edit-wide');
  renderOpenCaseDetail();
  notifyCaseManagerContext('新建案件', currentCaseManagerPageLabel());
}

function resetCaseResearchWorkspace() {
  state.caseResearch?.imaLoad?.abort();
  $('caseImaReader')?.close();
  state.caseResearch = { caseId: 0, section: '', projectId: 0, data: null, loading: false, query: '', sideExpanded: true };
}

function caseResearchLabel(section) {
  return section === 'notes' ? '阅读笔记' : section === 'memo' ? '案件备忘录' : '案件台账';
}

// Keep local answer references out of article notes, phone snapshots and Excel exports.
const caseImaLocal = !phoneLan && ['127.0.0.1','localhost','[::1]'].includes(location.hostname);
const caseImaEvents = caseImaLocal && window.BroadcastChannel ? new BroadcastChannel('apex:ima-case-notes') : null;
if (caseImaEvents) caseImaEvents.onmessage = event => {
  if (event.data === 'refresh') refreshCaseImaNotes();
};

async function caseImaRequest(op, caseId, recordId, signal) {
  const response = await fetch('/api/workbuddy/tasks/ima-cases', {
    method:'POST', cache:'no-store', signal,
    headers:{'X-Stella-Tasks':'1','Content-Type':'application/json'},
    body:JSON.stringify({op,case_id:caseId,record_id:recordId})
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) throw Object.assign(new Error(data?.detail || '暂时无法读取本机 ima 问答。'), {status:response.status});
  return data;
}

async function refreshCaseImaNotes() {
  const research = state.caseResearch;
  if (!caseImaLocal || isOfflineReadonly() || research.section !== 'notes' || !research.data) return;
  research.imaLoad?.abort();
  const hadLinks = !!(research.imaNotes?.length || research.imaError);
  const request = research.imaLoad = new AbortController();
  try {
    const data = await caseImaRequest('list', research.caseId, undefined, request.signal);
    if (request.signal.aborted || state.caseResearch !== research) return;
    research.imaNotes = data.items.map(row => ({
      imaRecord:row.record_id, title:row.ima_question || 'ima 知识检索',
      content:row.ima_paths.join('、'), books:row.ima_paths.map(p => p.split(' / ').at(-1)).join('、'), created_at:row.created_at
    }));
    research.imaError = '';
  } catch (error) {
    if (request.signal.aborted || state.caseResearch !== research) return;
    research.imaNotes = [];
    research.imaError = error.status === 403 ? '' : 'ima 问答加载失败';
  }
  if (!hadLinks && !research.imaNotes.length && !research.imaError) return;
  const results = $('caseResearchTimelineResults');
  if (!results) return;
  const html = caseResearchEntriesHtml();
  if (html !== results.innerHTML) results.innerHTML = html;
  const exportBtn = $('caseResearchFloatHost')?.querySelector('[data-notes-export]');
  if (exportBtn) {
    exportBtn.disabled = !!research.imaNotes.length && !research.data.notes.length;
    exportBtn.title = research.imaNotes.length ? '仅导出文章笔记，ima 问答保留在本机' : '';
  }
}

function caseImaEntryHtml(item) {
  const query = item.title, books = item.books;
  return `<article class="case-research-entry case-ima-note" data-ima-record="${esc(item.imaRecord)}">
    <div class="case-research-entry-head"><span>ima 问答</span><time>${esc(fmt(item.created_at))}</time></div>
    <strong>${esc(query)}</strong>${books ? `<p title="${esc(item.content)}">${esc(books)}</p>` : ''}
    <div class="case-research-entry-actions">
      <button type="button" class="case-ima-open" aria-label="打开问答 · ${esc(query)}" onclick="openCaseImaNote(this)">打开问答 ↗</button>
      <button type="button" onclick="confirmUnlinkCaseImaNote(this)">解除关联</button>
    </div>
  </article>`;
}

function openCaseImaNote(button) {
  const record = button.closest('[data-ima-record]').dataset.imaRecord;
  const research = state.caseResearch;
  if (!caseImaLocal || $('caseImaReader') || !research.imaNotes?.some(row => row.imaRecord === record)) return;
  const panel = document.createElement('dialog'), frame = document.createElement('iframe');
  panel.id = 'caseImaReader';
  frame.title = 'ima 问答与原文';
  panel.setAttribute('aria-label', frame.title);
  // Pass an exact, in-memory read operation. No question, ID or answer in URLs or web storage.
  frame.stellaImaNote = {
    read:async signal => {
      try { return await caseImaRequest('open', research.caseId, record, signal); }
      catch (error) {
        if (error.status === 404 && state.caseResearch === research) refreshCaseImaNotes();
        throw error;
      }
    },
    close:() => panel.close()
  };
  frame.onload = () => {
    if (!panel.open) return;
    if (!frame.contentDocument?.querySelector('.ima-case-reader[open]')) {
      panel.close(); toast('请刷新后重新打开 ima 问答。');
    } else frame.focus();
  };
  panel.onclose = () => {
    frame.stellaImaNote = null;
    panel.remove();
    if (state.caseResearch === research) button.focus({preventScroll:true});
  };
  frame.src = '/static/ima-case-reader.html';
  panel.append(frame);
  document.body.append(panel);
  panel.showModal();
}

function confirmUnlinkCaseImaNote(button) {
  const record = button.closest('[data-ima-record]').dataset.imaRecord;
  const research = state.caseResearch;
  const item = research.imaNotes?.find(row => row.imaRecord === record);
  if (!item || !requireOnlineAction()) return;
  caseEntryReturnFocus = button;
  const modal = ensureCaseResearchTimelineModal();
  modal.innerHTML = `<section class="case-timeline-modal" role="dialog" aria-modal="true" aria-labelledby="caseImaUnlinkTitle">
    <header class="case-timeline-modal-head"><div><small id="caseImaUnlinkTitle">解除案件关联</small></div>
      <button class="case-timeline-modal-close" type="button" onclick="closeCaseResearchTimelineModal()" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button></header>
    <div class="case-timeline-modal-body"><p>${esc(item.title)}</p><p>只从当前案件移除入口。最近提问中的问答和其他案件的关联都会保留。</p></div>
    <footer class="case-timeline-modal-foot"><span></span><div>
      <button class="btn" type="button" onclick="closeCaseResearchTimelineModal()">取消</button>
      <button class="btn primary" type="button">解除关联</button></div></footer>
    </section>`;
  const confirm = modal.querySelector('.primary');
  confirm.onclick = async () => {
    if (state.caseResearch !== research) return;
    confirm.disabled = true;
    try {
      await caseImaRequest('unlink', research.caseId, record);
      caseImaEvents?.postMessage('refresh');
      if (state.caseResearch !== research) return;
      if (confirm.isConnected) closeCaseResearchTimelineModal();
      refreshCaseImaNotes();
      toast('已解除关联，原问答仍保留在最近提问中');
    } catch (error) { toast(error.message || '解除关联失败'); }
    finally { confirm.disabled = false; }
  };
  modal.classList.add('show');
  document.body.classList.add('case-memo-modal-open');
  modal.querySelector('.case-timeline-modal-close').focus();
}

function caseResearchItems() {
  const data = state.caseResearch.data || {};
  if (state.caseResearch.section === 'notes') return [...(state.caseResearch.imaNotes || []), ...(data.notes || [])];
  return state.caseResearch.section === 'memo' ? (data.memo_entries || []) : (data.ledgers || []);
}

function caseResearchFilteredItems() {
  const query = String(state.caseResearch.query || '').trim().toLowerCase();
  if (!query) return caseResearchItems();
  return caseResearchItems().filter(item => [item.imaRecord ? 'ima 问答' : '', item.title, item.content, item.selected_text, item.happened_at, item.created_at, item.updated_at]
    .join(' ').toLowerCase().includes(query));
}

function caseResearchEntriesHtml() {
  const items = caseResearchFilteredItems();
  const label = caseResearchLabel(state.caseResearch.section);
  if (state.caseResearch.section === 'notes') {
    const retry = state.caseResearch.imaError ? '<button class="btn" type="button" onclick="refreshCaseImaNotes()">重新加载 ima 问答</button>' : '';
    return retry + (items.length ? `<div class="case-research-timeline">${items.map(item => item.imaRecord ? caseImaEntryHtml(item) : `<article class="case-research-entry case-reading-note" tabindex="0" role="button" aria-label="查看笔记：${esc(item.title)}" onclick="openCaseReadingNoteView(${Number(item.id)})" onkeydown="if(event.target===this && (event.key==='Enter'||event.key===' ')){event.preventDefault();openCaseReadingNoteView(${Number(item.id)})}"><div class="case-research-entry-head"><strong>${esc(item.title)}</strong><time>${esc(dateOnly(item.created_at))}</time></div><p>${esc(item.content.length > 220 ? item.content.slice(0,220)+'…' : item.content)}</p>${item.selected_text ? `<p>${esc(item.selected_text.length > 220 ? item.selected_text.slice(0,220)+'…' : item.selected_text)}</p>` : ''}<div class="case-research-entry-actions"><button type="button" onclick="event.stopPropagation();openCaseReadingNoteView(${Number(item.id)})">查看</button><button type="button" onclick="event.stopPropagation();openCaseReadingNoteSource(${Number(item.id)})">跳转原文</button><button class="danger" type="button" onclick="event.stopPropagation();confirmUnlinkCaseReadingNote(${Number(item.id)})">删除</button></div></article>`).join('')}</div>` : '<div class="case-research-empty">暂无匹配的阅读笔记</div>');
  }
  if (!items.length) {
    const hasQuery = String(state.caseResearch.query || '').trim();
    return `<div class="case-research-empty">${hasQuery ? `未找到匹配的${label}` : `暂无${label}，可点击右上角“新增”记录案件进展。`}</div>`;
  }
  return `<div class="case-research-timeline">${items.map(item => {
    const text = window.ApexCaseRecordEditor?.text?.(item.content) ?? String(item.content || '');
    const preview = item.has_calculation ? text.split('\n').find(line => line.trim()) || '' : text;
    const brief = preview.length > 220 ? `${preview.slice(0, 220)}…` : preview;
    const sourceMessage = state.caseResearch.section === 'ledger' && Number(item.source_message_id) > 0;
    return `<article class="case-research-entry">
      <div class="case-research-entry-head"><strong>${esc(item.title || `未命名${label.replace('案件', '')}`)}</strong><time>${esc(dateOnly(item.happened_at || item.created_at))}</time></div>
      <p>${item.has_calculation ? esc(brief).replace(/　+/g, '<br>') : esc(brief)}</p>
      <div class="case-research-entry-actions">
        <button type="button" ${sourceMessage ? 'title="查看原司法短信"' : ''} onclick="openCaseResearchEntryView(${Number(item.id)})">查看</button>
        ${item.has_calculation ? `<button type="button" onclick="openCaseMemoCalculation(${Number(item.id)})">打开计算工具</button>` : ''}
        <button type="button" onclick="syncCaseRecordTodo(${Number(item.id)}, this)">同步到待办</button>
        <button type="button" onclick="openCaseResearchEntryEditor(${Number(item.id)})">修改</button>
        <button class="danger" type="button" onclick="deleteCaseResearchEntry(${Number(item.id)})">删除</button>
      </div>
    </article>`;
  }).join('')}</div>`;
}

function openCaseMemoCalculation(memoId) {
  if (parent !== window) {
    parent.postMessage({type: 'apex:open-calculator-memo', version: 1, memoId}, location.origin);
  } else {
    location.href = `/interest-calculator?memo=${memoId}`;
  }
}

window.addEventListener('message', event => {
  if (event.origin !== location.origin || event.source !== parent ||
      event.data?.type !== 'apex:calculator-memo-saved' || event.data.version !== 1) return;
  if (state.caseResearch.section === 'memo' && Number(state.caseResearch.caseId) === event.data.caseId) {
    reloadCaseResearchWorkspace().catch(error => toast(error.message || "备忘录刷新失败"));
  }
  scheduleCaseOfflineSnapshot(true, 3000);
});

async function syncCaseRecordTodo(id, button) {
  if (!requireOnlineAction() || button.disabled) return;
  const caseId = Number(state.caseResearch.caseId), kind = state.caseResearch.section;
  button.disabled = true;
  const original = button.textContent;
  button.textContent = '正在同步…';
  try {
    const result = await api(`/api/case-manager/cases/${caseId}/records/${kind}/${id}/todo`, {method:'POST'});
    if (!result.existing) {
      scheduleCaseOfflineSnapshot(true, 3000);
      loadDashboard().catch(error => toast(error.message || '待办数量刷新失败'));
    }
    toast(result.completed ? '该记录对应的待办已完成' : result.existing ? '该记录已同步到待办' : result.fallback ? '已同步到待办，标题取自记录，请按需修改' : '已同步到待办');
  } catch (error) { toast(error.message || '同步失败，请重试'); }
  finally { button.disabled = false; button.textContent = original; }
}

function caseResearchWorkspaceHtml(item) {
  const research = state.caseResearch;
  const label = caseResearchLabel(research.section);
  const head = `<header class="case-research-workspace-head">
    <h3>${label}</h3>
    <button type="button" class="case-research-close" onclick="closeCaseResearchWorkspace()" aria-label="关闭${label}"><i class="apex-close-icon" aria-hidden="true"></i></button>
    ${research.loading ? '' : `<div class="case-research-workspace-actions">
      <button class="btn" type="button" data-notes-export onclick="exportCaseResearchEntries()">导出 Excel</button>
      ${research.section === 'notes' ? '' : `<button class="btn primary" type="button" onclick="openCaseResearchEntryEditor()">新增${research.section === 'memo' ? '备忘录' : '台账'}</button>`}
    </div>`}
  </header>`;
  if (research.loading) {
    return `<section class="case-research-workspace">${head}<div class="case-research-empty">正在读取${label}…</div></section>`;
  }
  const error = research.error ? `<div class="case-research-empty">${esc(research.error)}</div>` : '';
  return `<section class="case-research-workspace" aria-label="${label}">
    ${head}
    <div class="case-research-workspace-body">
      <label class="case-research-search">
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true"><circle cx="6.5" cy="6.5" r="4.7" stroke="currentColor" stroke-width="1.5"/><path d="M10.2 10.2L14 14" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>
        <input id="caseResearchSearch" type="search" value="${esc(research.query)}" placeholder="检索标题、内容或日期" oninput="setCaseResearchSearch(this.value)">
        <button type="button" onclick="setCaseResearchSearch(''); $('caseResearchSearch').focus()" ${research.query ? '' : 'hidden'}>清除</button>
      </label>
      <div class="case-research-timeline-results" id="caseResearchTimelineResults">${error || caseResearchEntriesHtml()}</div>
    </div>
  </section>`;
}

function refreshCaseResearchWorkspace() {
  if (state.editing?.tab !== 'cases' || !state.editing?.item) return;
  $('drawer')?.classList.toggle('case-research-active', !!state.caseResearch.section);
  renderCaseResearchFloatHost();
}

function renderCaseResearchFloatHost() {
  const host = $('caseResearchFloatHost');
  if (!host) return;
  const show = state.editing?.tab === 'cases' && !!state.caseResearch.section && !!state.editing?.item;
  const focusCard = show && (host.contains(document.activeElement) || document.activeElement?.matches('[data-research]'));
  host.classList.toggle('show', show);
  $('drawerFoot')?.querySelectorAll('[data-research]').forEach(button => {
    button.setAttribute('aria-expanded', String(show && button.dataset.research === state.caseResearch.section));
  });
  host.innerHTML = show ? caseResearchWorkspaceHtml(state.editing.item) : '';
  if (focusCard) host.querySelector('.case-research-close').focus({preventScroll: true});
}

function showPhoneCaseRecords(id, section) {
  if (section === 'notes') return false;
  if (globalThis.StellaOfflineView?.openOfflineCase(id, section)) return true;
  // The LAN listener shares these records via the case snapshot only.
  if (!phoneLan) return false;
  if (!window.top.StellaOfflineView?.openCase(id, section, true)) {
    toast('手机上暂未同步到这类记录');
  }
  return true;
}

async function openCaseResearchWorkspace(caseId, section) {
  const id = Number(caseId || 0);
  if (!id) return toast('当前案件无法打开案件台账');
  const target = section === 'notes' ? 'notes' : section === 'memo' ? 'memo' : 'ledger';
  if (showPhoneCaseRecords(id, target)) return;
  if (state.editing?.tab !== 'cases' || Number(state.editing?.item?.id) !== id) {
    return openCaseResearchShortcut(id, target);
  }
  state.caseResearch?.imaLoad?.abort();
  const research = state.caseResearch = { caseId: id, section: target, projectId: 0, data: null, loading: true, error: '', query: '', sideExpanded: true };
  refreshCaseResearchWorkspace();
  try {
    const data = target === 'notes' ? {notes: await api(`/api/case-reading-notes/${id}`)} : await api(`/api/case-research/cases/${id}`);
    if (state.caseResearch !== research) return;
    state.caseResearch.data = data;
    state.caseResearch.projectId = Number(data.project?.id || data.case?.project_id || 0);
    state.caseResearch.loading = false;
    refreshCaseResearchWorkspace();
    if (target === 'notes') refreshCaseImaNotes();
  } catch (e) {
    if (state.caseResearch !== research) return;
    state.caseResearch.loading = false;
    state.caseResearch.error = e.message || `${caseResearchLabel(target)}加载失败`;
    refreshCaseResearchWorkspace();
  }
}

function toggleCaseResearchWorkspace(caseId, section) {
  const id = Number(caseId || 0);
  const target = section === 'notes' ? 'notes' : section === 'memo' ? 'memo' : 'ledger';
  if (Number(state.caseResearch.caseId) === id && state.caseResearch.section === target) {
    closeCaseResearchWorkspace();
    return;
  }
  openCaseResearchWorkspace(id, target);
}

async function openCaseResearchShortcut(caseId, section) {
  const id = Number(caseId || 0);
  if (!id) return toast('当前案件无法打开案件台账');
  const target = section === 'notes' ? 'notes' : section === 'memo' ? 'memo' : 'ledger';
  if (showPhoneCaseRecords(id, target)) return;
  if (state.editing?.tab === 'cases' && Number(state.editing?.item?.id) === id) {
    return openCaseResearchWorkspace(id, target);
  }
  const series = state.seriesWorkspace;
  const seriesId = Number(series?.id || 0);
  if (seriesId) {
    try {
      const child = isOfflineReadonly()
        ? (series.children || []).find(item => Number(item.id) === id)
        : await api(`/api/case-manager/series/${seriesId}/children/${id}`);
      if (child) {
        openCaseDetailDrawer(applySeriesDetailMappings(child, series), seriesId);
        return openCaseResearchWorkspace(id, target);
      }
    } catch (error) {
      toast(error.message || '子案详情加载失败');
      return;
    }
  }
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({ type: 'openCaseResearch', caseId: id, section: target }, location.origin);
    return;
  }
  location.href = `/?open_case_research=${id}&section=${target}`;
}

function closeCaseResearchWorkspace() {
  if (!state.caseResearch.section) return;
  const trigger = $('drawerFoot')?.querySelector('[data-research][aria-expanded="true"]');
  resetCaseResearchWorkspace();
  refreshCaseResearchWorkspace();
  trigger?.focus({preventScroll: true});
}

function setCaseResearchSearch(value) {
  state.caseResearch.query = String(value || '');
  const results = $('caseResearchTimelineResults');
  if (results) results.innerHTML = caseResearchEntriesHtml();
  const clear = $('caseResearchFloatHost')?.querySelector('.case-research-search button');
  if (clear) clear.hidden = !state.caseResearch.query;
  const input = $('caseResearchSearch');
  if (input && input.value !== state.caseResearch.query) input.value = state.caseResearch.query;
}

function exportCaseResearchEntries() {
  const id = Number(state.caseResearch.caseId || 0);
  if (!id) return;
  if (state.caseResearch.section === 'notes') {
    ApexDownloads.downloadURL(`/api/case-reading-notes/${id}/export`,'',{category:'ai',source:'案件阅读笔记'});
    return;
  }
  const endpoint = state.caseResearch.section === 'memo' ? 'memo-entries' : 'ledgers';
  ApexDownloads.downloadURL(`/api/case-research/cases/${id}/${endpoint}/export`,'',{category:'ai',source:'案件研究'});
}

function openCaseReadingNoteSource(noteId) {
  const item = caseResearchItems().find(row => Number(row.id) === Number(noteId));
  if (!item) return toast('笔记不存在');
  closeCaseResearchTimelineModal();
  if (window.parent !== window) {
    window.parent.postMessage({type:'apex:open-case-reading-note', version:1, caseId:Number(state.caseResearch.caseId), articleId:Number(item.article_id), noteId:Number(item.id)}, location.origin);
  } else {
    location.href = `/?open_reading_article=${Number(item.article_id)}&open_reading_note=${Number(item.id)}`;
  }
}

function openCaseReadingNoteView(noteId) {
  const item = caseResearchItems().find(row => Number(row.id) === Number(noteId));
  if (!item) return toast('笔记不存在');
  if (!caseEntryReturnFocus) caseEntryReturnFocus = document.activeElement;
  const modal = ensureCaseResearchTimelineModal();
  modal.innerHTML = `<section class="case-timeline-modal" role="dialog" aria-modal="true" aria-labelledby="caseReadingNoteTitle"><header class="case-timeline-modal-head"><div><small>阅读笔记</small><span class="case-entry-mode">查看笔记</span></div><button class="case-timeline-modal-close" type="button" onclick="closeCaseResearchTimelineModal()" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button></header><div class="case-timeline-modal-body case-reading-note-detail"><h3 id="caseReadingNoteTitle">${esc(item.title)}</h3><p class="case-reading-note-date">${esc(dateOnly(item.created_at))}</p><h4>笔记内容</h4><p>${esc(item.content)}</p>${item.selected_text ? `<h4>原文摘录</h4><p>${esc(item.selected_text)}</p>` : ''}</div><footer class="case-timeline-modal-foot"><span></span><div><button class="btn" type="button" onclick="closeCaseResearchTimelineModal()">关闭</button><button class="btn primary" type="button" onclick="openCaseReadingNoteSource(${Number(item.id)})">跳转原文</button></div></footer></section>`;
  modal.classList.add('show');
  document.body.classList.add('case-memo-modal-open');
  modal.querySelector('.case-timeline-modal-close')?.focus();
}

function confirmUnlinkCaseReadingNote(noteId) {
  if (!requireOnlineAction()) return;
  if (!caseEntryReturnFocus) caseEntryReturnFocus = document.activeElement;
  const modal = ensureCaseResearchTimelineModal();
  modal.innerHTML = `<section class="case-timeline-modal" role="dialog" aria-modal="true" aria-labelledby="unlinkReadingNoteTitle"><header class="case-timeline-modal-head"><div><small id="unlinkReadingNoteTitle">删除案件阅读笔记</small></div><button class="case-timeline-modal-close" type="button" onclick="closeCaseResearchTimelineModal()" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button></header><div class="case-timeline-modal-body"><p>确定从当前案件移除此笔记？原始阅读笔记及其与其他案件的关联会保留。</p></div><footer class="case-timeline-modal-foot"><span></span><div><button class="btn" type="button" onclick="closeCaseResearchTimelineModal()">取消</button><button class="btn primary" type="button" onclick="unlinkCaseReadingNote(${Number(noteId)}, this)">确认删除</button></div></footer></section>`;
  modal.classList.add('show'); document.body.classList.add('case-memo-modal-open');
  modal.querySelector('.case-timeline-modal-close')?.focus();
}

async function unlinkCaseReadingNote(noteId, button) {
  const caseId = Number(state.caseResearch.caseId);
  button.disabled = true;
  try {
    await api(`/api/case-reading-notes/${caseId}/${Number(noteId)}`, {method:'DELETE'});
    closeCaseResearchTimelineModal();
    if (state.caseResearch.caseId === caseId && state.caseResearch.section === 'notes') await reloadCaseResearchWorkspace();
    toast('已从当前案件移除笔记');
  } catch (error) { toast(error.message || '删除失败'); }
  finally { button.disabled = false; }
}

let caseEntryDialog = null;
let caseEntryReturnFocus = null;

function ensureCaseResearchTimelineModal() {
  let modal = $('caseResearchTimelineModal');
  if (modal) return modal;
  modal = document.createElement('div');
  modal.id = 'caseResearchTimelineModal';
  modal.className = 'case-timeline-modal-mask case-entry-modal';
  modal.onclick = event => { if (event.target === modal) closeCaseResearchTimelineModal(); };
  modal.addEventListener('keydown', event => {
    if (event.key === 'Escape') { event.stopPropagation(); closeCaseResearchTimelineModal(); }
    if (event.key !== 'Tab') return;
    const focusable = [...modal.querySelectorAll('button:not(:disabled),input:not([hidden]):not(:disabled),textarea:not(:disabled),a[href],.case-calculation-content,.case-calculation-table')].filter(el => el.getClientRects().length);
    const first = focusable[0], last = focusable[focusable.length - 1];
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
  });
  document.body.appendChild(modal);
  return modal;
}

function closeCaseResearchTimelineModal() {
  if (caseEntryDialog?.saving) return;
  $('caseResearchTimelineModal')?.classList.remove('show');
  document.body.classList.remove('case-memo-modal-open');
  caseEntryDialog = null;
  caseEntryReturnFocus?.focus?.();
  caseEntryReturnFocus = null;
}

function caseEntryType(section = state.caseResearch.section) {
  return section === 'memo' ? 'memo-entries' : 'ledgers';
}

function renderCaseEntryResources() {
  const dialog = caseEntryDialog, host = $('caseEntryResources');
  if (!dialog || !host) return;
  const items = dialog.resources;
  host.innerHTML = `<div class="case-entry-resources-head"><h4>文件与文件夹 <span>${items.length || ''}</span></h4><div class="case-entry-resource-tools">
    <button class="btn" type="button" ${dialog.editing ? '' : 'disabled'} onclick="document.getElementById('caseEntryFileInput').click()">添加文件</button>
    <button class="btn" type="button" ${dialog.editing && dialog.localAvailable ? '' : 'disabled'} onclick="chooseCaseEntryLocal('file',this)">绑定文件</button>
    <button class="btn" type="button" ${dialog.editing && dialog.localAvailable ? '' : 'disabled'} onclick="chooseCaseEntryLocal('folder',this)">绑定文件夹</button>
  </div></div><input type="file" id="caseEntryFileInput" multiple hidden onchange="addCaseEntryFiles(this)">
  <p class="case-entry-resource-hint">${dialog.loading ? '正在读取附件…' : dialog.error ? esc(dialog.error) : dialog.editing ? '上传文件随记录保存；本地绑定保留原位置。单文件 ≤ 50 MB。' : '上传附件可下载，本地绑定可在本机打开。'}${!dialog.localAvailable && !dialog.loading ? ' 本地绑定仅支持本机 Stella。' : ''}</p>
  <div class="case-entry-resource-list">${items.map((item, index) => `<article class="case-entry-resource-row"><span class="case-entry-resource-icon" aria-hidden="true">${item.kind === 'folder' ? '▤' : '↗'}</span><div class="case-entry-resource-info"><strong title="${esc(item.name)}">${esc(item.name)}</strong><small title="${esc(item.path || '')}">${esc(item.path || (item.file ? '待上传 · 保存后可下载' : '已上传附件'))}${item.exists === false ? ' · 原位置不可用' : ''}</small></div>${item.id && item.exists !== false ? `<button class="btn" type="button" onclick="openCaseEntryResource(${index})">${item.kind === 'upload' ? '下载' : '打开'}</button>` : ''}${`<button ${dialog.editing ? '' : 'disabled'} class="btn case-entry-resource-remove" type="button" aria-label="${item.kind === 'upload' ? '移除附件' : '解除绑定'}：${esc(item.name)}" onclick="removeCaseEntryResource(${index})">${item.kind === 'upload' ? '移除' : '解绑'}</button>`}</article>`).join('') || '<div class="case-entry-resource-empty">尚未添加文件或绑定本地位置</div>'}</div>`;
  const save = $('caseEntrySave');
  if (save) save.disabled = dialog.loading || !!dialog.error || dialog.saving;
}

function renderCaseCalculationDetails(content) {
  const lines = content.split('\n');
  const headerIndex = lines.findIndex(line => line.startsWith('利息计算基数（元） | 起息日 | 止息日 |'));
  if (headerIndex < 0) return `<pre>${esc(content.replace(/　+/g, '\n'))}</pre>`;
  const headings = lines[headerIndex].split(' | ');
  const rows = lines.slice(headerIndex + 1).filter(line => line.trim()).map(line => {
    const cells = line.split(' | ');
    if (cells.length < headings.length) return `<tr><td colspan="${headings.length}">${esc(line)}</td></tr>`;
    if (/^\d+\.\d{6,}%$/.test(cells[4])) cells[4] = `${Number(cells[4].slice(0, -1)).toFixed(5)}%`;
    return `<tr>${cells.slice(0, headings.length).map((cell, index) =>
      `<td>${esc(cell)}${index === 0 && cells[headings.length] ? `<small>${esc(cells[headings.length])}</small>` : ''}</td>`).join('')}</tr>`;
  }).join('');
  return `<pre>${esc(lines.slice(0, headerIndex).join('\n').trimEnd().replace(/　+/g, '\n'))}</pre>
    <div class="case-calculation-table" tabindex="0" role="region" aria-label="利息明细表">
      <table><thead><tr>${headings.map(heading => `<th scope="col">${esc(heading)}</th>`).join('')}</tr></thead>
      <tbody>${rows}</tbody></table>
    </div>`;
}

async function showCaseEntryDialog(entryId, editing, savedPosition = null) {
  const item = caseResearchItems().find(entry => Number(entry.id) === Number(entryId));
  if (entryId && !item) return;
  if (editing && !requireOnlineAction()) return;
  const previous = caseEntryDialog;
  const sameEntry = previous && previous.entryId === Number(entryId) && previous.caseId === Number(state.caseResearch.caseId) && previous.section === state.caseResearch.section;
  const position = savedPosition || (sameEntry ? window.ApexCaseRecordEditor?.capture?.($('caseResearchEntryContent')) : null);
  const dialog = { entryId: Number(entryId), editing, section: state.caseResearch.section,
    projectId: Number(state.caseResearch.projectId), caseId: Number(state.caseResearch.caseId), updatedAt: item?.updated_at,
    resources: [], loading: !!entryId, localAvailable: previous?.localAvailable ?? ['localhost','127.0.0.1','[::1]'].includes(location.hostname), error: '', saving: false };
  if (!previous && !caseEntryReturnFocus) caseEntryReturnFocus = document.activeElement;
  caseEntryDialog = dialog;
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth()+1).padStart(2,'0')}-${String(now.getDate()).padStart(2,'0')}`;
  const label = caseResearchLabel(dialog.section), modal = ensureCaseResearchTimelineModal();
  const calculationPreview = !editing && item?.has_calculation && !/<[a-z][^>]*>/i.test(item.content || '');
  modal.innerHTML = `<section class="case-timeline-modal${calculationPreview ? ' case-calculation-detail' : ''}" role="dialog" aria-modal="true" aria-labelledby="caseEntryDialogLabel">
    <header class="case-timeline-modal-head"><div><small id="caseEntryDialogLabel">${label}</small><span class="case-entry-mode">${editing ? (entryId ? '编辑记录' : '新建记录') : '查看记录'}</span></div><button class="case-timeline-modal-close" type="button" onclick="closeCaseResearchTimelineModal()" aria-label="关闭"><i class="apex-close-icon" aria-hidden="true"></i></button></header>
    <fieldset class="case-entry-fields" id="caseEntryFields"><div class="case-timeline-modal-body">
      <div class="case-entry-meta"><label class="case-entry-title"><span class="sr-only">标题</span><input id="caseResearchEntryTitle" aria-label="${label}标题" value="${esc(item?.title || '')}" placeholder="未命名${label.replace('案件','')}" ${editing ? '' : 'readonly'}></label>
      <label class="case-entry-date"><span>记录日期</span><input id="caseResearchEntryDate" aria-label="记录日期" type="date" value="${esc(dateOnly(item?.happened_at || item?.created_at || today))}" ${editing ? '' : 'disabled'}></label></div>
      ${calculationPreview ? `<div class="case-calculation-content" tabindex="0" role="region" aria-label="计算明细">${renderCaseCalculationDetails(item.content || '')}</div>` :
      `<div class="case-entry-content"><span class="sr-only">内容</span><textarea id="caseResearchEntryContent" aria-label="${label}内容" placeholder="记录事实进展、沟通结论与下一步安排…" ${editing ? '' : 'readonly'}>${esc(item?.content || '')}</textarea></div>`}
      <section id="caseEntryResources" class="case-entry-resources" aria-label="文件与文件夹"></section>
    </div></fieldset>
    <footer class="case-timeline-modal-foot"><span id="caseEntrySaveStatus" role="status" aria-live="polite">${editing ? '修改将在保存后生效' : '案件工作记录'}</span><div>${!editing && item?.has_calculation ? `<button class="btn" type="button" onclick="openCaseMemoCalculation(${Number(entryId)})">打开计算工具</button>` : ''}<button class="btn" type="button" onclick="${editing && entryId ? `openCaseResearchEntryView(${Number(entryId)})` : 'closeCaseResearchTimelineModal()'}">${editing ? '取消' : '关闭'}</button><button id="caseEntrySave" class="btn primary" type="button" onclick="${editing ? `saveCaseResearchEntry(${Number(entryId)})` : `openCaseResearchEntryEditor(${Number(entryId)})`}">${editing ? '保存' : '编辑'}</button></div></footer>
  </section>`;
  modal.classList.add('show');
  document.body.classList.add('case-memo-modal-open');
  renderCaseEntryResources();
  if (!calculationPreview) window.ApexCaseRecordEditor?.mount($('caseResearchEntryContent'), {editing, position, titleInput:$('caseResearchEntryTitle'), key:`${dialog.caseId}-${dialog.section}-${entryId || 'new'}`});
  (editing ? $('caseResearchEntryTitle') : modal.querySelector('.case-timeline-modal-close'))?.focus();
  if (!dialog.loading) return;
  try {
    const result = await api(`/api/case-research/${caseEntryType(dialog.section)}/${entryId}/resources`, {bypassOffline:true});
    if (caseEntryDialog !== dialog) return;
    dialog.resources = result.items || [];
    dialog.localAvailable = !!result.local_available;
  } catch (error) {
    if (caseEntryDialog !== dialog) return;
    dialog.error = `附件读取失败：${error.message}。请关闭后重试。`;
  }
  if (caseEntryDialog !== dialog) return;
  dialog.loading = false;
  renderCaseEntryResources();
  if (!calculationPreview) window.ApexCaseRecordEditor?.restore?.($('caseResearchEntryContent'),position);
}

function openCaseResearchEntryEditor(entryId = 0) { return showCaseEntryDialog(entryId, true); }
function openCaseResearchEntryView(entryId) {
  if (state.caseResearch.section === 'ledger' && !isOfflineReadonly()) {
    const entry = caseResearchItems().find(item => Number(item.id) === Number(entryId));
    const messageId = Number(entry?.source_message_id || 0);
    if (messageId > 0) {
      closeCaseResearchTimelineModal();
      closeEditor();
      switchTab('judicialMessages');
      return openJudicialMessage(messageId).then(() => { $('drawerBody').scrollTop = 0; });
    }
  }
  return showCaseEntryDialog(entryId, false);
}

function addCaseEntryFiles(input) {
  const dialog = caseEntryDialog;
  if (!dialog?.editing || dialog.saving || dialog.loading || dialog.error) return;
  const files = [...input.files];
  const total = [...dialog.resources.filter(item => item.file).map(item => item.file), ...files].reduce((sum,file) => sum+file.size,0);
  if (dialog.resources.length + files.length > 40 || files.some(file => file.size > 50*1024*1024) || total > 100*1024*1024) {
    input.value = ''; return toast('每条记录最多 40 项；单文件最多 50 MB，本次上传总计最多 100 MB');
  }
  dialog.resources.push(...files.map(file => ({file, name:file.name, kind:'upload'})));
  renderCaseEntryResources();
}

async function chooseCaseEntryLocal(kind, button) {
  const dialog = caseEntryDialog;
  if (!dialog?.editing || dialog.saving || dialog.loading || dialog.error || dialog.picking) return;
  dialog.picking = true; button.disabled = true;
  try {
    const result = await api(`/api/case-research/projects/${dialog.projectId}/resources/select?kind=${kind}`, {method:'POST'});
    if (caseEntryDialog !== dialog || result.cancelled) return;
    if (dialog.resources.length >= 40) return toast('每条记录最多添加 40 项');
    if (!dialog.resources.some(item => item.path === result.path)) dialog.resources.push(result);
    renderCaseEntryResources();
  } catch (error) { if (caseEntryDialog === dialog) toast(error.message); }
  finally { dialog.picking = false; if (button.isConnected) button.disabled = false; }
}

function removeCaseEntryResource(index) {
  if (!caseEntryDialog?.editing || caseEntryDialog.saving || caseEntryDialog.loading || caseEntryDialog.error) return;
  caseEntryDialog.resources.splice(index,1);
  renderCaseEntryResources();
}

async function openCaseEntryResource(index) {
  const dialog = caseEntryDialog, item = dialog?.resources[index];
  if (!item?.id) return;
  const url = `/api/case-research/${caseEntryType(dialog.section)}/${dialog.entryId}/resources/${item.id}`;
  if (item.kind === 'upload') {
    const link = document.createElement('a'); link.href = `${url}/download`; link.download = item.name;
    document.body.appendChild(link); link.click(); link.remove(); return;
  }
  try { await api(`${url}/open`, {method:'POST'}); } catch (error) { toast(error.message); }
}

async function saveCaseResearchEntry(entryId = 0) {
  const dialog = caseEntryDialog;
  if (!dialog?.editing || dialog.loading || dialog.error || dialog.saving || dialog.picking) return;
  const content = $('caseResearchEntryContent')?.value.trim() || '';
  if (!content || (!(window.ApexCaseRecordEditor?.text?.(content) ?? content).trim() && !/<img\b/i.test(content))) { toast('请填写记录内容'); $('caseResearchEntryContent')?.focus(); return; }
  const payload = { title: $('caseResearchEntryTitle')?.value.trim() || '', happened_at: $('caseResearchEntryDate')?.value || '', content,
    base_updated_at: dialog.updatedAt, keep_resource_ids: dialog.resources.filter(item => item.id).map(item => item.id),
    local_paths: dialog.resources.filter(item => !item.id && item.path).map(item => item.path) };
  const type = caseEntryType(dialog.section);
  const url = entryId ? `/api/case-research/${type}/${entryId}/with-resources` : `/api/case-research/projects/${dialog.projectId}/${type}/with-resources`;
  const form = new FormData(); form.append('payload',JSON.stringify(payload));
  dialog.resources.filter(item => item.file).forEach(item => form.append('files',item.file));
  dialog.saving = true;
  $('caseEntryFields').disabled = true;
  $('caseEntrySaveStatus').textContent = '正在保存记录与附件…';
  $('caseResearchTimelineModal').querySelectorAll('button').forEach(button => { button.disabled = true; });
  try {
    const saved = await api(url, {method:entryId ? 'PUT' : 'POST', body:form});
    const data = state.caseResearch.data;
    if (Number(state.caseResearch.caseId) === dialog.caseId && data) {
      const key = type === 'memo-entries' ? 'memo_entries' : 'ledgers';
      data[key] = [saved, ...(data[key] || []).filter(item => Number(item.id) !== Number(saved.id))];
    }
    dialog.saving = false;
    // Reload saved attachments, rather than presenting removed draft objects.
    const position = window.ApexCaseRecordEditor?.capture?.($('caseResearchEntryContent'));
    caseEntryDialog = null;
    await showCaseEntryDialog(saved.id, false, position);
    toast(entryId ? '记录已修改' : '记录已保存');
    try { await reloadCaseResearchWorkspace(); } catch (_) { toast('记录已保存，列表刷新失败，请稍后重试'); }
  } catch (error) {
    dialog.saving = false;
    if (caseEntryDialog !== dialog) return;
    $('caseEntryFields').disabled = false;
    $('caseResearchTimelineModal').querySelectorAll('button').forEach(button => { button.disabled = false; });
    $('caseEntrySaveStatus').textContent = '保存失败，修改已保留';
    renderCaseEntryResources(); toast(error.message || '保存失败');
  }
}

async function deleteCaseResearchEntry(entryId) {
  const label = caseResearchLabel(state.caseResearch.section);
  if (!confirm(`确定删除这条${label}吗？`)) return;
  const type = state.caseResearch.section === 'memo' ? 'memo-entries' : 'ledgers';
  try {
    await api(`/api/case-research/${type}/${Number(entryId)}`, { method: 'DELETE' });
    await reloadCaseResearchWorkspace();
    toast(`${label}已删除`);
  } catch (e) { toast(e.message || '删除失败'); }
}

async function reloadCaseResearchWorkspace() {
  const id = Number(state.caseResearch.caseId || 0);
  if (!id) return;
  const research = state.caseResearch, section = research.section;
  const data = section === 'notes' ? {notes: await api(`/api/case-reading-notes/${id}`)} : await api(`/api/case-research/cases/${id}`);
  if (state.caseResearch !== research) return;
  state.caseResearch.data = data;
  state.caseResearch.projectId = Number(data.project?.id || data.case?.project_id || 0);
  refreshCaseResearchWorkspace();
  if (section === 'notes') refreshCaseImaNotes();
}

function openCaseFiles(caseId, caseTitle) {
  const id = Number(caseId || 0);
  if (!id) return toast('当前案件无法打开文件管理');
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({ type: 'openCaseFiles', caseId: id, caseTitle: caseTitle || '案件' }, location.origin);
    return;
  }
  location.href = `/?open_case_files=${id}&title=${encodeURIComponent(caseTitle || '案件')}`;
}

// 案件管理页也可独立打开；在本页接管右键，避免依赖外层 iframe 的事件桥接。
function initCaseManagerContextMenu() {
  if (document.documentElement.dataset.caseContextMenuReady) return;
  document.documentElement.dataset.caseContextMenuReady = '1';
  const style = document.createElement('style');
  style.textContent = `.case-page-context-menu{position:fixed;z-index:2147483647;min-width:190px;padding:6px;border:1px solid rgba(128,128,135,.22);border-radius:12px;background:#fff;color:#172033;box-shadow:0 16px 45px rgba(30,30,35,.18);font:13px -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif}.case-page-context-menu button{display:block;width:100%;min-height:34px;padding:7px 10px;border:0;border-radius:7px;background:transparent;color:inherit;text-align:left;font:inherit;cursor:pointer}.case-page-context-menu button:hover,.case-page-context-menu button:focus-visible{background:var(--kb-theme-soft, rgba(0,0,0,.07));outline:none}html.dark-mode .case-page-context-menu{background:#29292d;color:#f5f5f7}`;
  document.head.appendChild(style);
  let menu = null;
  const closeMenu = () => { menu?.remove(); menu = null; };
  document.addEventListener('pointerdown', event => {
    if (menu && !menu.contains(event.target)) closeMenu();
  }, true);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape') closeMenu();
  }, true);
  document.addEventListener('contextmenu', event => {
    if (event.defaultPrevented || !(event.target instanceof Element)) return;
    if (event.target.closest('input, textarea, select, [contenteditable], a, .case-page-context-menu')) return;
    if (window.getSelection()?.toString()) return;
    event.preventDefault();
    closeMenu();
    menu = document.createElement('div');
    menu.className = 'case-page-context-menu';
    menu.setAttribute('role', 'menu');
    const addAction = (label, action) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.setAttribute('role', 'menuitem');
      button.textContent = label;
      button.addEventListener('click', () => { closeMenu(); action(); });
      menu.appendChild(button);
    };
    const row = event.target.closest('[data-stella-case-id]');
    if (row) {
      const caseId = Number(row.dataset.stellaCaseId);
      const title = row.dataset.stellaCaseTitle || '案件';
      addAction('查看案件详情', () => openDetail('cases', caseId));
      addAction('打开案件文件', () => openCaseFiles(caseId, title));
      addAction('文书核对 · 证据册 · 时间轴', () => openCaseWorkflows(caseId, title));
      addAction('打开案卷归档', () => openCaseArchive(caseId, title));
    } else {
      const addButton = document.getElementById('topAddBtn');
      if (addButton && !addButton.disabled && addButton.getClientRects().length) {
        addAction(addButton.textContent.trim() || '新增', () => addButton.click());
      }
      if (activeTab === 'cases' && !isOfflineReadonly()) {
        addAction('新增系列案件', () => openNewSeries());
      }
      addAction('案件日历', () => switchTab('caseCalendar'));
      addAction('刷新', () => refreshAll());
    }
    document.body.appendChild(menu);
    const bounds = menu.getBoundingClientRect();
    menu.style.left = `${Math.max(8, Math.min(event.clientX, innerWidth - bounds.width - 8))}px`;
    menu.style.top = `${Math.max(8, Math.min(event.clientY, innerHeight - bounds.height - 8))}px`;
    menu.addEventListener('contextmenu', nestedEvent => nestedEvent.preventDefault());
  });
}

initCaseManagerContextMenu();

function openCaseWorkflows(caseId, caseTitle) {
  const id = Number(caseId || 0);
  if (!id) return toast('请先保存案件');
  caseHomeTrack(id);
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({type:'apex:open-case-workflows',version:1,caseId:id,caseTitle:caseTitle || '案件'}, location.origin);
  } else location.href = `/case-workflows?case_id=${id}`;
}

function openCaseAutomatedFiling(caseId) {
  const id = Number(caseId || 0);
  if (!id) return toast('请先保存案件');
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({type: 'apex:open-automated-filing', version: 1, caseId: id}, location.origin);
  } else {
    location.href = `/automation-filing?case_id=${encodeURIComponent(id)}`;
  }
}

function openCaseArchive(caseId, caseTitle) {
  const id = Number(caseId || 0);
  if (!id) return toast('请先保存案件再整理案卷');
  if (window.parent && window.parent !== window) {
    window.parent.postMessage({ type: 'apex:open-case-archive', version: 1,
      caseId: id, caseTitle: caseTitle || '案件' }, location.origin);
    return;
  }
  location.href = `/?open_case_archive=${id}`;
}
