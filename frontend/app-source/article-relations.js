
const RELATION_SOURCE_LABELS = { content: '正文', summary: '摘要', note: '阅读笔记' };
const RELATION_NODE_LABELS = { statute_provision: '法条', issue: '法律问题', case: '案例' };
const RELATION_MEANINGS = {
  cites: '本文引用该法条',
  applies: '本文将该法条作为裁判或论证依据',
  discusses: '本文讨论该法律问题',
  supports: '本文内容支持该结论',
  opposes: '本文内容反对该结论',
  limits: '本文对该结论设置限制或例外',
  distinguishes: '本文将其与其他规则或情形作出区别',
  related_to: '与本文内容一般相关',
};

function relationExcerpt(value, maxLength = 92) {
  const text = String(value || '')
    .replace(/<[^>]*>/g, ' ')
    .replace(/&nbsp;/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim();
  return text.length > maxLength ? `${text.slice(0, maxLength)}…` : text;
}

function relationPanelFor(tabId = '') {
  if (tabId) return document.getElementById(`article-relations-${tabId}`);
  return document.getElementById('relations-panel');
}

function relationApiOptions(payload) {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload || {}),
  };
}

async function registerArticleRelationOpen(articleId, tabId = '') {
  try {
    const estimate = await apiFetch(`/api/articles/${articleId}/relation-open`, { method: 'POST' });
    if (!estimate.prompt_required) return estimate;
    const confirmed = window.confirm(
      `这是一篇超长文章（${Number(estimate.characters || 0).toLocaleString()} 字符）。\n\n` +
      `完整 AI 识别预计分为 ${estimate.estimated_batches || 0} 批，可能产生较高费用。` +
      `当前已完成不调用 AI 的法条和别名识别。\n\n是否现在启动完整 AI 扫描？`
    );
    if (confirmed) {
      await scanArticleRelations(articleId, tabId, true, true);
    } else {
      await apiFetch(
        `/api/articles/${articleId}/relation-scan`,
        relationApiOptions({ use_ai: false, dismiss_ai_prompt: true })
      );
    }
    return estimate;
  } catch (error) {
    console.warn('关系识别初始化失败:', error);
    return null;
  }
}

async function loadArticleRelations(articleId, tabId = '') {
  const panel = relationPanelFor(tabId);
  const content = panel?.querySelector('.relations-panel-content') ||
                  (!tabId && document.getElementById('relations-panel-content'));
  if (!content) return;
  const request = content.relationRequest = Symbol();
  const isCurrent = () => content.isConnected && content.relationRequest === request &&
    Number(tabId ? $(tabId)?.dataset.articleId : currentArticleId) === Number(articleId);
  try {
    const data = await apiFetch(`/api/articles/${articleId}/relations`);
    if (!isCurrent()) return;
    renderArticleRelations(content, data, articleId, tabId);
    const body = tabId ? $(`tab-detail-body-${tabId}`) : $('detail-body');
    applyRelationHighlights(body, [...(data.confirmed || []), ...(data.candidates || [])]);
    if (tabId) scheduleTabNoteSync(tabId);
  } catch (error) {
    if (isCurrent()) content.innerHTML = `<div class="relations-empty">关联加载失败：${escapeHtml(error.message || String(error))}</div>`;
  }
}

