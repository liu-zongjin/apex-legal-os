
/* ─────────────────────────────────────────────
   国家法律法规数据库
───────────────────────────────────────────── */
let nationalLawScanId = null;
let nationalLawScanTimer = null;

let nationalLawSearchId = 0;
let nationalLawLibraryRequest = 0;
let nationalLawLibrary = [];
let nationalLawScanFilter = 'all';

function setNationalLawMode(mode, skipResume = false) {
  const checking = mode === 'check';
  for (const name of ['search', 'check']) {
    $(`national-law-${name}`).hidden = name !== mode;
    $(`national-law-mode-${name}`).setAttribute('aria-pressed', String(name === mode));
  }
  $('national-law-scope').textContent = checking
    ? '比对知识库与官方版本，确认后再更新正文'
    : '按名称检索有效及尚未生效的法律法规';
  if (checking) {
    if (!skipResume) resumeNationalLawScan();
  } else {
    pauseNationalLawScan();
    $('national-law-query').focus({ preventScroll: true });
  }
}

async function loadNationalLawStatus() {
  const el = $('national-law-status');
  if (el.dataset.state === 'loading') return;
  el.dataset.state = 'loading';
  el.textContent = '连接中';
  el.title = '';
  try {
    const data = await apiFetch('/api/national-laws/status');
    el.dataset.state = data.connected ? 'connected' : 'offline';
    el.textContent = data.connected ? '已连接' : '暂未连接';
  } catch (e) {
    el.dataset.state = 'offline';
    el.textContent = '连接检查失败';
    el.title = e.message;
  }
}

function nationalLawKind(law) {
  const kind = law.document_kind ?? (law.bbbs ? law.category : '');
  return kind && !/疑似|待核对|^规范性文件$/.test(kind) ? kind : '';
}

function nationalLawMeta(law, includeStatus = true) {
  return [includeStatus && law.status_label, nationalLawKind(law), law.issuer, law.published_at ? `公布 ${law.published_at}` : '', law.effective_at ? `施行 ${law.effective_at}` : '']
    .filter(Boolean).map(value => `<span>${escapeHtml(value)}</span>`).join('');
}

function nationalLawSource(law) {
  if (!law.bbbs) return '';
  const url = `https://flk.npc.gov.cn/detail?id=${encodeURIComponent(law.bbbs)}&amp;title=${encodeURIComponent(law.title || '')}`;
  return `<a class="national-law-source" href="${url}" target="_blank" rel="noopener">官方原文<svg class="reader-icon" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 19 19 5M7 5h12v12"/></svg></a>`;
}

function nationalLawResult(law, articleId, keyword = '') {
  const tone = law.status_label === '有效' ? 'current' : law.status_label === '已废止' ? 'error' : 'update';
  return `<article class="national-law-card" data-bbbs="${escapeAttr(law.bbbs)}">
    <div class="national-law-card-head">
      <div class="national-law-card-main">
        <div class="national-law-title-row">
          <h4>${highlightText(law.title, keyword)}</h4>
          ${law.status_label ? `<span class="national-law-badge ${tone}">${escapeHtml(law.status_label)}</span>` : ''}
        </div>
        <div class="national-law-card-meta">${nationalLawMeta(law, false)}</div>
      </div>
      <div class="national-law-actions">
        ${nationalLawSource(law)}
        <div class="national-law-import">${nationalLawImportControl(articleId)}</div>
      </div>
    </div>
  </article>`;
}

function nationalLawImportControl(articleId) {
  if (articleId) return `<span class="national-law-saved"><svg class="reader-icon" width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><path d="m4 12 5 5L20 6"/></svg>已收录</span>${collectedArticleButton(articleId)}`;
  return `<button type="button" class="btn-secondary national-law-add" onclick="importNationalLaw(this.closest('[data-bbbs]').dataset.bbbs, this)"><svg class="reader-icon" width="15" height="15" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M12 5v14"/></svg>收录到知识库</button>`;
}

function clearNationalLawSearch() {
  nationalLawSearchId++;
  $('national-law-query').value = '';
  $('national-law-search-results').replaceChildren();
  $('national-law-start').hidden = false;
  $('btn-national-law-search').disabled = false;
  $('national-law-query').focus();
}

