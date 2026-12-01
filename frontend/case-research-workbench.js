(function () {
  'use strict';

  function attach({ $, api, send, esc, icon, toast, openAsk }) {
    const pageSize = 20;
    const panel = $('caseResearch');
    const briefForm = $('caseResearchBriefForm');
    const issues = $('caseResearchIssues');
    const unlinkDialog = $('caseResearchUnlink');
    let current = null;
    let active = false;
    let unlinkId = 0;

    function endpoint(view, suffix) {
      return `/api/case-research/cases/${view.id}/${suffix}`;
    }

    function setVisible() {
      panel.hidden = !active || !current;
    }

    function setCase(id) {
      if (id === current?.id) return;
      current?.controller.abort();
      if (unlinkDialog.open) unlinkDialog.close();
      current = id ? {
        id, controller: new AbortController(), articles: null, recommendations: null, searchInfo: {},
        brief: '', editing: false, shown: pageSize,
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
      return current?.saving || (current?.editing && issues.value !== current.brief);
    }

    function renderBrief(view) {
      $('caseResearchBrief').textContent = view.brief || (view.articles === null
        ? (view.linkedError ? '案件要点读取失败。' : '正在读取案件要点…') : '暂无案件要点。');
      $('caseResearchBrief').hidden = view.editing;
      $('caseResearchEdit').hidden = view.editing;
      $('caseResearchEdit').disabled = view.articles === null;
      briefForm.hidden = !view.editing;
      issues.readOnly = Boolean(view.saving);
      $('caseResearchSave').disabled = $('caseResearchCancel').disabled = Boolean(view.saving);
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
      syncActions(view);
      try {
        const data = await api(endpoint(view, 'articles?recommend=false'), { signal: view.controller.signal });
        if (view !== current) return;
        view.articles = data.articles;
        if (!view.editing) view.brief = data.project?.issues || data.project?.case_info || data.case?.memo || '';
        view.linkedError = '';
      } catch (error) {
        if (view !== current) return;
        view.linkedError = `已关联文章读取失败。可点击「刷新研究」重试。${error.message ? ' ' + error.message : ''}`;
      } finally {
        view.loadingLinked = false;
        if (view === current) {
          renderBrief(view);
          renderLinked(view);
          if (view.recommendations !== null) renderRecommendations(view);
        }
      }
    }

    async function loadRecommendations(view) {
      if (view.loadingRecommendations) return;
      view.loadingRecommendations = true;
      view.recommendationError = '';
      renderRecommendations(view);
      try {
        const data = await api(endpoint(view, 'articles'), { signal: view.controller.signal });
        if (view !== current) return;
        view.recommendations = data.recommendations;
        view.searchInfo = data.search_info || {};
      } catch (error) {
        if (view !== current) return;
        view.recommendationError = `推荐读取失败。可点击「刷新研究」重试。${error.message ? ' ' + error.message : ''}`;
      } finally {
        view.loadingRecommendations = false;
        if (view === current) renderRecommendations(view);
      }
    }

    function refresh() {
      if (!active || !current || window.ApexLifecycle?.active === false) return;
      return Promise.all([loadLinked(current), loadRecommendations(current)]);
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

    $('caseResearchEdit').onclick = () => {
      current.editing = true;
      issues.value = current.brief;
      renderBrief(current);
      issues.focus();
    };
    $('caseResearchCancel').onclick = () => {
      current.editing = false;
      renderBrief(current);
      $('caseResearchEdit').focus();
    };
    briefForm.onsubmit = async event => {
      event.preventDefault();
      const view = current;
      if (view.saving) return;
      const draft = issues.value.trim();
      view.saving = true;
      renderBrief(view);
      try {
        await send(endpoint(view, 'brief'), 'PUT', { issues: draft });
        if (view !== current) return;
        view.brief = draft;
        view.editing = false;
        toast('案件要点已保存');
        if (active) loadRecommendations(view);
      } catch (error) {
        if (view === current) toast(error.message);
      } finally {
        view.saving = false;
        if (view === current) {
          renderBrief(view);
          (view.editing ? issues : $('caseResearchEdit')).focus();
        }
      }
    };
    $('caseResearchAsk').onclick = () => openAsk('case_articles');
    $('caseResearchHistory').onclick = () => post('apex:case-hub-research-history', { caseId: current.id });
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

    return { setCase, setActive, hasDraft, refresh };
  }

  window.StellaCaseResearchWorkbench = { attach };
})();