function renderArticleRelations(container, data, articleId, tabId = '') {
  const labels = data.relation_labels || {};
  const confirmed = data.confirmed || [];
  const candidates = data.candidates || [];
  const backlinks = data.backlinks || [];
  const estimate = data.estimate || {};
  const relationOptions = Object.entries(labels).map(([value, label]) =>
    `<option value="${escapeAttr(value)}">${escapeHtml(label)}</option>`
  ).join('');
  const confirmedHtml = confirmed.length ? confirmed.map(item => `
    <div class="relation-link-card-wrap relation-confirmed-card">
      <button type="button" class="relation-link-card" onclick="openKnowledgeNode(${Number(item.target_node_id)})">
        <span class="relation-type-badge">${escapeHtml(labels[item.relation_type] || item.relation_type)}</span>
        <span>
          <b><i>${escapeHtml(RELATION_NODE_LABELS[item.node_type] || '知识')}</i>${escapeHtml(item.target_title)}</b>
          <small>${escapeHtml(RELATION_MEANINGS[item.relation_type] || '与本文相关')}</small>
          <small>${escapeHtml(RELATION_SOURCE_LABELS[item.source_kind] || item.source_kind)} · ${escapeHtml(relationExcerpt(item.mention_text))}</small>
        </span>
      </button>
      <button type="button" class="relation-locate-btn" data-relation-source="${escapeAttr(JSON.stringify({
        article_id: articleId,
        source_kind: item.source_kind,
        char_start: item.char_start,
        mention_text: item.mention_text,
      }))}" onclick="openRelationSourceButton(this)">定位原文</button>
    </div>`).join('') : '<div class="relations-empty">暂无已确认关联</div>';
  const candidateHtml = candidates.length ? candidates.slice(0, 30).map(item => `
    <div class="relation-candidate" data-mention-id="${Number(item.id)}" data-target-node-id="${Number(item.target_node_id)}">
      <button type="button" class="relation-candidate-title" onclick="openKnowledgeNode(${Number(item.target_node_id)})">
        <b><i>${escapeHtml(RELATION_NODE_LABELS[item.node_type] || '知识')}</i>${escapeHtml(item.target_title)}</b>
        <small>${escapeHtml(RELATION_MEANINGS[item.relation_type] || '与本文相关')}</small>
        <small>${escapeHtml(RELATION_SOURCE_LABELS[item.source_kind] || item.source_kind)} · ${escapeHtml(relationExcerpt(item.mention_text))}</small>
      </button>
      <select class="relation-type-select" aria-label="关系类型">
        ${relationOptions.replace(`value="${escapeAttr(item.relation_type)}"`, `value="${escapeAttr(item.relation_type)}" selected`)}
      </select>
      <div class="relation-review-actions">
        <button type="button" class="btn-secondary relation-review-locate" data-relation-source="${escapeAttr(JSON.stringify({
          article_id: articleId,
          source_kind: item.source_kind,
          char_start: item.char_start,
          mention_text: item.mention_text,
        }))}" onclick="openRelationSourceButton(this)">定位</button>
        <button type="button" class="btn-primary" onclick="reviewRelationMention(${Number(item.id)}, 'confirmed', ${articleId}, '${escapeAttr(tabId)}', this)">确认</button>
        <button type="button" class="btn-secondary" onclick="confirmSameTargetRelations(${Number(item.target_node_id)}, ${articleId}, '${escapeAttr(tabId)}')">确认同类</button>
        <button type="button" class="btn-link-danger" onclick="reviewRelationMention(${Number(item.id)}, 'rejected', ${articleId}, '${escapeAttr(tabId)}', this)">忽略</button>
      </div>
    </div>`).join('') : '<div class="relations-empty">没有待确认提及</div>';
  const backlinkHtml = backlinks.length ? backlinks.map(item => `
    <button type="button" class="relation-link-card backlink" data-relation-source="${escapeAttr(JSON.stringify({
      article_id: item.source_article_id,
      source_kind: item.source_kind,
      char_start: item.char_start,
      mention_text: item.mention_text,
    }))}" onclick="openRelationSourceButton(this)">
      <span class="relation-back-arrow">←</span>
      <span><b>${escapeHtml(item.source_title)}</b><small>定位引用 · ${escapeHtml(relationExcerpt(item.mention_text))}</small></span>
    </button>`).join('') : '<div class="relations-empty">暂无其他文章引用本文</div>';
  const aiAction = estimate.long_article && !estimate.cached_ai
    ? `<button type="button" class="relation-ai-scan" onclick="confirmLongArticleRelationScan(${articleId}, '${escapeAttr(tabId)}', ${Number(estimate.characters || 0)}, ${Number(estimate.estimated_batches || 0)})">AI 完整扫描（${Number(estimate.estimated_batches || 0)} 批）</button>`
    : '';
  container.innerHTML = `
    ${aiAction}
    <div class="relations-overview" aria-label="关联概览">
      <div><strong>${confirmed.length}</strong><span>已关联</span></div>
      <div><strong>${candidates.length}</strong><span>待确认</span></div>
      <div><strong>${backlinks.length}</strong><span>引用本文</span></div>
    </div>
    <details class="relation-group relation-group-confirmed" open>
      <summary>
        <span><strong>已关联</strong><small>已经人工确认的知识关系</small></span>
        <em>${confirmed.length}</em>
      </summary>
      <div class="relation-group-body">${confirmedHtml}</div>
    </details>
    <details class="relation-group relation-group-candidates" ${candidates.length ? 'open' : ''}>
      <summary>
        <span><strong>待确认</strong><small>核验关系类型后再加入知识网络</small></span>
        <em>${candidates.length}</em>
      </summary>
      <div class="relation-group-body">${candidateHtml}</div>
    </details>
    <details class="relation-group relation-group-backlinks">
      <summary>
        <span><strong>引用本文</strong><small>其他文章对本文知识节点的引用</small></span>
        <em>${backlinks.length}</em>
      </summary>
      <div class="relation-group-body">${backlinkHtml}</div>
    </details>`;
}

