
/* ─────────────────────────────────────────────
   国家法律法规数据库
───────────────────────────────────────────── */
let nationalLawScanId = null;
let nationalLawScanTimer = null;

async function loadNationalLawStatus() {
  const el = $('national-law-status');
  if (!el || el.dataset.loaded === '1') return;
  el.textContent = '正在检查国家法律法规数据库连接…';
  try {
    const data = await apiFetch('/api/national-laws/status');
    el.dataset.loaded = '1';
    el.textContent = data.connected ? '已连接 · 默认检索有效及尚未生效法规' : '暂未连接';
  } catch (e) {
    el.textContent = `连接检查失败：${e.message}`;
  }
}

function nationalLawMeta(law) {
  return [law.status_label, law.category, law.issuer, law.published_at ? `公布 ${law.published_at}` : '', law.effective_at ? `施行 ${law.effective_at}` : '']
    .filter(Boolean).map(value => `<span>${escapeHtml(value)}</span>`).join('');
}

async function searchNationalLaws() {
  const query = $('national-law-query').value.trim();
  if (!query) { $('national-law-query').focus(); return; }
  const button = $('btn-national-law-search');
  const list = $('national-law-search-results');
  button.disabled = true;
  list.innerHTML = '<div class="national-law-card">正在检索国家法律法规数据库…</div>';
  try {
    const data = await apiFetch('/api/national-laws/search', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      // Official fuzzy title search tokenizes long Chinese titles too broadly; use phrase matching
      // here so the candidate list stays centered on the law name entered by the user.
      body: JSON.stringify({ query, search_scope: 'title', exact: true, statuses: [3, 4], limit: 12 }),
    });
    const rows = data.results || [];
    if (!rows.length) {
      list.innerHTML = '<div class="national-law-card">未找到有效或尚未生效的匹配法规。</div>';
      return;
    }
    list.innerHTML = rows.map(law => `
      <div class="national-law-card">
        <div class="national-law-card-head">
          <div class="national-law-card-title">${escapeHtml(law.title)}</div>
          <span class="national-law-badge">${escapeHtml(law.status_label || '未知')}</span>
        </div>
        <div class="national-law-card-meta">${nationalLawMeta(law)}</div>
        <div class="national-law-item-actions">
          <a class="btn-secondary" href="${escapeHtml(law.source_url)}" target="_blank" rel="noopener">查看官方原文</a>
          <button class="btn-primary" onclick="importNationalLaw('${escapeHtml(law.bbbs)}', this)">收录到知识库</button>
        </div>
      </div>`).join('');
  } catch (e) {
    list.innerHTML = `<div class="national-law-card"><span class="national-law-badge error">检索失败</span>${escapeHtml(e.message)}</div>`;
  } finally {
    button.disabled = false;
  }
}

async function importNationalLaw(bbbs, button) {
  button.disabled = true;
  button.textContent = '正在下载并解析…';
  try {
    let data = await apiFetch('/api/national-laws/import', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ bbbs, conflict_action: 'confirm' }),
    });
    if (data.requires_confirmation) {
      const conflict = (data.conflicts || [])[0];
      const replace = window.confirm(
        `知识库中已有同名文章《${conflict?.title || data.law?.title || ''}》。\n\n` +
        '点击“确定”覆盖原文章并保留笔记、收藏和标签；点击“取消”另存为新版本。'
      );
      data = await apiFetch('/api/national-laws/import', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          bbbs, conflict_action: replace ? 'replace' : 'new_version',
          article_id: replace ? conflict.id : null,
        }),
      });
    }
    button.textContent = data.duplicate ? '已收录' : '收录成功';
    showToast(data.duplicate ? '该法规已在知识库中' : '国家法规已收录');
    loadArticles(); loadStats(); loadDomains(); loadAuthors();
  } catch (e) {
    button.disabled = false;
    button.textContent = '重新收录';
    showToast(e.message || '法规收录失败', 'error');
  }
}

async function startNationalLawUpdateScan(articleIds = null) {
  const button = $('btn-national-law-scan');
  button.disabled = true;
  try {
    const options = { method: 'POST' };
    if (articleIds) { options.headers = { 'Content-Type': 'application/json' }; options.body = JSON.stringify({article_ids: articleIds}); }
    const data = await apiFetch('/api/national-laws/update-scans', options);
    nationalLawScanId = data.scan_id;
    localStorage.setItem('nationalLawScanId', String(nationalLawScanId));
    $('national-law-scan').style.display = 'block';
    pollNationalLawScan();
  } catch (e) {
    showToast(e.message || '无法启动法规检测', 'error');
    button.disabled = false;
  }
}