async function searchNationalLaws(keyword) {
  const input = $('national-law-query');
  if (keyword) input.value = keyword;
  const query = input.value.trim();
  if (!query) { clearNationalLawSearch(); return; }
  const button = $('btn-national-law-search');
  const list = $('national-law-search-results');
  const requestId = ++nationalLawSearchId;
  button.disabled = true;
  $('national-law-search').scrollTop = 0;
  $('national-law-start').hidden = true;
  list.innerHTML = '<div class="national-law-empty-results">正在检索国家法律法规数据库…</div>';
  try {
    const data = await apiFetch('/api/national-laws/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      // Phrase matching avoids splitting long law names into unrelated words.
      body: JSON.stringify({ query, search_scope: 'title', exact: true, statuses: [3, 4], limit: 12 }),
    });
    if (requestId !== nationalLawSearchId) return;
    const rows = data.results || [];
    if (!rows.length) {
      list.innerHTML = `<div class="national-law-empty-results">未找到与“${escapeHtml(query)}”匹配的有效或尚未生效法规。可尝试更短的名称。</div>`;
      return;
    }
    const total = Number(data.total) || rows.length;
    const saved = new Map(nationalLawLibrary.filter(row => row.bbbs).map(row => [row.bbbs, row.id]));
    list.innerHTML = `<div class="national-law-section-head"><strong>检索结果</strong><span>${total > rows.length ? `显示前 ${rows.length} 条，共 ${total} 条` : `${rows.length} 条`}</span></div>
      <div class="national-law-results">${rows.map(law => nationalLawResult(law, saved.get(law.bbbs), query)).join('')}</div>`;
  } catch (e) {
    if (requestId === nationalLawSearchId) list.innerHTML = `<div class="national-law-empty-results" role="alert">检索失败，${escapeHtml(e.message)}</div>`;
  } finally {
    if (requestId === nationalLawSearchId) button.disabled = false;
  }
}

async function importNationalLaw(bbbs, button, conflictAction = 'confirm', articleId = null) {
  const card = button.closest('.national-law-card, .authoritative-result-card');
  const action = button.parentElement;
  const original = button.innerHTML;
  const inInbox = !!button.closest('#panel-national-law');
  button.disabled = true;
  button.textContent = '正在收录…';
  try {
    const data = await apiFetch('/api/national-laws/import', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ bbbs, conflict_action: conflictAction, article_id: articleId }),
    });
    if (data.requires_confirmation) {
      const conflict = data.conflicts[0];
      button.innerHTML = original;
      button.disabled = false;
      const choice = document.createElement('div');
      choice.className = 'national-law-conflict';
      choice.innerHTML = `<p>知识库已有同名文章《${escapeHtml(conflict.title)}》。替换原文将保留笔记、收藏和标签。</p>
        <div class="national-law-actions">
          <button type="button" class="btn-secondary">取消</button>
          <button type="button" class="btn-secondary" data-choice="replace">替换原文</button>
          <button type="button" class="btn-primary" data-choice="new_version">另存为新版本</button>
        </div>`;
      button.hidden = true;
      card.append(choice);
      choice.querySelector('button').focus();
      choice.onclick = event => {
        const selected = event.target.closest('button');
        if (!selected) return;
        choice.remove();
        button.hidden = false;
        const next = selected.dataset.choice;
        if (next) importNationalLaw(bbbs, button, next, next === 'replace' ? conflict.id : null);
        else button.focus();
      };
      return;
    }
    if (!data.article_id) throw new Error(data.message || '未收到收录的文章编号');
    if (inInbox) {
      action.innerHTML = nationalLawImportControl(data.article_id);
      loadNationalLawLibrary({bbbs, id: data.article_id});
      loadArticles();
    } else {
      button.outerHTML = collectedArticleButton(data.article_id);
    }
    if (!inInbox || !action.getClientRects().length) {
      showToast(data.duplicate ? '该法规已在知识库中' : '国家法规已收录');
    }
    loadStats(); loadDomains(); loadAuthors();
  } catch (e) {
    button.innerHTML = original;
    button.disabled = false;
    showToast(e.message || '法规收录失败', 'error');
  }
}

function setNationalLawBusy(busy) {
  $('btn-national-law-scan').disabled = busy;
  $('national-law-mode-check').classList.toggle('scanning', busy);
  updateNationalLawSelection();
}

async function startNationalLawUpdateScan(articleIds = null) {
  setNationalLawBusy(true);
  try {
    const options = { method: 'POST' };
    if (articleIds) { options.headers = { 'Content-Type': 'application/json' }; options.body = JSON.stringify({article_ids: articleIds}); }
    const data = await apiFetch('/api/national-laws/update-scans', options);
    nationalLawScanId = data.scan_id;
    localStorage.setItem('nationalLawScanId', String(nationalLawScanId));
    nationalLawScanFilter = 'all';
    toggleNationalLawLibrary(false);
    $('national-law-check').scrollTop = 0;
    renderNationalLawScan({scan: {status: 'queued'}});
    pollNationalLawScan();
  } catch (e) {
    showToast(e.message || '无法启动法规检测', 'error');
    setNationalLawBusy(false);
  }
}