async function reviewRelationMention(mentionId, status, articleId, tabId = '', button = null) {
  const card = button?.closest('.relation-candidate');
  const relationType = card?.querySelector('.relation-type-select')?.value;
  if (button) button.disabled = true;
  try {
    await apiFetch(`/api/knowledge-mentions/${mentionId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status, relation_type: relationType || undefined }),
    });
    await loadArticleRelations(articleId, tabId);
  } catch (error) {
    showToast(error.message || '关联审核失败', 'error');
    if (button) button.disabled = false;
  }
}

async function confirmSameTargetRelations(targetNodeId, articleId, tabId = '') {
  const panel = relationPanelFor(tabId);
  const cards = [...(panel?.querySelectorAll(`.relation-candidate[data-target-node-id="${targetNodeId}"]`) || [])];
  for (const card of cards) {
    const mentionId = Number(card.dataset.mentionId || 0);
    const relationType = card.querySelector('.relation-type-select')?.value;
    if (!mentionId) continue;
    await apiFetch(`/api/knowledge-mentions/${mentionId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status: 'confirmed', relation_type: relationType || undefined }),
    });
  }
  await loadArticleRelations(articleId, tabId);
}

async function scanArticleRelations(articleId, tabId = '', useAi = false, confirmedLong = false) {
  try {
    const result = await apiFetch(
      `/api/articles/${articleId}/relation-scan`,
      relationApiOptions({ use_ai: !!useAi, confirmed_long_article_cost: !!confirmedLong })
    );
    if (useAi) {
      if (tabId && result.ai_created) loadArticleKnowledge(tabId, articleId);
      showToast(result.ai_created ? 'AI 关系扫描已加入队列' :
        (result.ai_reason === 'cached' ? '已复用现有 AI 扫描结果' : '已完成规则识别'));
    } else {
      showToast(`已完成本地识别，新增 ${result.rule_scan?.created || 0} 条候选`);
    }
    await loadArticleRelations(articleId, tabId);
    return result;
  } catch (error) {
    showToast(error.message || '关系识别失败', 'error');
    return null;
  }
}

function scanCurrentArticleRelations(useAi = false) {
  const articleId = state.currentArticle?.id || currentArticleId;
  if (articleId) scanArticleRelations(articleId, '', useAi, false);
}

