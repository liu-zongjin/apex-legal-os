(function () {
  'use strict';

  // The article renderer escapes Markdown text and only emits approved URLs.
  window.escapeHtml = window.escapeAttr = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  window.getProxyImageUrl = url => '/proxy/image?url=' + encodeURIComponent(url);

  function attach({ $, api, send, esc, icon, toast, openAsk }) {
    const pageSize = 20;
    const panel = $('caseResearch');
    const briefForm = $('caseResearchBriefForm');
    const issues = $('caseResearchIssues');
    const instruction = $('caseResearchInstruction');
    const startAI = $('caseResearchStartAI');
    const generateAI = $('caseResearchGenerateAI');
    const unlinkDialog = $('caseResearchUnlink');
    let current = null;
    let active = false;
    let unlinkId = 0;
    const brief = $('caseResearchBrief');
    const briefToggle = $('caseResearchBriefToggle');
    const briefPreviewRatio = 4 / 15;
    let briefAnimation = null;
    let renderedSuggestion = null;

    function updateBriefOverflow() {
      if (!current || !active || current.editing || !brief.getClientRects().length) {
        briefToggle.hidden = true;
        return;
      }
      const overflowing = brief.scrollHeight > window.innerHeight / 3 + 1;
      brief.classList.toggle('is-collapsed', overflowing && !current.briefExpanded);
      brief.querySelectorAll('a[href]').forEach(link => {
        if (overflowing && !current.briefExpanded) link.setAttribute('tabindex', '-1');
        else link.removeAttribute('tabindex');
      });
      briefToggle.hidden = !overflowing;
      briefToggle.textContent = current.briefExpanded ? '收起' : '展开全文';
      briefToggle.setAttribute('aria-expanded', String(Boolean(current.briefExpanded)));
    }

    briefToggle.addEventListener('click', () => {
      if (!current) return;
      briefAnimation?.cancel();
      briefAnimation = null;
      const collapsing = current.briefExpanded;
      const fullHeight = brief.getBoundingClientRect().height;
      current.briefExpanded = !current.briefExpanded;
      updateBriefOverflow();
      if (collapsing) {
        const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        if (!reducedMotion) {
          briefAnimation = brief.animate([
            { maxHeight: `${fullHeight}px` },
            { maxHeight: `${window.innerHeight * briefPreviewRatio}px` },
          ], { duration: 260, easing: 'cubic-bezier(.2, .8, .2, 1)' });
          briefAnimation.onfinish = () => { briefAnimation = null; };
        }
        window.scrollTo({ top: 0, behavior: reducedMotion ? 'instant' : 'smooth' });
      }
    });
    window.addEventListener('resize', updateBriefOverflow);
    let briefWidth = 0;
    new ResizeObserver(entries => {
      const width = entries[0].contentRect.width;
      if (width !== briefWidth) { briefWidth = width; updateBriefOverflow(); }
    }).observe(brief.parentElement);
    brief.addEventListener('load', updateBriefOverflow, true);

    function endpoint(view, suffix) {
      return `/api/case-research/cases/${view.id}/${suffix}`;
    }

    function setVisible() {
      panel.hidden = !active || !current;
      requestAnimationFrame(updateBriefOverflow);
    }

    function setCase(id) {
      if (id === current?.id) return;
      $('caseResearchHistoryPanel').hidden = true;
      current?.controller.abort();
      current?.aiRequest?.abort();
      if (unlinkDialog.open) unlinkDialog.close();
      current = id ? {
        id, controller: new AbortController(), articles: null, recommendations: null, searchInfo: {},
        brief: '', starter: '', projectId: null, briefRevision: 0, editing: false, shown: pageSize,
      } : null;
      setVisible();
      if (!current) return;
      renderBrief(current);
      renderLinked(current);
      renderRecommendations(current);
      if (active) refresh();
    }

    function setActive(value) {
      if (active === value) return;
      active = value;
      setVisible();
      if (active) refresh();
    }

    function hasDraft() {
      return Boolean(current?.saving || (current?.editing &&
        (issues.value !== current.initialDraft || instruction.value.trim() || current.suggestion)));
    }

    function briefSnapshot(data) {
      return {
        projectId: data.project?.id ?? null,
        brief: data.project?.issues || '',
        starter: data.project?.case_info || data.case?.memo || '',
      };
    }

    function renderBriefText(element, text) {
      const markdown = isLikelyMarkdown(text) || /(^|[^*])\*[^*\n]+\*/.test(text);
      element.classList.toggle('is-markdown', markdown);
      if (markdown) {
        // Preserve ordinary line breaks in existing briefs while rendering Markdown.
        element.innerHTML = markdownBodyToHtml(text.replace(/([^\n ])\n(?=\S)/g, '$1  \n'));
      } else {
        element.textContent = text;
      }
    }

    function renderBrief(view) {
      if (view.renderedBrief !== view.brief) {
        view.briefExpanded = false;
        view.renderedBrief = view.brief;
      }
      const text = view.brief || (view.articles === null
        ? (view.linkedError ? '案件要点读取失败。可点击「刷新研究」重试。' : '正在读取案件要点…')
        : '还没有整理案件要点。');
      renderBriefText(brief, text);
      brief.classList.toggle('is-empty', !view.brief);
      brief.hidden = view.editing;
      requestAnimationFrame(updateBriefOverflow);
      $('caseResearchStart').hidden = view.editing;
      $('caseResearchEdit').disabled = startAI.disabled = view.articles === null;
      startAI.querySelector('span').textContent = view.brief ? 'AI 完善' : 'AI 起草';
      briefForm.hidden = !view.editing;
      issues.readOnly = Boolean(view.saving);
      $('caseResearchSave').disabled = Boolean(view.saving || view.aiRequest || view.conflict || issues.value.trim() === view.brief.trim());
      $('caseResearchCancel').disabled = Boolean(view.saving);
      instruction.disabled = Boolean(view.aiRequest || view.saving);
      generateAI.disabled = Boolean(view.aiRequest || view.saving || view.conflict);
      const refining = Boolean(view.brief || (view.editing && issues.value.trim() !== view.initialDraft.trim()));
      $('caseResearchAILabel').textContent = refining ? '修改指令（可选）' : '起草要求（可选）';
      const suggestion = view.suggestion;
      const canSave = !$('caseResearchSave').disabled;
      generateAI.textContent = view.aiRequest ? '正在生成…' : suggestion ? '重新生成' : refining ? '生成 AI 修改稿' : '生成 AI 初稿';
      generateAI.classList.toggle('primary', !view.aiRequest && !suggestion && !canSave);
      $('caseResearchUseAI').classList.toggle('primary', !view.aiRequest && !canSave);
      $('caseResearchStopAI').hidden = !view.aiRequest;
      $('caseResearchUndoAI').hidden = !view.undo || issues.value !== view.undo.applied;
      $('caseResearchUndoAI').disabled = Boolean(view.saving);
      $('caseResearchAIStatus').textContent = view.aiStatus || '';
      $('caseResearchSuggestion').hidden = !suggestion || Boolean(view.conflict);
      $('caseResearchUseAI').disabled = $('caseResearchKeepDraft').disabled = Boolean(view.saving || view.aiRequest || view.conflict);
      if (suggestion) {
        $('caseResearchSuggestionTitle').textContent = suggestion.generated_by ? 'AI 建议稿 · 由 '+suggestion.generated_by+' 生成' : 'AI 建议稿';
        if (suggestion.text !== renderedSuggestion) {
          renderBriefText($('caseResearchSuggestionText'), suggestion.text);
          renderedSuggestion = suggestion.text;
        }
        $('caseResearchSuggestionDiverged').hidden = issues.value === suggestion.basedOn;
        const sources = $('caseResearchSuggestionSources');
        sources.hidden = !suggestion.sources.length;
        sources.textContent = suggestion.sources.length ? '本次提供 ' + suggestion.sources.join('、') : '';
      }
      renderBriefConflict(view.conflict);
    }

    function renderBriefConflict(conflict) {
      $('caseResearchBriefConflict').hidden = !conflict;
      if (!conflict) return;
      const latest = conflict.latest;
      $('caseResearchBriefConflictStatus').textContent = latest ? '你的草稿仍在。请核对已保存的版本后再提交。' :
        conflict.loading ? '正在读取最新保存的要点…' : '最新要点读取失败，你的草稿已保留。';
      $('caseResearchLatestBrief').hidden = !latest;
      $('caseResearchLatestBrief').textContent = latest ? latest.brief || '当前保存的要点为空。' : '';
      $('caseResearchConfirmBaseline').hidden = !latest;
      $('caseResearchRetryLatest').hidden = Boolean(latest || conflict.loading);
    }

    function editBrief(view, focusAI = false) {
      if (!view || view.articles === null) return;
      view.editing = true;
      view.initialDraft = view.brief || view.starter;
      issues.value = view.initialDraft;
      instruction.value = '';
      view.aiStatus = '';
      view.suggestion = view.undo = view.conflict = null;
      renderBrief(view);
      (focusAI ? instruction : issues).focus();
    }

    function stopBriefAI(view) {
      view.aiRequest?.abort();
      view.aiRequest = null;
    }

    async function generateBriefAI() {
      const view = current;
      if (!view?.editing || view.aiRequest || view.saving || view.conflict) return;
      const before = issues.value;
      const draft = view.brief || before !== view.initialDraft ? before : '';
      if (draft.length > issues.maxLength) {
        view.aiStatus = '要点超过 6000 字，请缩短后再生成 AI 建议。';
        renderBrief(view);
        return;
      }
      const request = new AbortController();
      view.aiRequest = request;
      view.aiStatus = '正在整理本案要点。';
      renderBrief(view);
      try {
        const data = await api(endpoint(view, 'brief/ai'), {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ draft, instruction: instruction.value.trim() }),
          signal: request.signal,
        });
        if (view !== current || view.aiRequest !== request) return;
        if (typeof data.draft !== 'string' || !data.draft.trim()) throw new Error('AI 没有返回要点草稿。');
        view.suggestion = {
          text: data.draft,
          basedOn: before,
          sources: Array.isArray(data.sources) ? data.sources.filter(source => typeof source === 'string') : [],
        };
        view.aiStatus = 'AI 建议已生成，可先审阅再采用。';
      } catch (error) {
        if (view !== current || view.aiRequest !== request) return;
        view.aiStatus = error.status ? error.message : '生成失败。可重试，或继续手动编辑。';
      } finally {
        if (view === current && view.aiRequest === request) {
          view.aiRequest = null;
          renderBrief(view);
          if (view.suggestion && active && (document.activeElement === generateAI || document.activeElement === document.body)) {
            $('caseResearchSuggestionTitle').focus();
          }
        }
      }
    }

    function articleRow(article, recommended) {
      const title = article.title || '未命名文章';
      const id = Number(article.id);
      const excerpt = recommended ? article.excerpt?.trim() : '';
      const text = excerpt && excerpt !== title.trim() ? excerpt : article.summary || '';
      return `<li class="case-research-row">
        <div class="case-research-article">
          <button class="case-research-article-link" type="button" data-research-open="${id}">${icon('document')}<span>${esc(title)}</span></button>
          ${text ? `<p class="note">${esc(text)}</p>` : ''}
        </div>
        <button class="button small ${recommended ? 'workflow-tool case-research-bind' : 'text-button'}" type="button"
          ${recommended ? 'data-research-bind' : 'data-research-unlink'}="${id}"
          aria-label="${recommended ? '关联' : '解除关联'}：${esc(title)}">${recommended ? icon('plus') + '关联' : '解除关联'}</button>
      </li>`;
    }

    function recommendedArticles(view) {
      const linked = new Set((view.articles || []).map(article => article.id));
      return (view.recommendations || []).filter(article => !linked.has(article.id));
    }

    function syncActions(view) {
      const hasArticles = Boolean(view.articles?.length);
      const busy = Boolean(view.writing || view.loadingLinked);
      $('caseResearchAsk').disabled = !hasArticles || busy;
      $('caseResearchExport').disabled = !hasArticles || busy;
      $('caseResearchBindAll').disabled = busy || Boolean(view.loadingRecommendations) || !recommendedArticles(view).length;
      panel.querySelectorAll('[data-research-unlink],[data-research-bind]').forEach(button => {
        button.disabled = busy || (button.hasAttribute('data-research-bind') && Boolean(view.loadingRecommendations));
      });
    }

    function renderLinked(view) {
      const rows = view.articles || [];
      $('caseResearchLinked').innerHTML = rows.slice(0, view.shown).map(article => articleRow(article, false)).join('');
      $('caseResearchLinkedCount').textContent = view.articles === null ? '' : `${rows.length} 篇`;
      $('caseResearchLinkedStatus').textContent = view.linkedError ||
        (view.articles === null ? '正在读取已关联文章…' : rows.length ? '' : '暂无已关联文章。可从推荐中关联，也可在知识库文章详情中关联到本案。');
      $('caseResearchMore').hidden = rows.length <= view.shown;
      syncActions(view);
    }

    function renderRecommendations(view) {
      const rows = recommendedArticles(view);
      $('caseResearchRecommended').innerHTML = rows.map(article => articleRow(article, true)).join('');
      $('caseResearchRecommendedCount').textContent = view.recommendations === null ? '' : `${rows.length} 篇`;
      $('caseResearchRecommendedStatus').textContent = view.recommendationError ||
        (view.loadingRecommendations || view.recommendations === null ? '正在查找可能相关的知识库文章…' :
          view.searchInfo.notice || (view.searchInfo.building ? '知识库索引正在更新，稍后可刷新推荐。' :
            rows.length ? '' : '暂无可推荐的未关联文章。'));
      syncActions(view);
    }

    async function loadLinked(view) {
      if (view.loadingLinked || view.writing || view.saving) return;
      view.loadingLinked = true;
      const briefRevision = view.briefRevision;
      syncActions(view);
      try {
        const data = await api(endpoint(view, 'articles?recommend=false'), { signal: view.controller.signal });
        if (view !== current) return;
        view.articles = data.articles;
        if (!view.editing && !view.saving && view.briefRevision === briefRevision) {
          Object.assign(view, briefSnapshot(data));
        }
        view.linkedError = '';
        const records=window.StellaCaseTaskResults;
        const rows=await records?.list(view.id,'case_research');
        const row=rows?.find(item=>item.requested)||rows?.[0];
        if (view===current && active && row && !view.editing && !view.saving &&
            (row.requested || !view.brief && view.lastDelivery!==row.id)) {
          const result=await records.read(row).catch(()=>null);
          if (view===current && active && result?.draft && !view.editing && !view.saving) {
            editBrief(view);
            view.lastDelivery=row.id;
            view.suggestion={text:result.draft,basedOn:issues.value,sources:[],generated_by:result.generated_by};
          }
        }
      } catch {
        if (view !== current) return;
        view.linkedError = view.articles === null ? '已关联文章读取失败。可点击「刷新研究」重试。' :
          '刷新已关联文章失败，显示上次读取的列表。';
      } finally {
        view.loadingLinked = false;
        if (view === current) {
          renderBrief(view);
          renderLinked(view);
          if (view.recommendations !== null) renderRecommendations(view);
        }
      }
    }

    async function loadRecommendations(view, afterSave = false) {
      if (view.loadingRecommendations) {
        if (afterSave) view.recommendationsQueued = true;
        return;
      }
      view.loadingRecommendations = true;
      view.recommendationError = '';
      renderRecommendations(view);
      try {
        const data = await api(endpoint(view, 'articles'), { signal: view.controller.signal });
        if (view !== current) return;
        view.recommendations = data.recommendations;
        view.searchInfo = data.search_info || {};
      } catch {
        if (view !== current) return;
        view.recommendationError = view.recommendations === null ? '推荐文章读取失败。可点击「刷新研究」重试。' :
          '刷新推荐失败，显示上次读取的列表。';
      } finally {
        view.loadingRecommendations = false;
        if (view === current) {
          renderRecommendations(view);
          if (view.recommendationsQueued && active) {
            view.recommendationsQueued = false;
            loadRecommendations(view);
          }
        }
      }
    }

    function refresh() {
      if (!active || !current || window.ApexLifecycle?.active === false) return;
      return Promise.all([loadLinked(current), loadRecommendations(current)]);
    }

    async function loadConflictingBrief(view, conflict) {
      conflict.loading = true;
      renderBrief(view);
      try {
        const data = await api(endpoint(view, 'articles?recommend=false'), { signal: view.controller.signal });
        conflict.latest = briefSnapshot(data);
      } catch {
        conflict.latest = null;
      } finally {
        conflict.loading = false;
        if (view === current && view.conflict === conflict) renderBrief(view);
      }
    }

    function recoverFocus(button, next) {
      if (document.activeElement === button || document.activeElement === document.body) next?.focus({ preventScroll: true });
    }

    async function writeLinks(articleIds, button, remove = false) {
      const view = current;
      if (!view || view.writing || view.loadingLinked || !articleIds.length) return;
      let reload = remove;
      view.writing = true;
      syncActions(view);
      try {
        const data = remove
          ? await api(endpoint(view, `articles/${articleIds[0]}`), { method: 'DELETE' })
          : await send(endpoint(view, 'articles/batch'), 'POST', { article_ids: articleIds });
        if (view !== current) return;
        view.articles = data.articles;
        view.linkedError = '';
        renderLinked(view);
        renderRecommendations(view);
        const linkedItem = !remove && $('caseResearchLinked').querySelector(`[data-research-open="${articleIds[0]}"]`);
        recoverFocus(button, linkedItem || $('caseResearchLinkedTitle'));
        toast(remove ? '已解除文章关联' : `已关联 ${data.linked_article_ids?.length ?? articleIds.length} 篇文章`);
      } catch (error) {
        if (view !== current) return;
        reload = true;
        toast(error.message);
      } finally {
        view.writing = false;
        if (view === current) {
          syncActions(view);
          if (reload) refresh();
        }
      }
    }

    function post(type, fields) {
      if (parent === window) return toast('请在 Stella 主窗口使用此功能');
      parent.postMessage({ type, version: 1, ...fields }, location.origin);
    }

    $('caseResearchEdit').onclick = () => editBrief(current);
    startAI.onclick = () => editBrief(current, true);
    generateAI.onclick = generateBriefAI;
    $('caseResearchStopAI').onclick = () => {
      stopBriefAI(current);
      current.aiStatus = '已取消等待，可继续编辑。';
      renderBrief(current);
      generateAI.focus();
    };
    $('caseResearchUseAI').onclick = () => {
      const { text } = current.suggestion;
      current.undo = { before: issues.value, applied: text };
      issues.value = text;
      current.suggestion = null;
      current.aiStatus = '已替换草稿，检查内容后可保存。';
      renderBrief(current);
      issues.focus();
    };
    $('caseResearchKeepDraft').onclick = () => {
      current.suggestion = null;
      current.aiStatus = '已保留原草稿。';
      renderBrief(current);
      instruction.focus();
    };
    $('caseResearchUndoAI').onclick = () => {
      issues.value = current.undo.before;
      current.undo = null;
      current.aiStatus = '已恢复替换前的草稿。';
      renderBrief(current);
      issues.focus();
    };
    issues.addEventListener('input', () => {
      if (current?.editing) renderBrief(current);
    });
    $('caseResearchConfirmBaseline').onclick = () => {
      const latest = current?.conflict?.latest;
      if (!latest) return;
      Object.assign(current, latest);
      current.briefRevision++;
      current.conflict = null;
      renderBrief(current);
      issues.focus();
    };
    $('caseResearchRetryLatest').onclick = () => {
      if (current?.conflict && !current.conflict.loading) loadConflictingBrief(current, current.conflict);
    };
    $('caseResearchCancel').onclick = () => {
      stopBriefAI(current);
      const conflict = current.conflict;
      if (conflict?.latest) {
        Object.assign(current, conflict.latest);
        current.briefRevision++;
      }
      current.editing = false;
      current.suggestion = current.undo = current.conflict = null;
      renderBrief(current);
      $('caseResearchEdit').focus();
      if (conflict && !conflict.latest) loadLinked(current);
    };
    briefForm.onsubmit = async event => {
      event.preventDefault();
      const view = current;
      if (!view?.editing || view.saving || view.aiRequest || view.conflict) return;
      const draft = issues.value.trim();
      if (draft === view.brief.trim()) return;
      view.saving = true;
      view.briefRevision++;
      renderBrief(view);
      try {
        const result = await send(endpoint(view, 'brief'), 'PUT', {
          issues: draft,
          baseline: { project_id: view.projectId, issues: view.brief },
        });
        if (view !== current) return;
        const saved = briefSnapshot(result);
        view.brief = saved.brief;
        view.projectId = saved.projectId;
        view.editing = false;
        view.suggestion = view.undo = null;
        toast('案件要点已保存');
        if (active) loadRecommendations(view, true);
      } catch (error) {
        if (view !== current) return;
        if (error.status === 409) {
          view.conflict = {};
          loadConflictingBrief(view, view.conflict);
        } else toast(error.message);
      } finally {
        view.saving = false;
        if (view === current) {
          renderBrief(view);
          if (active) (view.conflict ? $('caseResearchBriefConflictTitle') :
            view.editing ? issues : $('caseResearchEdit')).focus();
        }
      }
    };
    $('caseResearchAsk').onclick = () => openAsk('case_articles');
    $('caseResearchHistorySearch').oninput = () => {
      const query = $('caseResearchHistorySearch').value.trim().toLowerCase();
      $('caseResearchHistoryList').querySelectorAll('details[data-history-item]').forEach(item => { item.hidden = !item.textContent.toLowerCase().includes(query); });
    };
    $('caseResearchHistoryClose').onclick = () => { $('caseResearchHistoryPanel').hidden = true; $('caseResearchHistory').focus(); };
    $('caseResearchHistory').onclick = async () => {
      const view = current;
      const panel = $('caseResearchHistoryPanel');
      panel.hidden = false;
      $('caseResearchHistorySearch').value = '';
      $('caseResearchHistoryStatus').textContent = '正在读取历史问答…';
      $('caseResearchHistoryList').replaceChildren();
      $('caseResearchHistoryExports').replaceChildren();
      try {
        const detail = await api(`/api/case-research/cases/${view.id}`, {signal:view.controller.signal});
        const projectId = Number(detail.project?.id || 0);
        const data = projectId ? await api(`/api/research-projects/${projectId}/questions`, {signal:view.controller.signal}) : {questions:[]};
        if (current !== view) return;
        const questions = data.questions || [];
        $('caseResearchHistoryStatus').textContent = questions.length ? `${questions.length} 条记录` : '暂无历史问答记录。';
        const download = (url) => ApexDownloads.downloadURL(url, '', {category:'ai', source:'案件中台 · 历史问答'});
        const exportButton = (label, url) => {
          const button = document.createElement('button'); button.type = 'button'; button.className = 'button small'; button.textContent = label;
          button.onclick = () => download(url); return button;
        };
        if (questions.length) for (const format of ['md', 'docx']) $('caseResearchHistoryExports').append(exportButton(`全部导出 ${format === 'md' ? 'MD' : 'Word'}`, `/api/research-projects/${projectId}/questions/export?format=${format}`));
        for (const q of [...questions].reverse()) {
          const item = document.createElement('details'); item.dataset.historyItem = 'true';
          const title = document.createElement('summary'); title.textContent = `${q.question || '未命名问题'} · ${q.created_at || ''}`; item.append(title);
          const answer = document.createElement('div'); answer.style.whiteSpace = 'pre-wrap'; answer.textContent = String(q.answer || '').replace(/\[\/?REF[^\]]*\]/g, ''); item.append(answer);
          if (q.reasoning) { const reasoning = document.createElement('details'); const heading = document.createElement('summary'); heading.textContent = '查看生成思考过程'; const text = document.createElement('div'); text.style.whiteSpace = 'pre-wrap'; text.textContent = q.reasoning; reasoning.append(heading, text); item.append(reasoning); }
          for (const source of q.cited_sources || []) {
            const id = Number(source.article_id || source.id || 0); if (!id) continue;
            const button = document.createElement('button'); button.type = 'button'; button.className = 'button small text-button'; button.textContent = `引用：${source.title || '文章'}${source.quote || source.excerpt ? ` · ${source.quote || source.excerpt}` : ''}`;
            button.onclick = () => post('apex:workflow-open-article', {articleId:id}); item.append(button);
          }
          if (q.id) for (const format of ['md', 'docx']) item.append(exportButton(`导出 ${format === 'md' ? 'MD' : 'Word'}`, `/api/research-project-questions/${Number(q.id)}/export?format=${format}`));
          $('caseResearchHistoryList').append(item);
        }
      } catch (error) { if (current === view) $('caseResearchHistoryStatus').textContent = `历史问答读取失败：${error.message || '请重试'}`; }
    };
    $('caseResearchExport').onclick = () => {
      ApexDownloads.downloadURL(endpoint(current, 'articles/export?case_scope=true'), '', { category: 'ai', source: '案件中台 · 案件研究' });
    };
    $('caseResearchBindAll').onclick = event => {
      writeLinks(recommendedArticles(current).map(article => article.id), event.currentTarget);
    };
    $('caseResearchMore').onclick = () => {
      const firstNew = current.articles[current.shown];
      current.shown += pageSize;
      renderLinked(current);
      $('caseResearchLinked').querySelector(`[data-research-open="${firstNew.id}"]`)?.focus();
    };
    panel.addEventListener('click', event => {
      const button = event.target.closest('[data-research-open],[data-research-bind],[data-research-unlink]');
      if (!button || !current) return;
      if (button.dataset.researchOpen) return post('apex:workflow-open-article', { articleId: Number(button.dataset.researchOpen) });
      if (button.dataset.researchBind) return writeLinks([Number(button.dataset.researchBind)], button);
      unlinkId = Number(button.dataset.researchUnlink);
      const article = current.articles.find(row => row.id === unlinkId);
      if (!article) return;
      $('caseResearchUnlinkMessage').textContent = `将「${article.title || '未命名文章'}」从本案的已关联文章列表移除？`;
      unlinkDialog.showModal();
    });
    $('caseResearchUnlinkCancel').onclick = () => unlinkDialog.close();
    $('caseResearchUnlinkConfirm').onclick = () => {
      unlinkDialog.close();
      writeLinks([unlinkId], $('caseResearchLinked').querySelector(`[data-research-unlink="${unlinkId}"]`), true);
    };

    function showDelivery(record) {
      current={id:0,controller:new AbortController(),articles:[],brief:'',starter:'',recommendations:[],searchInfo:{}};
      setVisible();
      editBrief(current);
      current.suggestion={text:record.draft,basedOn:issues.value,sources:[],generated_by:record.generated_by};
      renderBrief(current);
    }
    return { setCase, setActive, hasDraft, refresh, showDelivery };
  }

  window.StellaCaseResearchWorkbench = { attach };
})();