function toggleNationalLawLibrary(open = $('national-law-library').hidden) {
  $('national-law-library').hidden = !open;
  $('btn-national-law-choose').setAttribute('aria-expanded', String(open));
  if (open) $('national-law-library-query').focus({ preventScroll: true });
}

function renderCollectedLaws(page = 0) {
  const saved = nationalLawLibrary.filter(item => item.bbbs).sort((a, b) => b.id - a.id);
  const host = $('national-law-collected');
  if (!saved.length) { host.replaceChildren(); return; }
  const size = 5;
  const count = Math.ceil(saved.length / size);
  host.innerHTML = `<div class="national-law-section-head"><strong>已收录法规</strong><span>${saved.length} 部</span>
    ${count > 1 ? `<div class="national-law-pages">
      <button type="button" aria-label="上一页" onclick="renderCollectedLaws(${page - 1})" ${page ? '' : 'disabled'}>‹</button>
      <span>${page + 1} / ${count}</span>
      <button type="button" aria-label="下一页" onclick="renderCollectedLaws(${page + 1})" ${page + 1 < count ? '' : 'disabled'}>›</button>
    </div>` : ''}</div>
    <div class="national-law-results">${saved.slice(page * size, page * size + size).map(item => nationalLawResult(item, item.id)).join('')}</div>`;
}

async function loadNationalLawLibrary(imported) {
  const request = ++nationalLawLibraryRequest;
  const container = $('national-law-library-items');
  if (!container.hasChildNodes()) container.textContent = '正在读取知识库…';
  try {
    const data = await apiFetch('/api/national-laws/library');
    if (request !== nationalLawLibraryRequest) return;
    nationalLawLibrary = (data.items || []).filter(item => item.is_candidate);
    renderCollectedLaws();
    const saved = new Map(nationalLawLibrary.filter(row => row.bbbs).map(row => [row.bbbs, row.id]));
    if (imported) saved.set(imported.bbbs, imported.id);
    for (const card of $('national-law-search-results').querySelectorAll('[data-bbbs]')) {
      const action = card.querySelector('.national-law-import');
      const id = saved.get(card.dataset.bbbs);
      const control = action.querySelector('button');
      if (!control.disabled && !control.hidden && Number(control.dataset.collectedId || 0) !== (id || 0)) {
        action.innerHTML = nationalLawImportControl(id);
      }
    }
    const selected = new Set([...container.querySelectorAll('input:checked')].map(input => Number(input.value)));
    container.innerHTML = nationalLawLibrary.map(item => `<div class="national-law-library-item">
      <label>
        <input type="checkbox" value="${Number(item.id)}" ${selected.has(item.id) ? 'checked' : ''} onchange="updateNationalLawSelection()">
        <span class="national-law-library-title">${escapeHtml(item.title)}</span>
        <small>${escapeHtml([nationalLawKind(item), item.status_label].filter(Boolean).join(' · '))}</small>
      </label>
      ${collectedArticleButton(item.id)}
    </div>`).join('') || '<p class="national-law-empty">知识库中暂无符合条件的法规。</p>';
    $('national-law-library-count').textContent = `${nationalLawLibrary.length} 部可检测`;
    filterNationalLawLibrary($('national-law-library-query').value);
    updateNationalLawSelection();
  } catch (e) {
    if (request !== nationalLawLibraryRequest) return;
    container.textContent = `读取失败：${e.message}`;
    $('national-law-library-count').textContent = '读取失败';
    updateNationalLawSelection();
  }
}

function scanSelectedNationalLaws() {
  const ids = [...document.querySelectorAll('#national-law-library-items input:checked')].map(el => Number(el.value));
  if (!ids.length) { showToast('请选择要检测的法规', 'warning'); return; }
  startNationalLawUpdateScan(ids);
}

function updateNationalLawSelection() {
  const count = document.querySelectorAll('#national-law-library-items input:checked').length;
  $('national-law-library-selected').textContent = `已选 ${count} 部`;
  $('btn-national-law-selected').disabled = count === 0 || $('btn-national-law-scan').disabled;
}

function filterNationalLawLibrary(value) {
  const query = value.trim().toLocaleLowerCase();
  const rows = [...document.querySelectorAll('#national-law-library-items .national-law-library-item')];
  for (const row of rows) row.hidden = !row.querySelector('.national-law-library-title').textContent.toLocaleLowerCase().includes(query);
  $('national-law-library-empty').hidden = !rows.length || rows.some(row => !row.hidden);
}