function toggleRelationsPanel(force) {
  const panel = document.getElementById('relations-panel');
  if (!panel) return;
  const shouldShow = typeof force === 'boolean' ? force : panel.classList.contains('hidden');
  panel.classList.toggle('hidden', !shouldShow);
  if (shouldShow) {
    const articleId = state.currentArticle?.id || currentArticleId;
    if (articleId) loadArticleRelations(articleId);
  }
}

function toggleTabRelationsPanel(tabId, force) {
  const panel = relationPanelFor(tabId);
  if (!panel) return;
  const shouldShow = typeof force === 'boolean' ? force : panel.classList.contains('hidden');
  panel.classList.toggle('hidden', !shouldShow);
  const toggle = $(tabId)?.querySelector('.reader-relations-toggle');
  toggle?.setAttribute('aria-expanded', String(shouldShow));
  if (!shouldShow && panel.contains(document.activeElement)) toggle?.focus({preventScroll: true});
  if (shouldShow) {
    dismissReaderOverlays(tabId);
    const articleId = Number(document.getElementById(tabId)?.dataset?.articleId || 0);
    if (articleId) loadArticleRelations(articleId, tabId);
  }
}

function confirmLongArticleRelationScan(articleId, tabId, characters, batches) {
  const confirmed = window.confirm(
    `正文共 ${Number(characters || 0).toLocaleString()} 字符，预计调用 ${batches || 0} 个 AI 批次。\n\n确认启动完整扫描？`
  );
  if (confirmed) scanArticleRelations(articleId, tabId, true, true);
}

function applyRelationHighlights(root, mentions) {
  if (!root) return;
  const parents = new Set();
  root.querySelectorAll('mark.knowledge-relation-mark').forEach(mark => {
    parents.add(mark.parentNode);
    mark.replaceWith(...mark.childNodes);
  });
  parents.forEach(parent => parent.normalize());
  const usable = (mentions || []).filter(item =>
    item.source_kind === 'content' && item.mention_text &&
    item.mention_text.length >= 2 && item.mention_text.length <= 120
  ).slice(0, 100);
  if (!usable.length) return;
  bindReaderAnnotations(root);

  // 按接口顺序保留「每条提及取第一个未标注位置」的优先级。
  // 游标只向前，后续提及先复用已走过的片段，短文命中时无需遍历余下正文。
  const nodes = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
    acceptNode(node) {
      return node.length < 2 || node.parentElement.closest('[data-reader-source-toc],mark,button,script,style,.note-anchor-badge,.pdf-page-note-badge,.pdf-source-text')
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT;
    },
  });
  for (const item of usable) {
    for (let i = 0; ; i++) {
      const node = nodes[i] || walker.nextNode();
      if (!node) break;
      if (i === nodes.length) nodes.push(node);
      const index = node.data.indexOf(item.mention_text);
      if (index < 0) continue;
      const tail = node.splitText(index + item.mention_text.length);
      const match = node.splitText(index);
      if (node === walker.currentNode) walker.currentNode = tail;
      nodes.splice(i + 1, 0, tail);
      const mark = document.createElement('mark');
      mark.className = `knowledge-relation-mark ${item.status}`;
      mark.dataset.nodeId = item.target_node_id;
      mark.title = `${item.target_title || '关联知识'}（${item.status === 'confirmed' ? '已确认' : '待确认'}）`;
      mark.setAttribute('role', 'link');
      mark.tabIndex = 0;
      match.replaceWith(mark);
      mark.appendChild(match);
      break;
    }
  }
}

