
window.addEventListener('online', recoverOnlineIfPossible);
window.addEventListener('stella:judicial-arrival', scheduleJudicialArrival);
window.addEventListener('apex:page-visibility', () => { if (judicialRefreshAllowed()) scheduleJudicialArrival(); });
document.addEventListener('visibilitychange', () => { if (judicialRefreshAllowed()) scheduleJudicialArrival(); });
// Safari 的 online/offline 只代表网络接口状态，不能证明 Tailscale 或桌面服务可达。
// 两种事件都通过真实会话探针复核，避免网络切换时错误覆盖可用的离线工作区。
window.addEventListener('offline', recoverOnlineIfPossible);
// A new document already checks its session in boot(). Only a history restore
// needs an extra pageshow probe.
window.addEventListener('pageshow', event => {
  if (event.persisted) recoverOnlineIfPossible();
});
window.addEventListener('focus', recoverOnlineIfPossible);
document.addEventListener('visibilitychange', () => {
  if (!document.hidden) recoverOnlineIfPossible();
});
(window.ApexLifecycle?.interval || window.setInterval)(() => {
  if (!document.hidden) recoverOnlineIfPossible();
}, 5000);
(window.ApexLifecycle?.interval || window.setInterval)(() => {
  if (judicialRefreshAllowed()) loadJudicialMessages(true, true);
}, 60000);
window.matchMedia('(max-width: 760px)').addEventListener('change', () => {
  if (activeTab === 'caseCalendar') renderCaseCalendar();
});
let lastMobileRecordLayout = isMobileCaseCardMode();
window.addEventListener('resize', () => {
  updateTopAdd();
  scheduleSeriesMobileLayoutSync();
  syncSeriesTableStickyOffset();
  const mobileLayout = isMobileCaseCardMode();
  if (mobileLayout !== lastMobileRecordLayout) {
    lastMobileRecordLayout = mobileLayout;
    // The mobile and desktop controls share state, but have different markup.
    if (document.querySelector('.list-hero')) render();
  }
});
document.addEventListener('pointerdown', (event) => {
  if (!event.target.closest('#tabs, #mobileTabToggle')) closeMobileTabs();
  if (event.target.closest('.lookup-results, .lookup-cell, .lookup-field, .case-picker')) return;
  hideLookupResults();
});
document.addEventListener('click', event => {
  const field = event.target instanceof Element ? event.target.closest('[data-copy-field]') : null;
  if (!field || !$('drawerBody')?.contains(field)) return;
  if (field.matches('summary')) event.preventDefault();
  copyDetailField(field);
});
document.addEventListener('keydown', event => {
  if (event.key !== 'Enter' && event.key !== ' ') return;
  const field = event.target instanceof Element ? event.target.closest('[data-copy-field]') : null;
  if (!field || !$('drawerBody')?.contains(field)) return;
  event.preventDefault();
  copyDetailField(field);
});
window.addEventListener('scroll', () => {
  const box = $('floatingLookupResults');
  if (!box?.classList.contains('show') || !box._lookupInput) return;
  positionFloatingLookup(box._lookupInput, box);
}, true);

let initialWorkspaceRestoreStarted = false;

function showCaseDetailRestoreShell(caseId, seriesId = 0) {
  resetCaseResearchWorkspace();
  setSeriesChildDetailOverlay(Number(seriesId || 0) > 0);
  state.editing = {
    tab: 'cases', item: { id: Number(caseId || 0), title: '正在恢复案件详情…' }, mode: 'detail', restoring: true,
    inlineSection: '', isNew: false, caseNumbersExpanded: false,
    seriesDetailMappingSeriesId: Number(seriesId || 0),
  };
  $('drawerTitle').textContent = '正在恢复案件详情…';
  $('drawerBody').innerHTML = '<section class="detail-section"><h3>案件详情</h3><div class="empty">正在恢复刷新前打开的页面…</div></section>';
  $('drawerFoot').innerHTML = '<button class="btn" onclick="closeEditor()">关闭</button>';
  $('drawerMask').classList.add('show');
  $('drawer').classList.add('show', 'detail-mode');
  $('drawer').classList.remove('edit-wide');
}

async function refreshRestoredCaseDetail(snapshot) {
  const caseId = Number(snapshot?.id || 0);
  if (!caseId) return;
  try {
    const latest = await api(`/api/case-manager/cases?case_id=${caseId}`);
    if (!latest) throw new Error('案件不存在');
    const seriesId = Number(snapshot?.seriesId || latest.parent_series_id || 0);
    if (latest.case_kind === 'series_child' && seriesId) {
      const target = seriesResumeTargetFromHash();
      await openSeriesWorkspace(seriesId, target?.id === seriesId ? target.tab : 'children');
      if (Number(state.editing?.item?.id || 0) === caseId && Number(state.seriesWorkspace?.id) === seriesId) {
        await openSeriesChildDetail(caseId);
      }
      return;
    }
    if (Number(state.editing?.item?.id || 0) === caseId) openCaseDetailDrawer(latest);
  } catch (_) {
    // 网络暂不可用时保留已绘制的会话快照；离线初始化完成后会使用本地缓存。
    if (!snapshot?.item && Number(state.editing?.item?.id) === caseId) {
      $('drawerBody').textContent = '未能恢复案件详情，请关闭后重新打开。';
    }
  }
}