async function loadArticleLawInfo(page, articleId) {
  try {
    const data = await apiFetch(`/api/national-laws/library/${Number(articleId)}`);
    if (!page.isConnected || Number(page.dataset.articleId) !== Number(articleId)) return;
    const target = page.querySelector('.article-law-info');
    if (!target) return;
    const kind = nationalLawKind(data);
    const status = data.bbbs ? [data.status_label, data.effective_at && `施行 ${data.effective_at}`] : [];
    const badge = kind ? `<span class="article-law-badge article-law-kind"><span aria-hidden="true">▤</span>${escapeHtml(kind)}</span>` : '';
    const check = data.is_candidate ? `<button type="button" class="article-law-check" title="检测修订与效力" aria-label="检测修订与效力" onclick="checkArticleNationalLaw(${Number(articleId)})"><span aria-hidden="true">↻</span><span>检测</span></button>` : '';
    target.innerHTML = badge + status.filter(Boolean).map(tag => `<span class="article-law-badge">${escapeHtml(tag)}</span>`).join('') + check;
  } catch (_) { /* Existing offline article reading remains available. */ }
}

function checkArticleNationalLaw(articleId) {
  openSubmitModal();
  if (urlImportInProgress) return;
  switchSubmitModalTab('national-law', {skipResume: true});
  startNationalLawUpdateScan([articleId]);
}

function nationalLawScanVisible() {
  return !document.hidden && $('submit-modal').classList.contains('open')
    && currentTab === 'national-law' && !$('national-law-check').hidden;
}

function pauseNationalLawScan() {
  clearTimeout(nationalLawScanTimer);
  syncNationalLawScanGlow({status: 'paused'});
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) pauseNationalLawScan();
  else if (nationalLawScanVisible()) resumeNationalLawScan();
});

async function resumeNationalLawScan() {
  if (nationalLawScanId && !$('btn-national-law-scan').disabled) return;
  const saved = Number(localStorage.getItem('nationalLawScanId') || 0);
  if (saved) {
    nationalLawScanId = saved;
    return pollNationalLawScan();
  }
  try {
    const data = await apiFetch('/api/national-laws/update-scans/latest');
    if (nationalLawScanId || !nationalLawScanVisible()) return;
    if (!data.scan) {
      $('national-law-scan-summary').innerHTML = '<div class="national-law-empty-results">还没有检测记录。选择要核对的法规，或检测全部法规。</div>';
      return;
    }
    nationalLawScanId = data.scan.id;
    localStorage.setItem('nationalLawScanId', String(nationalLawScanId));
    renderNationalLawScan(data);
    if (['queued', 'running'].includes(data.scan.status)) pollNationalLawScan();
  } catch (e) {
    if (!nationalLawScanId) $('national-law-scan-summary').textContent = `无法读取上次检测结果：${e.message}`;
  }
}

async function pollNationalLawScan() {
  if (!nationalLawScanId || !nationalLawScanVisible()) return;
  const requestedId = nationalLawScanId;
  clearTimeout(nationalLawScanTimer);
  try {
    const data = await apiFetch(`/api/national-laws/update-scans/${requestedId}`);
    if (requestedId !== nationalLawScanId || !nationalLawScanVisible()) return;
    renderNationalLawScan(data);
    if (['queued', 'running'].includes(data.scan.status)) {
      nationalLawScanTimer = setTimeout(pollNationalLawScan, 1500);
    } else {
      document.querySelectorAll('[data-article-id]').forEach(page => {
        if (page.querySelector('.article-law-info')) loadArticleLawInfo(page, Number(page.dataset.articleId));
      });
      loadNationalLawLibrary();
    }
  } catch (e) {
    if (requestedId !== nationalLawScanId) return;
    syncNationalLawScanGlow({status: 'interrupted'});
    $('national-law-scan-summary').innerHTML = `<div class="national-law-scan-status"><span>无法读取检测状态，任务可能仍在进行：${escapeHtml(e.message)}</span><button type="button" class="btn-secondary" onclick="pollNationalLawScan()">重试状态</button><button type="button" class="btn-secondary" onclick="stopNationalLawScan()">停止检测</button></div>`;
    setNationalLawBusy(false);
  }
}

async function stopNationalLawScan() {
  if (!nationalLawScanId) return;
  try {
    await apiFetch(`/api/national-laws/update-scans/${nationalLawScanId}/stop`, {method: 'POST'});
    clearTimeout(nationalLawScanTimer);
    await pollNationalLawScan();
  } catch (e) { showToast(e.message || '停止检测失败', 'error'); }
}