async function openKnowledgeNode(nodeId) {
  try {
    const node = await apiFetch(`/api/knowledge-nodes/${nodeId}`);
    let overlay = document.getElementById('knowledge-node-modal');
    if (!overlay) {
      overlay = document.createElement('div');
      overlay.id = 'knowledge-node-modal';
      overlay.className = 'modal-overlay';
      overlay.addEventListener('click', event => {
        if (event.target === overlay) overlay.classList.remove('open');
      });
      document.body.appendChild(overlay);
    }
    const labels = node.relation_labels || {};
    const backlinks = node.backlinks || [];
    const nodeTypeLabel = RELATION_NODE_LABELS[node.node_type] || '知识节点';
    let contentHtml = '';
    if (node.node_type === 'statute_provision') {
      contentHtml = node.source_text ? `
        <section class="knowledge-node-content">
          <h3>法条原文</h3>
          <div class="knowledge-node-source">${escapeHtml(node.source_text).replace(/\n/g, '<br>')}</div>
          <button type="button" class="btn-secondary knowledge-node-open-source"
                  data-relation-source="${escapeAttr(JSON.stringify({
                    article_id: node.article_id,
                    source_kind: 'content',
                    char_start: node.source_char_start,
                    mention_text: node.source_text,
                  }))}"
                  onclick="openRelationSourceButton(this);document.getElementById('knowledge-node-modal').classList.remove('open')">
            在法规原文中打开并定位
          </button>
        </section>` : '';
    } else if (node.node_type === 'issue') {
      const claims = node.claims || [];
      contentHtml = `
        <section class="knowledge-node-content">
          <h3>该问题下的法律结论 ${claims.length}</h3>
          ${claims.length ? claims.map(claim => `
            <article class="knowledge-node-claim">
              <strong>${escapeHtml(claim.statement || '')}</strong>
              ${claim.conditions_text ? `<p><b>适用条件：</b>${escapeHtml(claim.conditions_text)}</p>` : ''}
              ${claim.exceptions_text ? `<p><b>例外或限制：</b>${escapeHtml(claim.exceptions_text)}</p>` : ''}
              ${(claim.evidence || []).length ? `
                <div class="knowledge-node-evidence">
                  ${(claim.evidence || []).slice(0, 3).map(evidence => `
                    <button type="button" data-relation-source="${escapeAttr(JSON.stringify({
                      article_id: evidence.article_id,
                      source_kind: 'content',
                      char_start: evidence.char_start,
                      mention_text: evidence.quote,
                    }))}" onclick="openRelationSourceButton(this);document.getElementById('knowledge-node-modal').classList.remove('open')">
                      来源：${escapeHtml(evidence.article_title || '文章')} · ${escapeHtml(relationExcerpt(evidence.quote, 70))}
                    </button>`).join('')}
                </div>` : ''}
            </article>`).join('') : '<div class="relations-empty">该问题尚无已提取的具体法律结论。</div>'}
        </section>`;
    } else if (node.node_type === 'case') {
      contentHtml = `
        <section class="knowledge-node-content">
          <h3>案例内容</h3>
          <div class="knowledge-node-source">${escapeHtml(node.source_text || '暂无摘要')}</div>
          ${node.article_id ? `
            <button type="button" class="btn-secondary knowledge-node-open-source"
                    data-relation-source="${escapeAttr(JSON.stringify({
                      article_id: node.article_id,
                      source_kind: 'content',
                      char_start: 0,
                      mention_text: node.title,
                    }))}"
                    onclick="openRelationSourceButton(this);document.getElementById('knowledge-node-modal').classList.remove('open')">
              打开案例文章
            </button>` : ''}
        </section>`;
    }
    overlay.innerHTML = `
      <div class="modal knowledge-node-dialog">
        <div class="modal-header">
          <div class="knowledge-node-heading" data-node-symbol="${escapeAttr(
            node.node_type === 'statute_provision' ? '法' : node.node_type === 'issue' ? '问' : '案'
          )}">
            <span class="knowledge-node-type">${escapeHtml(nodeTypeLabel)}</span>
            <h2>${escapeHtml(node.title)}</h2>
            <p>权威原文与知识引用链</p>
          </div>
          <button class="btn-icon knowledge-node-close" aria-label="关闭关联详情" title="关闭"
                  onclick="document.getElementById('knowledge-node-modal').classList.remove('open')"><i class="apex-close-icon" aria-hidden="true"></i></button>
        </div>
        ${node.source_status === 'missing_source' ? '<div class="knowledge-node-warning">尚未收录权威原文，当前仅汇总引用关系。</div>' : ''}
        ${contentHtml}
        <div class="knowledge-node-backlinks">
          <div class="knowledge-node-section-head">
            <div><h3>反向引用</h3><p>以下内容引用或适用本知识节点</p></div>
            <em>${backlinks.length}</em>
          </div>
          ${backlinks.length ? backlinks.map(item => `
            <button class="relation-link-card backlink" data-relation-source="${escapeAttr(JSON.stringify({
              article_id: item.source_article_id,
              source_kind: item.source_kind,
              char_start: item.char_start,
              mention_text: item.mention_text,
            }))}" onclick="openRelationSourceButton(this);document.getElementById('knowledge-node-modal').classList.remove('open')">
              <span class="relation-type-badge">${escapeHtml(labels[item.relation_type] || item.relation_type)}</span>
              <span>
                <b>${escapeHtml(item.source_title)}</b>
                <small>${escapeHtml(RELATION_MEANINGS[item.relation_type] || '与本文相关')}</small>
                <small>点击后定位引用 · ${escapeHtml(relationExcerpt(item.context_text || item.mention_text, 110))}</small>
              </span>
            </button>`).join('') : '<div class="relations-empty">暂无已确认引用</div>'}
        </div>
      </div>`;
    overlay.classList.add('open');
  } catch (error) {
    showToast(error.message || '知识节点加载失败', 'error');
  }
}