function beginInitialWorkspaceRestore() {
  if (window.frameElement?.stellaTask?.kind === 'create_case') {
    // Wait for the deferred intake and glow scripts before mounting the drawer.
    document.addEventListener('DOMContentLoaded', () => openTaskIntake(), {once:true});
    return true;
  }
  if (initialPageParams.has('client_id') || initialPageParams.has('opponent_id')) return false;
  const requestedCaseId = Number(initialPageParams.get('case_id') || 0);
  if (Number.isInteger(requestedCaseId) && requestedCaseId > 0) {
    showCaseDetailRestoreShell(requestedCaseId);
    void openDetail('cases', requestedCaseId).catch(error => {
      $('drawerBody').textContent = error.message || '无法读取该案件';
    });
    return true;
  }
  const snapshot = rememberedOpenCaseDetailState();
  const seriesTarget = seriesResumeTargetFromHash();
  // 新 WebView 只有外层标签的案件 ID。同窗口快照、系列案和主体管理仍优先。
  const restoreId = Number(initialPageParams.get('restore_case_id'));
  const detailId = snapshot?.id || rememberedOpenCaseDetailId() ||
    (Number.isSafeInteger(restoreId) && restoreId > 0 && !seriesTarget && !rememberedOpenManager() ? restoreId : 0);
  const seriesId = Number(snapshot?.seriesId || (seriesTarget && detailId ? seriesTarget.id : 0));
  if (snapshot) {
    if (seriesId) showSeriesWorkspace();
    openCaseDetailDrawer(snapshot.item, seriesId);
    void refreshRestoredCaseDetail({ ...snapshot, seriesId });
    return true;
  }
  if (detailId) {
    if (seriesId) showSeriesWorkspace();
    showCaseDetailRestoreShell(detailId, seriesId);
    void refreshRestoredCaseDetail({ id: detailId, seriesId });
    return true;
  }
  if (seriesTarget) {
    void resumeSeriesFromHash();
    return true;
  }
  return false;
}

async function boot() {
  rememberActiveTab(activeTab);
  syncActiveTabNav();
  notifyCaseManagerContext(currentCaseManagerPageLabel());
  updateTopAdd();
  updateMobileTabLabel();
  renderMobileFilters();
  // 必须在总览、列表和离线同步之前恢复详情；这些后台请求可能持续数秒。
  initialWorkspaceRestoreStarted = beginInitialWorkspaceRestore();
  const initialSessionProbe = readPwaSessionStatus(1500).catch(error => ({
    server_reachable: false,
    authenticated: false,
    shell_version: '',
    error_kind: error?.kind || 'offline',
  }));
  await initOfflineSupport();
  if (state.offlineReady) {
    state.serverOnline = false;
    // refreshAll renders the cached page and its feeds once.
    state.offlineMode = true;
    updateOfflineStatus();
    await refreshAll(false);
    markCaseManagerInteractive('offline-cache');
    void resumeInitialWorkspace();
    initialSessionProbe.then(status => {
      if (status.server_reachable && !status.authenticated) return redirectToCaseManagerLogin();
      if (status.authenticated) void applyCaseServerConnection(true);
    });
    return;
  }

  // Only an empty cache needs to wait for the server before choosing a screen.
  const quickStatus = await Promise.race([
    initialSessionProbe.then(status => ({ settled: true, status })),
    new Promise(resolve => setTimeout(() => resolve({ settled: false, status: null }), 100)),
  ]);
  if (!quickStatus.settled) {
    showNoOfflineSnapshot('当前未发现可用的本机缓存。正在继续检查桌面服务器…');
    initialSessionProbe.then(status => {
      if (status.server_reachable && !status.authenticated) return redirectToCaseManagerLogin();
      if (status.authenticated) void startOnlineCaseManager();
      else showNoOfflineSnapshot('请连接 Tailscale 并确认桌面端服务器正在运行。');
    });
    return;
  }

  const status = quickStatus.status;
  if (status.server_reachable && !status.authenticated) {
    redirectToCaseManagerLogin();
    return;
  }
  if (!status.authenticated) {
    showNoOfflineSnapshot('请连接 Tailscale 并确认桌面端服务器正在运行。');
    return;
  }
  await startOnlineCaseManager();
}