function nationalLawItemLabel(status) {
  return {
    pending_match: ['待确认对应关系', ''], update_available: ['发现官方新版', 'update'], review: ['需核对', ''],
    current: ['未发现变化', 'current'], unmatched: ['国家法规库未匹配', 'error'], reference: ['已找到法院来源', 'current'],
    failed: ['检测失败', 'error'], applied: ['已更新', 'current'], rolled_back: ['已撤销', ''],
  }[status] || [status, ''];
}

let nationalLawScanGlow = null;
function syncNationalLawScanGlow(scan) {
  const pane = $('national-law-scan-glow');
  if (!pane) return;
  if (['queued', 'running'].includes(scan.status) && nationalLawScanVisible()) {
    pane.hidden = false;
    if (!nationalLawScanGlow) nationalLawScanGlow = startSummaryGenerationGlow(pane, '正在核验法规…', null);
    nationalLawScanGlow.setStatus(`正在核验法规 ${Number(scan.processed || 0)}/${Number(scan.total || 0)}`);
  } else if (nationalLawScanGlow) {
    const previous = nationalLawScanGlow;
    nationalLawScanGlow = null;
    pane.hidden = true;
    previous.finish();
  } else {
    pane.hidden = true;
  }
}

function nationalLawScanGroup(item) {
  if (item.status === 'update_available') return item.detail?.comparison_version === 2 ? 'update' : 'review';
  if (['review', 'pending_match'].includes(item.status)) return 'review';
  if (['failed', 'unmatched'].includes(item.status)) return 'failed';
  return item.status;
}

function filterNationalLawScan(group) {
  nationalLawScanFilter = group;
  for (const button of document.querySelectorAll('#national-law-scan-summary [data-filter]')) {
    button.setAttribute('aria-pressed', String(button.dataset.filter === group));
  }
  const list = $('national-law-scan-items');
  for (const card of list.children) card.hidden = group !== 'all' && card.dataset.group !== group;
  $('national-law-apply-bar').hidden = !list.querySelector('.national-law-card:not([hidden]) .national-law-update-checkbox');
}