function openRelationSource(item) {
  const articleId = Number(item?.article_id || 0);
  if (!articleId) return;
  if (item.source_kind === 'content' && item.char_start !== null && item.char_start !== undefined && Number.isFinite(Number(item.char_start))) {
    state.pendingScrollOffset = Number(item.char_start);
    state.pendingCitationQuote = item.mention_text || '';
  } else {
    state.pendingHighlight = item.mention_text || '';
  }
  openArticleInTab(articleId, item.title || '文章详情');
}

function openRelationSourceButton(button) {
  try {
    openRelationSource(JSON.parse(button?.dataset?.relationSource || '{}'));
  } catch (error) {
    console.warn('无法解析反向引用位置:', error);
  }
}

const KNOWLEDGE_STATUS_LABELS = {
  pending: '待审核', approved: '已通过', rejected: '已驳回',
  needs_review: '需复核', merged: '已合并', queued: '等待提取',
  running: '正在提取', completed: '提取完成', failed: '提取失败', cancelled: '已取消', skipped: '已跳过',
};

function knowledgeRetryReason(error) {
  const reason = String(error || '');
  if (/402|余额不足/.test(reason)) return '上次 AI 服务返回 402，请核对余额或切换模型后重试';
  if (/长度限制|JSON|未生成可显示/.test(reason)) return '上次模型输出不完整，可重试未完成的批次';
  if (/断开|中断|超时|disconnect|timeout/i.test(reason)) return '上次连接中断，可重试未完成的批次';
  return reason || '上次提取未完成，请重试';
}

function resumeArticleKnowledgePolling() {
  if (document.hidden) return;
  const tabId = tabState.activeTabId;
  const panel = document.getElementById('article-knowledge-' + tabId);
  if (panel?.pendingArticleId) loadArticleKnowledge(tabId, panel.pendingArticleId);
}

document.addEventListener('visibilitychange', resumeArticleKnowledgePolling);