async function loadNationalLawLibrary() {
  const container = $('national-law-library-items');
  if (!container) return;
  container.textContent = '正在读取知识库…';
  try {
    const data = await apiFetch('/api/national-laws/library');
    const items = (data.items || []).filter(item => item.is_candidate);
    container.innerHTML = items.map(item => `<label class="national-law-library-item">
      <input type="checkbox" value="${Number(item.id)}" onchange="updateNationalLawSelection()">
      <span class="national-law-library-title">${escapeHtml(item.title)}</span>
      <span class="national-law-badge ${item.bbbs ? 'current' : ''}">${escapeHtml(item.category || '待核对来源')}</span>
      ${item.status_label ? `<small>${escapeHtml(item.status_label)}</small>` : ''}
    </label>`).join('') || '<p class="national-law-empty">知识库中暂无符合条件的法规。</p>';
    $('national-law-library-count').textContent = `${items.length} 篇法规候选`;
    filterNationalLawLibrary($('national-law-library-query').value);
    updateNationalLawSelection();
  } catch (e) { container.textContent = `读取失败：${e.message}`; }
}

function scanSelectedNationalLaws() {
  const ids = [...document.querySelectorAll('#national-law-library-items input:checked')].map(el => Number(el.value));
  if (!ids.length) { showToast('请选择要检测的法规', 'warning'); return; }
  startNationalLawUpdateScan(ids);
}

function updateNationalLawSelection() {
  const count = document.querySelectorAll('#national-law-library-items input:checked').length;
  $('national-law-library-selected').textContent = `已选 ${count} 篇`;
  $('btn-national-law-selected').disabled = count === 0;
}

function filterNationalLawLibrary(value) {
  const query = value.trim().toLocaleLowerCase();
  const rows = [...document.querySelectorAll('#national-law-library-items .national-law-library-item')];
  for (const row of rows) row.hidden = !row.textContent.toLocaleLowerCase().includes(query);
  $('national-law-library-empty').hidden = !rows.length || rows.some(row => !row.hidden);
}

async function loadArticleLawInfo(page, articleId) {
  try {
    const data = await apiFetch(`/api/national-laws/library/${Number(articleId)}`);
    if (!page.isConnected || Number(page.dataset.articleId) !== Number(articleId) || !data.is_candidate) return;
    const target = page.querySelector('.article-law-info');
    if (!target) return;
    const tags = data.bbbs ? [data.category || '规范性文件', data.status_label || '效力待核验', data.effective_at ? `施行 ${data.effective_at}` : '施行时间未知'] : ['疑似规范性文件', '待核对官方来源'];
    target.innerHTML = tags.map((tag, index) => `<span class="article-law-badge ${index === 0 ? 'article-law-kind' : ''}">${index === 0 ? '<span aria-hidden="true">▤</span>' : ''}${escapeHtml(tag)}</span>`).join('') + `<button type="button" class="article-law-check" title="检测修订与效力" aria-label="检测修订与效力" onclick="checkArticleNationalLaw(${Number(articleId)})"><span aria-hidden="true">↻</span><span>检测</span></button>`;
  } catch (_) { /* Existing offline article reading remains available. */ }
}

function checkArticleNationalLaw(articleId) {
  openSubmitModal();
  switchSubmitModalTab('national-law', {skipResume: true});
  startNationalLawUpdateScan([articleId]);
}

async function resumeNationalLawScan() {
  const saved = Number(localStorage.getItem('nationalLawScanId') || 0);
  if (saved) {
    if (nationalLawScanId === saved) return;
    nationalLawScanId = saved;
    $('national-law-scan').style.display = 'block';
    pollNationalLawScan();
    return;
  }
  try {
    const data = await apiFetch('/api/national-laws/update-scans/latest');
    if (!data.scan) return;
    nationalLawScanId = data.scan.id;
    localStorage.setItem('nationalLawScanId', String(nationalLawScanId));
    $('national-law-scan').style.display = 'block';
    renderNationalLawScan(data);
    if (['queued', 'running'].includes(data.scan.status)) pollNationalLawScan();
  } catch (_) {
    // The tab remains usable even when no persisted reminder can be restored.
  }
}