function showNoOfflineSnapshot(detail) {
  state.serverOnline = false;
  state.offlineMode = true;
  if (phoneLan) {
    window.apexShowStartupState?.('正在等待电脑连接', '可先查阅手机上的案件、新建案件或补充待办。', true);
    const repair = document.querySelector('#caseManagerBoot button[onclick="apexRepairOfflineShell()"]');
    if (repair) {
      repair.textContent = '打开离线工作台';
      repair.onclick = () => window.top.StellaOfflineView?.open('cases');
    }
    markCaseManagerInteractive('phone-offline');
    return;
  }
  window.apexShowStartupState?.(
    '离线缓存尚未准备完成',
    detail || '请先联网打开一次案件管理，Stella 会自动保存可离线使用的数据。',
    true,
  );
  markCaseManagerInteractive('offline-no-cache');
}

function markCaseManagerInteractive(outcome) {
  if (window.__apexCaseManagerInteractive) return;
  window.__apexMarkCaseManagerInteractive?.(outcome);
  const events = Array.isArray(window.__apexStartupEvents) ? window.__apexStartupEvents : [];
  const elapsed = Number(events[events.length - 1]?.elapsed_ms || 0);
  fetch('/api/diagnostics/frontend', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      visible: document.visibilityState === 'visible',
      startupPage: 'case-manager',
      startupOutcome: String(outcome || 'unknown'),
      startupMs: elapsed,
      startupCacheReady: state.offlineReady,
    }),
    keepalive: true,
  }).catch(() => {});
}

async function startOnlineCaseManager() {
  noteCaseServerSuccess();
  try {
    // The first home list comes from the snapshot. Don't queue it behind every
    // calendar and delivery request. Pending edits still have to sync first.
    const loadHomeList = activeTab === 'home' && !pendingCaseOps().length;
    const page = refreshAll(false);
    if (loadHomeList) void syncOfflineSnapshot(true);
    await page;
    markCaseManagerInteractive('online');
    void resumeInitialWorkspace();
    if (!loadHomeList || pendingCaseOps().length) {
      void syncPendingCaseOps()
        .then(() => syncOfflineSnapshot(true))
        .catch(() => {});
    }
  } catch (e) {
    if (e?.kind === 'unauthenticated') {
      redirectToCaseManagerLogin();
      return;
    }
    if (state.offlineReady) {
      state.offlineMode = true;
      updateOfflineStatus();
      await refreshAll(false);
      markCaseManagerInteractive('offline-fallback');
      void resumeInitialWorkspace();
    } else {
      showNoOfflineSnapshot(e?.kind === 'timeout'
        ? '桌面服务器响应超时，且本机尚无案件缓存。请检查连接后重试。'
        : '无法读取桌面服务器，且本机尚无案件缓存。请连接后重试。');
    }
  }
}

async function resumeInitialWorkspace() {
  if (initialWorkspaceRestoreStarted) return;
  const clientId = Number(initialPageParams.get('client_id'));
  const opponentId = Number(initialPageParams.get('opponent_id'));
  if (Number.isSafeInteger(clientId) && clientId > 0) return openClientManager(clientId);
  if (Number.isSafeInteger(opponentId) && opponentId > 0) return openOpponentManager(opponentId);
  // 系列案件使用 URL hash 恢复，优先级高于普通案件详情抽屉。
  if (seriesResumeTargetFromHash()) return resumeSeriesFromHash();
  const manager = rememberedOpenManager();
  if (manager) {
    // 委托人管理 / 对方管理在刷新后保持打开，并回到刷新前浏览的位置。
    try {
      if (manager.kind === 'client') await openClientManager(manager.selectedId || null);
      else await openOpponentManager(manager.selectedId || null);
      restoreManagerScroll(manager.kind, manager);
    } catch (_) {
      forgetOpenManager();
    }
    return;
  }
  const caseId = rememberedOpenCaseDetailId();
  if (!caseId) return;
  try {
    await openDetail('cases', caseId);
    if (Number(state.editing?.item?.id || 0) !== caseId) forgetOpenCaseDetail();
  } catch (_) {
    // 案件已删除或当前不可读取时，不应让后续刷新反复尝试恢复。
    forgetOpenCaseDetail();
  }
}

async function resumeSeriesFromHash() {
  const target = seriesResumeTargetFromHash();
  if (!target) return;
  try {
    await openSeriesWorkspace(target.id, target.tab);
  } catch (e) {
    clearSeriesHash();
  }
}
window.addEventListener('hashchange', () => {
  const target = seriesResumeTargetFromHash();
  if (!target) return;
  if (state.seriesWorkspace?.id === target.id && state.seriesWorkspaceTab === target.tab) return;
  openSeriesWorkspace(target.id, target.tab);
});