async function loadArticleKnowledge(tabId, articleId) {
  const panel = document.getElementById(`article-knowledge-${tabId}`);
  const content = panel?.querySelector('.article-knowledge-content');
  if (!content) return;
  const meta = panel.querySelector('.article-knowledge-meta');
  const toggle = panel.querySelector('.article-knowledge-toggle');
  const refresh = panel.querySelector('.article-knowledge-refresh');
  clearTimeout(panel.knowledgeTimer);
  const request = panel.knowledgeRequest = Symbol();
  function poll() {
    panel.knowledgeTimer = setTimeout(() => {
      if (panel.isConnected && tabState.activeTabId === tabId) resumeArticleKnowledgePolling();
    }, 3000);
  }
  try {
    const data = await apiFetch(`/api/articles/${articleId}/knowledge`);
    if (!panel.isConnected || panel.knowledgeRequest !== request) return;
    updateReaderAuthor(articleId, data.author);
    const job = data.outdated ? null : data.job;
    const active = ['queued', 'running'].includes(job?.status);
    const failed = job?.status === 'failed';
    const progress = job?.total_batches ? ` ${job.processed_batches || 0}/${job.total_batches} 批` : '';
    panel.pendingArticleId = active ? articleId : null;
    if (active) poll();
    const claims = (data.claims || []).filter(c => !['merged', 'rejected'].includes(c.review_status));
    const action = failed && job.processed_batches ? '继续提取' : '重新提取';
    refresh.disabled = active;
    refresh.title = active ? '正在提取' : 'AI ' + action;
    refresh.setAttribute('aria-label', refresh.title);
    const state = active ? JSON.stringify([job.id, job.status, progress, claims.map(c => [c.id, c.updated_at])]) : '';
    if (active && panel.knowledgeState === state) return;
    panel.knowledgeState = state;
    toggle.hidden = !claims.length;
    toggle.onclick = null;
    const label = data.outdated ? '正文已更新' :
      failed ? (job.processed_batches ? '已完成' + progress : claims.length ? '更新中断' : '上次未完成') :
      active ? KNOWLEDGE_STATUS_LABELS[job.status] + progress :
      KNOWLEDGE_STATUS_LABELS[job?.status] || '尚未提取';
    const jobBadge = `<span class="knowledge-status ${escapeAttr(job?.status || 'idle')}">${escapeHtml(label)}</span>`;
    meta.innerHTML = (claims.length ? `<span>${claims.length} 条结论</span>` : '') +
      (!claims.length || data.outdated || (job && job.status !== 'completed') ? jobBadge : '');
    const previousScroll = content.querySelector('.article-knowledge-list')?.scrollTop || 0;
    content.replaceChildren();
    if (failed || data.outdated) {
      const reason = failed ? knowledgeRetryReason(job.error) : '可按最新正文提取';
      content.innerHTML = `<div class="article-knowledge-empty"><span>${escapeHtml(reason)}</span>
        <button class="article-knowledge-source" type="button">${action}</button></div>`;
      content.querySelector('button').onclick = () => refresh.click();
    }
    if (!claims.length) {
      if (!active && !content.firstChild) content.innerHTML = '<div class="article-knowledge-empty">暂无关联结论</div>';
      return;
    }
    const expanded = toggle.getAttribute('aria-expanded') === 'true';
    const listId = `article-knowledge-list-${escapeAttr(tabId)}`;
    content.insertAdjacentHTML('beforeend', `<div id="${listId}" class="article-knowledge-list" role="region" aria-label="关联知识结论">
      ${renderArticleKnowledgeClaim(claims[0], tabId)}
    </div>`);
    const list = content.lastElementChild;
    function showAll(open) {
      // 初始只构建首条。首开才添加其余结论，收起时保留已渲染的节点。
      if (open && claims.length > 1 && !list.lastElementChild.matches('.article-knowledge-more')) {
        const more = document.createElement('div');
        more.className = 'article-knowledge-more';
        more.innerHTML = claims.slice(1).map(claim => renderArticleKnowledgeClaim(claim, tabId)).join('');
        list.appendChild(more);
      }
      if (!open) list.scrollTop = 0;
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? '收起关联知识' : '展开关联知识');
      toggle.querySelector('span').textContent = open ? '收起' : claims.length > 1 ? '展开全部' : '展开详情';
      list.classList.toggle('is-expanded', open);
      list.classList.toggle('is-preview', !open);
      if (open) list.tabIndex = 0;
      else list.removeAttribute('tabindex');
      scheduleTabNoteSync(tabId);
    }
    showAll(expanded);
    if (expanded) list.scrollTop = previousScroll;
    toggle.onclick = () => showAll(!list.classList.contains('is-expanded'));
  } catch (error) {
    if (!panel.isConnected || panel.knowledgeRequest !== request) return;
    panel.knowledgeState = null;
    if (panel.pendingArticleId) {
      meta.textContent = '进度更新中断，正在重连';
      poll();
      return;
    }
    toggle.hidden = true;
    toggle.onclick = null;
    meta.textContent = '';
    content.innerHTML = `<div class="article-knowledge-empty">关联知识加载失败：${escapeHtml(error.message || String(error))}</div>`;
  }
}