async function pollNationalLawScan() {
  if (!nationalLawScanId) return;
  const requestedId = nationalLawScanId;
  clearTimeout(nationalLawScanTimer);
  try {
    const data = await apiFetch(`/api/national-laws/update-scans/${nationalLawScanId}`);
    if (requestedId !== nationalLawScanId) return;
    renderNationalLawScan(data);
    if (['queued', 'running'].includes(data.scan.status)) {
      nationalLawScanTimer = setTimeout(pollNationalLawScan, 1500);
    } else {
      $('btn-national-law-scan').disabled = false;
      document.querySelectorAll('[data-article-id]').forEach(page => {
        if (page.querySelector('.article-law-info')) loadArticleLawInfo(page, Number(page.dataset.articleId));
      });
      loadNationalLawLibrary();
    }
  } catch (e) {
    syncNationalLawScanGlow({status: 'interrupted'});
    $('national-law-scan-summary').innerHTML = `<div class="national-law-scan-status"><span>无法读取检测状态，任务可能仍在进行：${escapeHtml(e.message)}</span><button type="button" class="btn-secondary" onclick="pollNationalLawScan()">重试状态</button><button type="button" class="btn-secondary" onclick="stopNationalLawScan()">停止检测</button></div>`;
    $('btn-national-law-scan').disabled = false;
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
  if (['queued', 'running'].includes(scan.status)) {
    pane.hidden = false;
    if (!nationalLawScanGlow) nationalLawScanGlow = startSummaryGenerationGlow(pane, '正在核验法规…', null);
    nationalLawScanGlow.setStatus(`正在核验法规 ${Number(scan.processed || 0)}/${Number(scan.total || 0)}`);
  } else if (nationalLawScanGlow) {
    const previous = nationalLawScanGlow;
    nationalLawScanGlow = null;
    previous.finish().then(() => { if (!nationalLawScanGlow) pane.hidden = true; });
  } else {
    pane.hidden = true;
  }
}

function renderNationalLawScan(data) {
  const scan = data.scan || {};
  const total = Number(scan.total || 0), processed = Number(scan.processed || 0);
  const pct = total ? Math.min(100, Math.round(processed / total * 100)) : (scan.status === 'completed' ? 100 : 0);
  const running = ['queued', 'running'].includes(scan.status);
  syncNationalLawScanGlow(scan);
  $('national-law-scan-summary').innerHTML = `
    <div class="national-law-scan-heading"><div><span class="national-law-scan-eyebrow">法规核验</span><strong>${running ? '正在检测' : '检测结果'}</strong></div><span>${processed} / ${total} 篇</span></div>
    <div class="national-law-scan-summary">
      <div class="national-law-stat"><strong>${processed}/${total}</strong>已检测</div>
      <div class="national-law-stat"><strong>${(scan.pending_matches || 0) + (data.items || []).filter(item => item.status === "review" || (item.status === "update_available" && item.detail?.comparison_version !== 2)).length}</strong>待核对</div>
      <div class="national-law-stat"><strong>${(data.items || []).filter(item => item.status === "update_available" && item.detail?.comparison_version === 2).length}</strong>官方新版</div>
      <div class="national-law-stat"><strong>${scan.current_count || 0}</strong>未发现变化</div>
      <div class="national-law-stat"><strong>${scan.failed_count || 0}</strong>未匹配/失败</div>
    </div>
    <div class="national-law-progress" role="progressbar" aria-label="法规检测进度" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><span style="width:${pct}%"></span></div>
    <div class="national-law-status national-law-scan-status"><span>${scan.status === 'completed' ? '检测完成，请核对需要处理的结果。' : scan.status === 'stopped' ? '检测已停止，可重新选择法规检测。' : ['failed','interrupted'].includes(scan.status) ? '检测中断，请重新检测。' : `已完成 ${processed}/${total} 篇，正在查询官方来源。`}</span>
    ${running ? '<button type="button" class="btn-secondary" onclick="stopNationalLawScan()">停止检测</button>' : ''}</div>`;
  const oldCount = (data.items || []).filter(item => item.status === 'update_available' && item.detail?.comparison_version !== 2).length;
  const items = (data.items || []).filter(item => !(item.status === 'update_available' && item.detail?.comparison_version !== 2));
  if (running && $('national-law-scan-items').contains(document.activeElement)) return;
  $('national-law-scan-items').innerHTML = (oldCount ? `<div class="national-law-card">${oldCount} 篇历史结果缺少对照依据。<button type="button" class="btn-secondary" onclick="startNationalLawUpdateScan()">重新检测全部法规</button></div>` : '') + items.map(item => {
    const detail = item.detail || {};
    const stale = item.status === 'update_available' && detail.comparison_version !== 2;
    const [label, badge] = stale ? ['请重新检测', ''] : nationalLawItemLabel(item.status);
    const candidates = item.candidates || [];
    const target = item.detail?.target || item.detail?.preferred || item.detail?.current || {};
    const candidateControl = item.status === 'pending_match' ? `
      ${candidates.length ? `<select class="national-law-candidate-select" id="national-law-candidate-${item.id}" onchange="updateNationalLawCandidatePreview(${item.id})">
        <option value="">请选择官方对应法规</option>
        ${candidates.map(c => `<option value="${escapeHtml(c.bbbs)}" data-title="${escapeHtml(c.title)}" data-issuer="${escapeHtml(c.issuer || '')}" data-status="${escapeHtml(c.status_label || '')}" data-date="${escapeHtml(c.published_at || '')}">${escapeHtml(c.title)}｜${escapeHtml(c.status_label || '效力未知')}｜${escapeHtml(c.published_at || '日期未知')}</option>`).join('')}
      </select><div id="national-law-preview-${item.id}" class="national-law-card-meta"></div><label><input type="checkbox" id="national-law-confirm-${item.id}">我已核对名称、发布机关和版本，确认是同一文件</label><button class="btn-primary" onclick="confirmNationalLawMatch(${item.id})">确认对应关系并检测</button>` : '<span>未找到候选法规</span>'}
    ` : '';
    const recovery = ['unmatched', 'pending_match', 'failed'].includes(item.status) ? `<div class="national-law-recovery">
      <p>${item.status === 'failed' ? '本次查询未能完成，请重试；这不表示文件无效。' : '国家法规库没有自动确认对应文件。这可能是名称不同，或文件未收录；不代表文件失效。'}</p>
      <div class="national-law-recovery-search"><input type="search" class="form-input" id="national-law-requery-${item.id}" placeholder="输入法规简称或关键词" aria-label="重新检索法规名称"><button type="button" class="btn-secondary" onclick="searchNationalLawItem(${item.id},this)">检索候选</button><button type="button" class="btn-secondary" data-title="${escapeHtml(item.local_title)}" onclick="searchNationalLawPublicSources(${item.id},this)">查找公开来源</button><button type="button" class="btn-secondary" onclick="startNationalLawUpdateScan([${Number(item.article_id)}])">重新检测</button></div>
      ${item.reference?.url === 'https://www.court.gov.cn/zixun/xiangqing/510381.html' ? `<p>找到法院公开报道：<a href="${escapeHtml(item.reference.url)}" target="_blank" rel="noopener">${escapeHtml(item.reference.title)} ↗</a>（${escapeHtml(item.reference.kind)}，不能用于正文替换或判断效力）。</p>` : ''}
      <div id="national-law-public-${item.id}"></div><p>没有合适候选时，可换关键词检索；地方工作指引也可向发布法院核实。原文章不会自动更改。</p></div>` : '';
    const updateControl = (item.status === 'update_available' || (item.status === 'review' && detail.content_changed)) && !stale && detail.local_content_hash ? `
      <label><input type="checkbox" class="national-law-update-checkbox" data-item-id="${item.id}">选择更新</label>
      <select class="national-law-action" data-item-id="${item.id}">
        <option value="replace">替换原文（保留笔记）</option>${item.status === 'update_available' ? '<option value="new_version">另存为新版本</option>' : ''}
      </select>` : '';
    const rollback = item.status === 'applied' ? `<button class="btn-secondary" onclick="rollbackNationalLawUpdate(${item.id})">撤销本次更新</button>` : '';
    return `<div class="national-law-card">
      <div class="national-law-card-head"><div class="national-law-card-title">${escapeHtml(item.local_title)}</div><span class="national-law-badge ${badge}">${escapeHtml(label)}</span></div>
      ${target.title ? `<div class="national-law-card-meta"><span>官方：${escapeHtml(target.title)}</span>${nationalLawMeta(target)}</div>` : ''}
      ${detail.new_version_available && !stale ? `<p>官方公布日期：${escapeHtml(detail.current?.published_at || '未知')} → ${escapeHtml(target.published_at || '未知')}</p>` : ''}
      ${detail.status_changed && !stale ? `<p>官方效力状态：${escapeHtml(detail.previous_status || '未知')} → ${escapeHtml(detail.current?.status_label || '未知')}</p>` : ''}
      ${item.status === 'review' && detail.content_changed && !detail.local_content_hash ? `<p>请重新检测以核对当前正文。<button type="button" class="btn-secondary" onclick="startNationalLawUpdateScan([${Number(item.article_id)}])">重新检测本文</button></p>` : ''}
      ${detail.content_changed && !stale ? `<details class="national-law-evidence"><summary>${detail.same_official_copy ? '官方存档版本一致，本地正文有差异' : '正文对照（差异本身不能确认修订）'}</summary>
        <p>最多展示 8 处差异，请结合官方原文核对。</p>
        ${(detail.excerpts || []).map(entry => `<section><strong>${escapeHtml(entry.location)}</strong><div class="national-law-evidence-grid">
        <div><small>知识库正文</small><p>${escapeHtml(entry.local || '无对应文字')}</p></div>
        <div><small>官方正文</small><p>${escapeHtml(entry.official || '无对应文字')}</p></div></div></section>`).join('')}
      </details>` : ''}
      ${target.bbbs ? `<a href="https://flk.npc.gov.cn/detail?id=${encodeURIComponent(target.bbbs)}&amp;title=${encodeURIComponent(target.title || item.local_title)}" target="_blank" rel="noopener">查看官方原文 ↗</a>` : ''}
      ${detail.court_source && ['https://www.court.gov.cn/zixun/xiangqing/199691.html','https://www.sdcourt.gov.cn/dzdcqfy/391933/392086/1456599/index.html'].includes(detail.court_source.url) ? `<p>正文来源：${escapeHtml(detail.court_source.source)}。会议纪要并非司法解释，具体适用须结合后续规定。</p><a href="${escapeHtml(detail.court_source.url)}" target="_blank" rel="noopener">查看法院公开原文 ↗</a>${detail.court_status ? `<p>效力信息：${escapeHtml(detail.court_status.label)}${detail.court_status.source ? `（${escapeHtml(detail.court_status.source)}标注）` : ''} · 检测于 ${escapeHtml((detail.court_status.checked_at || '').replace('T', ' ').slice(0, 19))}。${detail.court_status.url === 'https://fg.amac.org.cn/governmentrules_3854/flfg/sfjs/202402/t20240222_25178.html' ? `<a href="${escapeHtml(detail.court_status.url)}" target="_blank" rel="noopener">查看效力来源 ↗</a>` : ''}</p>` : ''}` : ''}
      ${item.error ? `<div class="national-law-card-meta"><span>${escapeHtml(item.error)}</span></div>` : ''}
      ${recovery}
      <div class="national-law-item-actions">${candidateControl}${updateControl}${rollback}</div>
    </div>`;
  }).join('') || (running ? '' : `<div class="national-law-empty-results">${oldCount ? '历史结果需要重新检测，请点击上方“一键检测更新”。' : '本次没有可显示的检测结果。'}</div>`);
  $('national-law-apply-bar').style.display = items.some(item => (item.status === 'update_available' || (item.status === 'review' && item.detail?.content_changed)) && item.detail?.comparison_version === 2 && item.detail?.local_content_hash) ? 'flex' : 'none';
}

async function confirmNationalLawMatch(itemId) {
  const select = $(`national-law-candidate-${itemId}`);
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

function updateNationalLawCandidatePreview(itemId) {
  const select = $(`national-law-candidate-${itemId}`), preview = $(`national-law-preview-${itemId}`);
  if (!select || !preview) return;
  const option = select.selectedOptions[0];
  $(`national-law-confirm-${itemId}`).checked = false;
  preview.innerHTML = select.value ? `<span>发布机关：${escapeHtml(option.dataset.issuer || '未知')}</span><span>效力：${escapeHtml(option.dataset.status || '未知')}</span><span>公布：${escapeHtml(option.dataset.date || '未知')}</span><a href="https://flk.npc.gov.cn/detail?id=${encodeURIComponent(select.value)}&amp;title=${encodeURIComponent(option.dataset.title || '')}" target="_blank" rel="noopener">查看官方原文 ↗</a>` : '';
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
  document.querySelectorAll('.national-law-update-checkbox').forEach(el => { el.checked = checked; });
}

async function applySelectedNationalLawUpdates() {
  const items = Array.from(document.querySelectorAll('.national-law-update-checkbox:checked')).map(el => {
    const id = Number(el.dataset.itemId);
    const action = document.querySelector(`.national-law-action[data-item-id="${id}"]`)?.value || 'replace';
    return { item_id: id, action };
  });
  if (!items.length) { showToast('请先勾选需要更新的法规', 'warning'); return; }
  if (!window.confirm(`将更新选中的 ${items.length} 部法规。替换前会保存可撤销快照，笔记会保留；如果原文内容发生变化，部分笔记的原文定位可能失效。是否继续？`)) return;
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
  if (!window.confirm('确认撤销本次法规更新并恢复更新前正文吗？')) return;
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