function renderNationalLawScan(data) {
  const scan = data.scan || {};
  const items = data.items || [];
  const total = Number(scan.total || 0), processed = Number(scan.processed || 0);
  const pct = total ? Math.min(100, Math.round(processed / total * 100)) : 0;
  const running = ['queued', 'running'].includes(scan.status);
  setNationalLawBusy(running);
  syncNationalLawScanGlow(scan);
  const filters = [['all', '全部'], ['review', '待核对'], ['update', '官方新版'], ['current', '未发现变化'], ['failed', '未匹配或失败']];
  const counts = { all: items.length };
  for (const item of items) {
    const key = nationalLawScanGroup(item);
    counts[key] = (counts[key] || 0) + 1;
  }
  if (!counts[nationalLawScanFilter]) nationalLawScanFilter = 'all';
  const status = running ? '正在检测' : scan.status === 'completed' ? '检测完成' : scan.status === 'stopped' ? '已停止检测' : '检测中断，请重新检测';
  const time = (scan.completed_at || scan.started_at || '').replace('T', ' ').slice(0, 16);
  $('national-law-scan-summary').innerHTML = `
    <div class="national-law-section-head">
      <strong>${status}</strong><span>${processed} / ${total} 部</span>
      ${running ? '<button type="button" class="btn-secondary" onclick="stopNationalLawScan()">停止检测</button>' : `<time>${escapeHtml(time)}</time>`}
    </div>
    ${running ? `<div class="national-law-progress" role="progressbar" aria-label="法规检测进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><span style="width:${pct}%"></span></div>` : ''}
    ${items.length ? `<div class="national-law-filters" role="group" aria-label="筛选检测结果">
      ${filters.map(([key, label]) => `<button type="button" data-filter="${key}" aria-pressed="${key === nationalLawScanFilter}" onclick="filterNationalLawScan(this.dataset.filter)" ${counts[key] ? '' : 'disabled'}>${label}<b>${counts[key] || 0}</b></button>`).join('')}
    </div>` : ''}`;
  if (scan.status === 'running' && $('national-law-scan-items').contains(document.activeElement) &&
      document.activeElement.matches('input,summary')) return;
  $('national-law-scan-items').innerHTML = items.map(item => {
    const detail = item.detail || {};
    const stale = item.status === 'update_available' && detail.comparison_version !== 2;
    const [label, badge] = stale ? ['需重新检测', 'update'] : nationalLawItemLabel(item.status);
    const candidates = item.candidates || [];
    const target = detail.target || detail.preferred || detail.current || {};
    const candidateControl = item.status === 'pending_match' && candidates.length ? `
      <fieldset class="national-law-candidates" id="national-law-candidate-${item.id}">
        <legend>选择官方对应法规</legend>
        ${candidates.map(c => `<div>
          <label><input type="radio" name="candidate-${item.id}" value="${escapeAttr(c.bbbs)}" onchange="$('national-law-confirm-${item.id}').checked=false">
            <span><strong>${escapeHtml(c.title)}</strong><span class="national-law-card-meta">${nationalLawMeta(c)}</span></span>
          </label>${nationalLawSource(c)}
        </div>`).join('')}
      </fieldset>
      <label><input type="checkbox" id="national-law-confirm-${item.id}">我已核对名称、发布机关和版本，确认是同一文件</label>
      <button type="button" class="btn-primary" onclick="confirmNationalLawMatch(${item.id})">确认对应关系并检测</button>` : '';
    const recovery = ['unmatched', 'pending_match', 'failed'].includes(item.status) ? `<div class="national-law-recovery">
      <p>${item.status === 'failed' ? '本次查询未能完成，请重试；这不表示文件无效。' : '国家法规库没有自动确认对应文件。这可能是名称不同，或文件未收录；不代表文件失效。'}</p>
      <div class="national-law-recovery-search"><input type="search" class="form-input" id="national-law-requery-${item.id}" placeholder="输入法规简称或关键词" aria-label="重新检索法规名称"><button type="button" class="btn-secondary" onclick="searchNationalLawItem(${item.id},this)">检索候选</button><button type="button" class="btn-secondary" data-title="${escapeHtml(item.local_title)}" onclick="searchNationalLawPublicSources(${item.id},this)">查找公开来源</button><button type="button" class="btn-secondary" onclick="startNationalLawUpdateScan([${Number(item.article_id)}])">重新检测</button></div>
      ${item.reference?.url === 'https://www.court.gov.cn/zixun/xiangqing/510381.html' ? `<p>找到法院公开报道：<a href="${escapeHtml(item.reference.url)}" target="_blank" rel="noopener">${escapeHtml(item.reference.title)} ↗</a>（${escapeHtml(item.reference.kind)}，不能用于正文替换或判断效力）。</p>` : ''}
      <div id="national-law-public-${item.id}"></div><p>没有合适候选时，可换关键词检索；地方工作指引也可向发布法院核实。原文章不会自动更改。</p></div>` : '';
    const updateControl = (item.status === 'update_available' || (item.status === 'review' && detail.content_changed)) && detail.comparison_version === 2 && detail.local_content_hash ? `
      <label><input type="checkbox" class="national-law-update-checkbox" data-item-id="${item.id}">选择更新</label>
      <label><input type="radio" name="law-action-${item.id}" checked value="replace">替换原文（保留笔记）</label>
      ${item.status === 'update_available' ? `<label><input type="radio" name="law-action-${item.id}" value="new_version">另存为新版本</label>` : ''}` : '';
    const rollback = item.status === 'applied' && item.action !== 'new_version' ? `<button type="button" class="btn-secondary" onclick="rollbackNationalLawUpdate(${item.id})">撤销本次更新</button>` : '';
    const articleId = item.status === 'applied' ? item.applied_article_id || item.article_id : item.article_id;
    return `<article class="national-law-card" data-group="${escapeAttr(nationalLawScanGroup(item))}">
      <div class="national-law-card-head">
        <div class="national-law-card-main">
          <div class="national-law-title-row"><h4>${escapeHtml(item.local_title)}</h4><span class="national-law-badge ${badge}">${escapeHtml(label)}</span></div>
          ${target.title && target.title !== item.local_title ? `<p>官方名称为《${escapeHtml(target.title)}》</p>` : ''}
          ${target.title ? `<div class="national-law-card-meta">${nationalLawMeta(target)}</div>` : ''}
        </div>
        <div class="national-law-actions">${nationalLawSource(target)}${collectedArticleButton(articleId)}</div>
      </div>
      ${stale ? `<p>这条历史结果缺少对照依据。<button type="button" class="btn-secondary" onclick="startNationalLawUpdateScan([${Number(item.article_id)}])">重新检测本文</button></p>` : ''}
      ${detail.new_version_available && !stale ? `<p>官方公布日期：${escapeHtml(detail.current?.published_at || '未知')} → ${escapeHtml(target.published_at || '未知')}</p>` : ''}
      ${detail.status_changed && !stale ? `<p>官方效力状态：${escapeHtml(detail.previous_status || '未知')} → ${escapeHtml(detail.current?.status_label || '未知')}</p>` : ''}
      ${item.status === 'review' && detail.content_changed && !detail.local_content_hash ? `<p>请重新检测以核对当前正文。<button type="button" class="btn-secondary" onclick="startNationalLawUpdateScan([${Number(item.article_id)}])">重新检测本文</button></p>` : ''}
      ${detail.content_changed && !stale ? `<details class="national-law-evidence"><summary>${detail.same_official_copy ? '官方存档版本一致，本地正文有差异' : '正文对照（差异本身不能确认修订）'}</summary>
        <p>最多展示 8 处差异，请结合官方原文核对。</p>
        ${(detail.excerpts || []).map(entry => `<section><strong>${escapeHtml(entry.location)}</strong><div class="national-law-evidence-grid">
        <div><small>知识库正文</small><p>${escapeHtml(entry.local || '无对应文字')}</p></div>
        <div><small>官方正文</small><p>${escapeHtml(entry.official || '无对应文字')}</p></div></div></section>`).join('')}
      </details>` : ''}
      ${detail.court_source && ['https://www.court.gov.cn/zixun/xiangqing/199691.html','https://www.sdcourt.gov.cn/dzdcqfy/391933/392086/1456599/index.html'].includes(detail.court_source.url) ? `<p>正文来源：${escapeHtml(detail.court_source.source)}。会议纪要并非司法解释，具体适用须结合后续规定。</p><a href="${escapeHtml(detail.court_source.url)}" target="_blank" rel="noopener">查看法院公开原文 ↗</a>${detail.court_status ? `<p>效力信息：${escapeHtml(detail.court_status.label)}${detail.court_status.source ? `（${escapeHtml(detail.court_status.source)}标注）` : ''} · 检测于 ${escapeHtml((detail.court_status.checked_at || '').replace('T', ' ').slice(0, 19))}。${detail.court_status.url === 'https://fg.amac.org.cn/governmentrules_3854/flfg/sfjs/202402/t20240222_25178.html' ? `<a href="${escapeHtml(detail.court_status.url)}" target="_blank" rel="noopener">查看效力来源 ↗</a>` : ''}</p>` : ''}` : ''}
      ${item.error ? `<div class="national-law-card-meta"><span>${escapeHtml(item.error)}</span></div>` : ''}
      ${recovery}
      ${candidateControl || updateControl || rollback ? `<div class="national-law-item-actions">${candidateControl}${updateControl}${rollback}</div>` : ''}
    </article>`;
  }).join('') || (running ? '' : '<div class="national-law-empty-results">本次没有可显示的检测结果。</div>');
  filterNationalLawScan(nationalLawScanFilter);
}

async function confirmNationalLawMatch(itemId) {
  const select = $(`national-law-candidate-${itemId}`)?.querySelector('input:checked');
  if (!select?.value) { showToast('请先选择官方对应法规', 'warning'); return; }
  if (!$(`national-law-confirm-${itemId}`)?.checked) { showToast('请先核对并确认是同一文件', 'warning'); return; }
  try {
    const data = await apiFetch(`/api/national-laws/update-scans/${nationalLawScanId}/confirm-matches`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: [{ item_id: itemId, bbbs: select.value, allow_title_mismatch: true }] }),
    });
    const result = data.results?.[0];
    if (!result?.success) throw new Error(result?.error || '确认失败');
    showToast('已确认官方对应关系');
    pollNationalLawScan();
  } catch (e) { showToast(e.message || '确认失败', 'error'); }
}

async function searchNationalLawItem(itemId, button) {
  const input = $(`national-law-requery-${itemId}`), query = input?.value.trim() || '';
  if (query.length < 2) { showToast('请输入至少两个字的名称或关键词', 'warning'); input?.focus(); return; }
  button.disabled = true; button.textContent = '检索中…';
  try {
    const data = await apiFetch(`/api/national-laws/update-scans/${nationalLawScanId}/items/${itemId}/search`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query }),
    });
    await pollNationalLawScan();
    showToast(data.results?.length ? `找到 ${data.results.length} 条候选，请核对后选择` : '未找到候选，请换个关键词或核实发布来源', data.results?.length ? 'success' : 'warning');
  } catch (e) { showToast(e.message || '检索失败，请重试', 'error'); }
  finally { button.disabled = false; button.textContent = '检索候选'; }
}

async function searchNationalLawPublicSources(itemId, button) {
  const output = $(`national-law-public-${itemId}`);
  const query = $(`national-law-requery-${itemId}`)?.value.trim() || button.dataset.title;
  button.disabled = true; button.textContent = '查找中…';
  try {
    const data = await apiFetch('/api/authoritative-legal-search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ query, limit: 5 }),
    });
    const results = (data.results || []).filter(row => {
      try { const url = new URL(row.url); return url.protocol === 'https:' && (url.hostname === 'gov.cn' || url.hostname.endsWith('.gov.cn') || url.hostname.endsWith('.npc.gov.cn') || url.hostname.endsWith('.court.gov.cn') || url.hostname.endsWith('.spp.gov.cn')); } catch (_) { return false; }
    });
    output.innerHTML = results.length ? `<p>公开来源线索（需逐项确认是否为文件全文及适用版本）：</p>${results.map(row => `<p><a href="${escapeHtml(row.url)}" target="_blank" rel="noopener">${escapeHtml(row.title)} ↗</a> · ${escapeHtml(row.source)}</p>`).join('')}` : '<p>暂未找到公开来源，请换关键词或联系发布机关。</p>';
  } catch (e) { output.innerHTML = `<p>公开来源检索失败：${escapeHtml(e.message || '请稍后重试')}</p>`; }
  finally { button.disabled = false; button.textContent = '查找公开来源'; }
}

function selectAllNationalLawUpdates(checked) {
  document.querySelectorAll('.national-law-card:not([hidden]) .national-law-update-checkbox').forEach(el => { el.checked = checked; });
}

async function applySelectedNationalLawUpdates() {
  const items = Array.from(document.querySelectorAll('.national-law-card:not([hidden]) .national-law-update-checkbox:checked')).map(el => {
    const id = Number(el.dataset.itemId);
    const action = document.querySelector(`input[name="law-action-${id}"]:checked`).value;
    return { item_id: id, action };
  });
  if (!items.length) { showToast('请先勾选需要更新的法规', 'warning'); return; }
  const replace = items.filter(item => item.action === 'replace').length;
  if (!await confirmArticleTrashAction(`更新选中的 ${items.length} 部法规？`,
    `替换原文 ${replace} 部，另存新版本 ${items.length - replace} 部。替换前会保存可撤销快照并保留笔记，正文变化可能影响笔记定位。`, '确认更新')) return;
  const button = $('btn-national-law-apply');
  button.disabled = true; button.textContent = '正在更新…';
  try {
    const data = await apiFetch(`/api/national-laws/update-scans/${nationalLawScanId}/apply`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ items }),
    });
    const success = (data.results || []).filter(item => item.success).length;
    const failed = items.length - success;
    const failure = (data.results || []).find(item => !item.success);
    showToast(failed ? `成功 ${success}，失败 ${failed}：${failure?.error || '请重试'}` : `法规更新完成：成功 ${success}`, failed ? 'warning' : 'success');
    loadArticles(); loadStats(); loadDomains(); pollNationalLawScan();
  } catch (e) { showToast(e.message || '批量更新失败', 'error'); }
  finally { button.disabled = false; button.textContent = '更新选中项'; }
}

async function rollbackNationalLawUpdate(itemId) {
  if (!await confirmArticleTrashAction('撤销本次法规更新？', '将恢复更新前的正文。', '确认撤销')) return;
  try {
    await apiFetch(`/api/national-laws/updates/${itemId}/rollback`, { method: 'POST' });
    showToast('已恢复更新前版本');
    loadArticles(); pollNationalLawScan();
  } catch (e) { showToast(e.message || '撤销失败', 'error'); }
}


let currentArticleId = null;
let notesVisible = true;

async function openLocalFile(filename) {
  try {
    const response = await apiFetch(`/api/files/open?filename=${encodeURIComponent(filename)}`);
    if (response.success) {
      // File opened successfully
    } else {
      alert('打开文件失败：' + (response.message || '未知错误'));
    }
  } catch (e) {
    alert('打开文件失败：' + e.message);
  }
}

async function openLocalPath(path) {
  try {
    console.log('openLocalPath called with:', path);
    const response = await apiFetch(`/api/files/open_localpath?path=${encodeURIComponent(path)}`);
    console.log('openLocalPath response:', response);
    if (response.success) {
      // 文件已在系统默认应用中打开，但不显示提示（避免打扰用户）
    } else {
      alert('打开文件失败：' + (response.message || '未知错误'));
    }
  } catch (e) {
    console.error('openLocalPath error:', e);
    alert('打开文件失败：' + e.message);
  }
}