function renderArticleKnowledgeClaim(claim, tabId) {
  const claimId = Number(claim?.id || 0);
  const evidenceItems = Array.isArray(claim?.evidence) ? claim.evidence : [];
  const evidence = evidenceItems[0] || null;
  const paragraphLabel = evidence?.paragraph_index ? `第 ${evidence.paragraph_index} 段` : '对应原文';
  const sourceButton = evidence ? `
    <button type="button" class="article-knowledge-source"
            data-char-start="${escapeAttr(String(evidence.char_start ?? ''))}"
            data-quote="${escapeAttr(evidence.quote || '')}"
            onclick="jumpToArticleKnowledgeSource('${escapeAttr(tabId)}', this)"
            title="在当前文章中定位并高亮该结论的原文依据">
      <span aria-hidden="true">↳</span> 查看原文 · ${escapeHtml(paragraphLabel)}${evidenceItems.length > 1 ? `（共 ${evidenceItems.length} 处）` : ''}
    </button>` : '';
  return `
    <div class="article-knowledge-item" data-claim-id="${claimId}">
      <button type="button" class="article-knowledge-main" onclick="openLegalKnowledgeTab(${claimId}, '${escapeAttr(tabId)}')"
              title="在法律知识中心中打开这条规则结论">
        <span class="article-knowledge-heading">
          <b>${escapeHtml(claim.issue_title || '未命名问题')} <span class="article-knowledge-open-icon" aria-hidden="true">↗</span></b>
          <span class="knowledge-status ${escapeHtml(claim.review_status)}">${escapeHtml(KNOWLEDGE_STATUS_LABELS[claim.review_status] || claim.review_status)}</span>
        </span>
        <small>${escapeHtml(claim.statement)}</small>
      </button>
      ${sourceButton}
    </div>`;
}

function jumpToArticleKnowledgeSource(tabId, button) {
  const rawOffset = button?.dataset?.charStart;
  const quote = button?.dataset?.quote || '';
  const charOffset = rawOffset !== '' && Number.isFinite(Number(rawOffset)) ? Number(rawOffset) : null;
  if (charOffset !== null) {
    scrollTabBodyToOffset(tabId, charOffset, quote);
  } else {
    const keyword = normalizeArticleNavigationKeyword(quote);
    if (keyword) highlightAndScrollInArticleTab(tabId, keyword);
  }
}

async function extractKnowledgeFromArticle(articleId, tabId, button) {
  if (button) button.disabled = true;
  try {
    await apiFetch(`/api/articles/${articleId}/knowledge-extract?force=true`, { method: 'POST' });
    showToast('已加入知识提取队列');
    await loadArticleKnowledge(tabId, articleId);
  } catch (error) {
    showToast(error.message || '知识提取任务创建失败', 'error');
  } finally {
    if (button) button.disabled = !!button.closest('.article-knowledge-panel')?.pendingArticleId;
  }
}

function getArticleTabScrollContainers(tabId) {
  const page = document.getElementById(tabId);
  if (!page) return [];
  return [
    page.querySelector('.tab-article-body'),
    page.querySelector('.tab-article-content'),
    page.querySelector('.tab-article-detail'),
    page,
  ].filter(Boolean);
}
