/* Case-scoped knowledge results. Snapshot quotes remain tied to their analysis task. */
(function () {
  'use strict';
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const icon = name => `<svg class="workflow-icon" aria-hidden="true"><use href="#wf-${name}"/></svg>`;
  const types = {support:'支持论证',risk:'风险提示',procedure:'程序取证',background:'背景参考'};
  const pageSize = 10;
  const questionDrafts = new Map();
  let view = null;
  let briefLoad = null;

  function cancelBriefLoad() {
    if (!briefLoad) return;
    const {controller,button} = briefLoad;
    briefLoad = null;
    controller.abort();
    button.disabled = false;
  }

  function mountIntake({mount, api, currentCase, currentComposer = () => !mount.hidden, hasSources = () => false}) {
    cancelBriefLoad();
    const field = document.getElementById('knowledgeFocus');
    const fieldLabel = document.querySelector('label[for="knowledgeFocus"]');
    const position = document.getElementById('knowledgePosition');
    const draft = document.getElementById('draft');
    if (!mount.querySelector('#knowledgeIntakeContext')) {
      mount.classList.add('knowledge-intake');
      mount.innerHTML = `<div class="knowledge-query">
        <span class="knowledge-query-icon" aria-hidden="true">${icon('search')}</span>
        <div class="knowledge-query-body"><div id="knowledgeQuestionMount"></div><div id="knowledgeBriefAction" class="knowledge-brief-action"></div></div>
      </div>
      <details id="knowledgeIntakeContext" class="knowledge-intake-context">
        <summary><span>补充案情或材料 <small>选填</small></span>${icon('chevron')}</summary>
        <div class="knowledge-context-fields">
          <div id="knowledgeIntakeSource"></div>
          <div id="knowledgeIntakePosition"></div>
        </div>
      </details>
      <div class="knowledge-search-footer"></div>`;
      const button = document.createElement('button');
      button.id = 'knowledgeLoadBrief';
      button.className = 'button small';
      button.type = 'button';
      button.textContent = '带入案件要点';
      const status = document.createElement('p');
      status.id = 'knowledgeBriefStatus';
      status.className = 'note';
      status.setAttribute('role','status');
      status.hidden = true;
      mount.querySelector('#knowledgeBriefAction').append(button, status);
      button.addEventListener('click', async () => {
        const caseId = currentCase();
        if (!caseId || button.disabled || field.disabled || !currentComposer()) return;
        const controller = new AbortController();
        const request = {controller,button};
        briefLoad = request;
        const current = () => briefLoad === request && currentCase() === caseId && currentComposer() && !field.disabled;
        button.disabled = true;
        status.hidden = true;
        try {
          const result = await api(`/api/case-research/cases/${caseId}/articles?recommend=false`, {signal:controller.signal});
          if (!current()) return;
          const brief = result.project?.issues?.trim();
          if (!brief) {
            status.textContent = '案件研究里还没有保存案件要点。';
            status.hidden = false;
            return;
          }
          const previous = field.value.trim();
          if (previous.includes(brief)) {
            field.focus();
            return;
          }
          const next = [previous, brief].filter(Boolean).join('\n\n');
          if (next.length > field.maxLength) {
            status.textContent = '案件要点太长，请复制想研究的部分。';
            status.hidden = false;
            return;
          }
          field.value = next;
          field.dispatchEvent(new Event('input', {bubbles:true}));
          status.textContent = '已带入，可删改为本次要查的问题。';
          status.hidden = false;
          field.focus();
        } catch {
          if (!current()) return;
          status.textContent = '案件要点读取失败，请重试。';
          status.hidden = false;
        } finally {
          if (briefLoad === request) {
            briefLoad = null;
            button.disabled = false;
          }
        }
      });
    }
    fieldLabel.textContent = '你想查什么案件问题？';
    field.placeholder = '例如：没有书面签证，增加的工程量如何证明？';
    mount.querySelector('#knowledgeQuestionMount').append(fieldLabel, field);
    mount.querySelector('#knowledgeIntakeSource').prepend(document.getElementById('sourceSection'));
    mount.querySelector('#knowledgeIntakePosition').append(document.getElementById('knowledgeOptions'));
    mount.querySelector('.knowledge-search-footer').append(document.getElementById('analysisActions'));
    const cid = String(currentCase());
    if (mount.dataset.caseId !== cid) {
      mount.dataset.caseId = cid;
      mount.querySelector('#knowledgeIntakeContext').open = Boolean(draft.value.trim() || position.value.trim() || hasSources());
      mount.querySelector('#knowledgeBriefStatus').hidden = true;
    } else if (draft.value.trim() || position.value.trim() || hasSources()) {
      mount.querySelector('#knowledgeIntakeContext').open = true;
    }
  }

  function resultKey(job) { return `${job.case_id}:${job.id}:${job.revision}`; }

  function topics(job) { return job.knowledge_topics || []; }
  function articles(job) { return job.knowledge_recommendations || []; }
  function byTopic(job, topic) {
    return topic ? articles(job).filter(row => row.topic_ids.includes(topic)) : articles(job);
  }
  function getView(job) {
    const key = resultKey(job);
    if (view?.key !== key) {
      const first = topics(job).find(topic => byTopic(job, topic.id).length) || topics(job)[0];
      view = {key, topic:first?.id || '', filter:'', limit:pageSize, snapshots:new Map(), pending:new Map(),
        linked:new Set(), linksStatus:'idle', linksAdded:new Set(), actions:new Set()};
    }
    return view;
  }

  function evidenceMarkup(refs, owner, sourceLocation) {
    return refs.map((ref, index) => `<figure class="knowledge-excerpt">
      <figcaption><button class="button small knowledge-link" type="button" title="${esc(ref.path)}" ${ref.verified === false && !ref.bound ? 'disabled' : `data-knowledge-source="${esc(owner)}" data-knowledge-ref="${index}"`}>${icon('document')}<span>${esc((ref.path || '').split('/').pop())} <small>${esc(sourceLocation(ref))}</small></span></button></figcaption>
      <blockquote class="quote">${esc(ref.quote)}</blockquote>
    </figure>`).join('');
  }

  function renderIndex(job, selection) {
    const rows = topics(job).map(topic => [topic.id, topic.question, byTopic(job, topic.id).length]);
    return [['', '全部研究问题', articles(job).length], ...rows].map(([id, question, count]) =>
      `<li><button class="knowledge-index-option" type="button" data-knowledge-topic="${esc(id)}" aria-pressed="${id === selection.topic}" aria-controls="knowledgeReading"><span>${esc(question)}</span><span class="knowledge-index-count">${count}<span class="workflow-sr-only"> 篇</span></span></button></li>`
    ).join('');
  }

  function articleOpenLabel(state) {
    if (parent === window) return '查看分析时的引文';
    return state === 'changed' ? '打开更新后的原文' : '打开知识库原文';
  }

  function articleAddLabel(linked, state) {
    if (linked) return '已加入案件研究';
    return state === 'changed' ? '将现版加入案件研究' : '加入案件研究';
  }

  function renderArticle(row, job, selection, sourceLocation) {
    const id = row.article_id;
    const linked = selection.linked.has(id);
    const labels = topics(job).filter(topic => row.topic_ids.includes(topic.id));
    const state = selection.snapshots.get(id)?.current.state;
    const available = state !== 'deleted';
    return `<article class="knowledge-card" data-knowledge-card="${esc(id)}">
      <div class="knowledge-card-copy">
        <div class="knowledge-tags">${row.types.map(kind=>`<span data-knowledge-use="${esc(kind)}">${esc(types[kind])}</span>`).join('')}</div>
        <h3>${esc(row.title)}</h3>
        ${!selection.topic && labels.length ? `<div class="knowledge-topic-links" aria-label="关联的研究问题">${labels.map(topic=>`<button class="button small knowledge-link" type="button" data-knowledge-topic="${esc(topic.id)}" aria-controls="knowledgeReading">${esc(topic.question)}</button>`).join('')}</div>` : ''}
        <section class="knowledge-application"><h4>${job.knowledge_question_only ? '与问题的关系' : '在本案中的用途'}</h4><p>${esc(row.reason)}</p></section>
        ${row.limits ? `<section class="knowledge-boundary"><h4>适用边界</h4><p>${esc(row.limits)}</p></section>` : ''}
      </div>
      <details class="knowledge-evidence" data-knowledge-details="${esc(id)}">
        <summary>${icon('document')}<span>${job.knowledge_question_only ? '核对文章原文' : '核对文章与案件原文'}</span>${icon('chevron')}</summary>
        <div class="knowledge-evidence-grid ${job.knowledge_question_only ? 'knowledge-article-only' : ''}">
          <section class="knowledge-evidence-side"><h4>文章原文</h4>
            <p class="note" data-article-state>${job.agent_preview?'智能体提供的引句，请核对原文。':'引句来自本次分析所用文章。'}</p>
            ${(row.article_evidence || []).map(ref=>`<figure class="knowledge-excerpt"><figcaption>${esc(ref.locator)}</figcaption><blockquote class="quote">${esc(ref.quote)}</blockquote></figure>`).join('')}
            <div data-article-context></div>
          </section>
          ${job.knowledge_question_only ? '' : `<section class="knowledge-evidence-side"><h4>案件原文</h4>${evidenceMarkup(row.case_evidence || [], id, sourceLocation)}</section>`}
        </div>
      </details>
      <footer class="knowledge-card-actions" ${job.agent_preview && !row.matched_sha256?'hidden':''}>
        <button class="button small workflow-tool" type="button" data-knowledge-open="${esc(id)}"${!available || selection.actions.has(`open:${id}`) ? ' disabled' : ''}>${icon('external')}<span>${articleOpenLabel(state)}</span></button>
        <button class="button small workflow-tool knowledge-collect" type="button" data-knowledge-add="${esc(id)}"${linked ? " data-knowledge-linked" : ""}${linked || !available || selection.actions.has(`add:${id}`) ? ' disabled' : ''}>${icon(linked ? 'check' : 'plus')}<span>${articleAddLabel(linked, state)}</span></button>
      </footer>
    </article>`;
  }

  function renderReading(job, selection, sourceLocation) {
    const topic = topics(job).find(item => item.id === selection.topic);
    const related = byTopic(job, selection.topic);
    const filtered = selection.filter ? related.filter(row => row.types.includes(selection.filter)) : related;
    const filters = [['', '全部用途', related.length], ...Object.entries(types).map(([type, label]) =>
      [type, label, related.filter(row => row.types.includes(type)).length]).filter(([, , count]) => count)];
    return `<header class="knowledge-reading-heading">
        <h2 id="knowledgeReadingTitle" tabindex="-1">${esc(topic?.question || '本案可参考的知识')}</h2>
        <span class="knowledge-count">${related.length} 篇文章</span>
      </header>
      ${job.knowledge_question_only ? '<p class="note knowledge-question-scope">按问题筛选文章，未核对案件材料。</p>' : ''}
      ${topic?.evidence?.length ? `<details class="knowledge-topic-evidence"><summary>${icon('document')}<span>查看这个问题的案件原文</span>${icon('chevron')}</summary><div>${evidenceMarkup(topic.evidence, 'topic', sourceLocation)}</div></details>` : ''}
      ${filters.length > 1 ? `<div class="knowledge-filters" role="group" aria-label="按文章用途筛选">${filters.map(([type,label,count])=>`<button class="button small" type="button" data-knowledge-filter="${esc(type)}" aria-pressed="${selection.filter === type}">${esc(label)} <span>${count}</span></button>`).join('')}</div>` : ''}
      ${filtered.length ? `<div class="knowledge-cards">${filtered.slice(0, selection.limit).map(row=>renderArticle(row, job, selection, sourceLocation)).join('')}</div>` :
        `<div class="knowledge-no-results"><h3>${job.knowledge_question_only ? '没有找到与这个问题相符的文章' : '这次分析未找到有双向原文依据的文章'}</h3><button class="button" type="button" data-knowledge-refine>调整问题并重新分析</button></div>`}
      ${filtered.length > pageSize ? `<button class="button" id="moreKnowledge" type="button" aria-expanded="${selection.limit > pageSize}">${selection.limit === pageSize ? `显示其余 ${filtered.length - pageSize} 篇文章` : '收起其余文章'}</button>` : ''}`;
  }

  function render(job, options = {}) {
    if (job.kind !== 'knowledge_match' || job.status !== 'completed') return '';
    const selection = getView(job);
    const coverage = job.knowledge_coverage || {};
    const sourceLocation = options.sourceLocation || (ref => ref.locator);
    const questions = questionDrafts.get(selection.key) ?? (job.knowledge_topic_override || topics(job).map(t=>t.question).join('\n'));
    const counts = [['知识库文章',coverage.library_total],['去重候选',coverage.candidate_count],['实际分析',coverage.assessed],['未通过核验',coverage.failed]];
    return `<section class="knowledge-workspace" data-knowledge-workspace="${esc(selection.key)}" aria-label="案件关联知识分析">
      <aside class="knowledge-index">
        <header><h2>研究问题</h2><button class="button small knowledge-link" type="button" data-knowledge-refine>调整问题</button></header>
        <ul aria-label="研究问题与文章篇数">${renderIndex(job, selection)}</ul>
      </aside>
      <section id="knowledgeReading" class="knowledge-reading" aria-labelledby="knowledgeReadingTitle">${renderReading(job, selection, sourceLocation)}</section>
      <details class="knowledge-method">
        <summary>${icon('filter')}<span>本次检索范围与成果</span>${icon('chevron')}</summary>
        <div>
          <dl class="knowledge-metrics">${counts.map(([label,n])=>`<div><dt>${esc(label)}</dt><dd>${n == null ? '—' : esc(n)}</dd></div>`).join('')}</dl>
          ${coverage.limitation ? `<p class="note">${esc(coverage.limitation)}</p>` : ''}
          ${coverage.insufficient_body ? `<p class="note">正文不足的候选文章有 ${esc(coverage.insufficient_body)} 篇。</p>` : ''}
          ${coverage.omitted_topics ? `<p class="warning">另有 ${esc(coverage.omitted_topics)} 项研究问题超出检索上限，可拆分材料后另行分析。</p>` : ''}
          ${coverage.failed ? '<p class="warning">部分候选分析未完成或引句检查未通过，具体记录见核验底稿。</p>' : ''}
          ${options.downloads ? `<div class="downloads">${options.downloads}</div>` : ''}
        </div>
      </details>
      <details class="knowledge-refine" id="knowledgeRefine">
        <summary>${icon('refresh')}<span>编辑研究问题</span>${icon('chevron')}</summary>
        <div>
          <label for="knowledgeQuestions">${job.knowledge_question_only ? '本轮要研究的问题' : '本轮要研究的问题（每行一个）'}</label>
          <textarea id="knowledgeQuestions" rows="4" maxlength="${job.knowledge_question_only ? 2000 : 4000}">${esc(questions)}</textarea>
          <button id="rerunKnowledge" class="button primary" type="button">${job.knowledge_question_only ? '按新问题重新查找' : '使用本次材料重新分析'}</button>
        </div>
      </details>
    </section>`;
  }

  document.addEventListener('input', event => {
    if (event.target.id !== 'knowledgeQuestions' || !view) return;
    questionDrafts.set(view.key, event.target.value);
    if (questionDrafts.size > 40) questionDrafts.delete(questionDrafts.keys().next().value);
  });

  function updateCard(id, data = view?.snapshots.get(id)) {
    const card = document.querySelector(`[data-knowledge-card="${id}"]`);
    if (!card || !view) return;
    const linked = view.linked.has(id);
    const state = data?.current.state;
    const add = card.querySelector('[data-knowledge-add]');
    add.querySelector('span').textContent = articleAddLabel(linked, state);
    add.toggleAttribute('data-knowledge-linked', linked);
    add.querySelector('use').setAttribute('href', linked ? '#wf-check' : '#wf-plus');
    const deleted = state === 'deleted';
    const open = card.querySelector('[data-knowledge-open]');
    open.querySelector('span').textContent = articleOpenLabel(state);
    for (const [button, disabled] of [[open, deleted || view.actions.has(`open:${id}`)],
      [add, deleted || linked || view.actions.has(`add:${id}`)]]) {
      if (button.dataset.busyDisabled === undefined) button.disabled = disabled;
      else button.dataset.busyDisabled = String(disabled);
    }
    if (!data) return;
    card.querySelector('[data-article-state]').textContent = data.current.label;
    const context = card.querySelector('[data-article-context]');
    if (context.dataset.loaded === 'true' || !data.fragments?.length) return;
    context.dataset.loaded = 'true';
    context.innerHTML = `<details><summary>展开分析时的文章上下文</summary>${data.fragments.map(f=>`<figure class="knowledge-excerpt"><figcaption>${esc(f.locator)}</figcaption><blockquote class="quote">${esc(f.text)}</blockquote></figure>`).join('')}</details>`;
  }

  async function fetchSnapshot(ctx, id, fresh = false) {
    const selection = getView(ctx.job);
    if (!fresh && selection.snapshots.has(id)) return selection.snapshots.get(id);
    if (!selection.pending.has(id)) {
      const get = ctx.job.delivery ? window.StellaCaseTaskResults.read({...ctx.job,revision:null}).then(job=>{
        const row = articles(job).find(r=>r.article_id===id && r.matched_sha256);
        if (!row) throw Error('无法匹配当前原文，请重新核对。');
        return {current:{state:'unchanged',label:'已匹配知识库原文，请结合上下文核对。'},fragments:[]};
      }) : ctx.api(`${ctx.base}/${ctx.job.id}/knowledge-articles/${id}`);
      const pending = get.then(data => {
        if (ctx.current() && selection === view && selection.pending.get(id) === pending) {
          selection.snapshots.set(id, data);
          updateCard(id, data);
        }
        return data;
      }).finally(() => {
        if (selection.pending.get(id) === pending) selection.pending.delete(id);
      });
      selection.pending.set(id, pending);
    }
    return selection.pending.get(id);
  }

  async function hydrate(ctx) {
    const selection = getView(ctx.job);
    if (!ctx.current() || document.visibilityState !== 'visible' || window.ApexLifecycle?.active === false) return;
    if (selection.linksStatus !== 'idle' || !articles(ctx.job).length) return;
    selection.linksStatus = 'loading';
    const request = {};
    selection.linkRequest = request;
    try {
      const data = await ctx.api(`/api/case-research/cases/${ctx.job.case_id}/articles?recommend=false`);
      if (selection.linkRequest !== request) return;
      if (!ctx.current() || selection !== view) {
        if (selection === view) selection.linksStatus = 'idle';
        return;
      }
      selection.linked = new Set([...data.articles.map(row=>row.id), ...selection.linksAdded]);
      selection.linksStatus = 'ready';
      for (const row of articles(ctx.job)) updateCard(row.article_id);
    } catch (error) {
      if (selection.linkRequest === request) selection.linksStatus = 'idle';
    }
  }

  async function showContext(details, ctx) {
    if (!details.open || window.ApexLifecycle?.active === false) return;
    const id = Number(details.dataset.knowledgeDetails);
    if (id<=0) return;
    try {
      const data = await fetchSnapshot(ctx, id);
      if (ctx.current() && view?.snapshots.get(id) === data) updateCard(id, data);
    } catch (error) {
      if (!ctx.current() || !details.isConnected) return;
      const status = details.querySelector('[data-article-state]');
      status.textContent = '当前文章状态读取失败。可收起后重新展开读取。';
    }
  }

  function refreshReading(ctx, selection) {
    for (const item of document.querySelectorAll('.knowledge-index-option')) {
      item.setAttribute('aria-pressed', String(item.dataset.knowledgeTopic === selection.topic));
    }
    document.getElementById('knowledgeReading').innerHTML = renderReading(ctx.job, selection, ctx.sourceLocation || (ref => ref.locator));
  }

  function openRefine() {
    const panel = document.getElementById('knowledgeRefine');
    const field = document.getElementById('knowledgeQuestions');
    panel.open = true;
    field.focus({preventScroll:true});
    panel.scrollIntoView({block:'start'});
  }

  function showArticleEvidence(id) {
    const evidence = document.querySelector(`[data-knowledge-card="${id}"] .knowledge-evidence`);
    if (!evidence) return;
    evidence.open = true;
    evidence.querySelector('summary').focus();
  }

  async function handle(event, ctx) {
    const button = event.target.closest('#moreKnowledge,#rerunKnowledge,[data-knowledge-topic],[data-knowledge-filter],[data-knowledge-refine],[data-knowledge-open],[data-knowledge-add],[data-knowledge-source]');
    if (ctx.job?.kind !== 'knowledge_match' || !button) return false;
    if (ctx.busy) return true;
    const selection = getView(ctx.job);
    if (button.dataset.knowledgeTopic !== undefined) {
      selection.topic = button.dataset.knowledgeTopic;
      selection.limit = pageSize;
      selection.filter = '';
      refreshReading(ctx, selection);
      const title = document.getElementById('knowledgeReadingTitle');
      title.focus({preventScroll:true});
      title.scrollIntoView({block:'nearest'});
      return true;
    }
    if (button.dataset.knowledgeFilter !== undefined) {
      selection.filter = button.dataset.knowledgeFilter;
      selection.limit = pageSize;
      refreshReading(ctx, selection);
      document.querySelector('[data-knowledge-filter][aria-pressed="true"]')?.focus({preventScroll:true});
      return true;
    }
    if (button.id === 'moreKnowledge') {
      selection.limit = selection.limit === pageSize ? Infinity : pageSize;
      refreshReading(ctx, selection);
      (selection.limit === pageSize ? document.getElementById('moreKnowledge') :
        document.querySelectorAll('.knowledge-card')[pageSize]?.querySelector('summary'))?.focus();
      return true;
    }
    if (button.hasAttribute('data-knowledge-refine')) {
      openRefine();
      return true;
    }
    if (button.id === 'rerunKnowledge') {
      const field = document.getElementById('knowledgeQuestions');
      const questions = field.value.trim();
      if (!questions) {
        field.focus();
        ctx.toast('请填写研究问题');
      } else await ctx.rerun(questions);
      return true;
    }
    if (Number(button.dataset.knowledgeOpen || button.dataset.knowledgeAdd)<=0) return true;
    if (button.dataset.knowledgeSource !== undefined) {
      const owner = button.dataset.knowledgeSource;
      const refs = owner === 'topic' ? topics(ctx.job).find(topic => topic.id === selection.topic)?.evidence :
        articles(ctx.job).find(row => row.article_id === Number(owner))?.case_evidence;
      const ref = refs?.[Number(button.dataset.knowledgeRef)];
      if (ref) ctx.openSource(ref, null, button);
      return true;
    }
    const open = button.hasAttribute('data-knowledge-open');
    const id = Number(open ? button.dataset.knowledgeOpen : button.dataset.knowledgeAdd);
    const action = `${open ? 'open' : 'add'}:${id}`;
    if (selection.actions.has(action)) return true;
    const wasChanged = selection.snapshots.get(id)?.current.state === 'changed';
    selection.actions.add(action);
    updateCard(id);
    try {
      const data = await fetchSnapshot(ctx, id, true);
      if (!ctx.current() || selection !== view || selection.snapshots.get(id) !== data) return true;
      if (data.current.state === 'deleted') {
        showArticleEvidence(id);
        ctx.toast('文章已删除，仍可查看分析时的引句');
        return true;
      }
      if (data.current.state === 'changed' && !wasChanged && (!open || parent !== window)) {
        showArticleEvidence(id);
        ctx.toast('文章已修改。分析结果保留旧引句，可核对后再选用现版。');
        return true;
      }
      if (open) {
        if (parent === window) showArticleEvidence(id);
        else parent.postMessage({type:'apex:workflow-open-article',version:1,articleId:id},location.origin);
      } else {
        await ctx.api(`/api/case-research/cases/${ctx.job.case_id}/articles/${id}`, {
          method:'POST', body:new URLSearchParams({added_from:'case_knowledge_match'})
        });
        if (ctx.current() && selection === view) {
          selection.linksAdded.add(id);
          selection.linked.add(id);
          updateCard(id);
          ctx.toast('已加入案件研究');
        }
      }
    } catch (error) {
      if (ctx.current()) ctx.toast(error.message);
    } finally {
      selection.actions.delete(action);
      if (ctx.current() && selection === view) updateCard(id);
    }
    return true;
  }

  function invalidate() {
    cancelBriefLoad();
    if (!view) return;
    view.snapshots.clear();
    view.pending.clear();
    view.linksStatus = 'idle';
    view.linkRequest = null;
    view.linksAdded.clear();
  }

  window.StellaCaseKnowledge = {render,handle,showContext,hydrate,invalidate,resultKey,mountIntake,cancelBriefLoad};
})();
