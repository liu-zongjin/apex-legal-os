(function () {
  'use strict';

  const layoutIcons = {
    network: '<rect x="3" y="10" width="7" height="8" rx="1"/><rect x="21" y="3" width="7" height="7" rx="1"/><rect x="21" y="19" width="7" height="7" rx="1"/><path d="m10 13 11-6M10 15l11 7"/>',
    tree: '<rect x="12" y="3" width="8" height="6" rx="1"/><rect x="3" y="20" width="8" height="6" rx="1"/><rect x="21" y="20" width="8" height="6" rx="1"/><path d="M16 9v5m-9 6v-6h18v6"/>',
    flow: '<rect x="2" y="10" width="7" height="8" rx="2"/><path d="m16 10 4 4-4 4-4-4zM9 14h3m8 0h3"/><rect x="23" y="10" width="7" height="8" rx="2"/>',
    timeline: '<path d="M3 15h26M7 15V6h7m3 9v8h6m3-8V6h3"/><circle cx="7" cy="15" r="2"/><circle cx="17" cy="15" r="2"/><circle cx="26" cy="15" r="2"/>',
    periods: '<path d="M4 5h25M7 5v3m6-3v3m6-3v3m6-3v3M4 13h13m-7 6h18m-11 6h8"/>',
    comparison: '<rect x="3" y="5" width="26" height="19" rx="2"/><path d="M16 5v19M3 12h26m-22 5h5m8 0h5"/>',
    table: '<rect x="3" y="5" width="26" height="19" rx="2"/><path d="M3 11h26M3 17h26M11 5v19m10-19v19"/>',
  };
  const layouts = {
    network:'关系图', tree:'层级结构', flow:'流程图', timeline:'时间轴',
    periods:'期间图', comparison:'对比表', table:'明细表',
  };
  const kinds = {document:'图稿', node:'节点', edge:'连线', column:'表头', row:'行'};
  const fields = {node:'nodes', edge:'edges', column:'columns', row:'rows'};
  const statuses = {
    '':'未标注', supported:'材料支持', claimed:'当事人主张', disputed:'有争议',
    uncertain:'待核实', manual:'人工编辑',
  };
  const flowKinds = {step:'步骤', terminal:'起点或终点', decision:'判断'};
  const limits = {node:36, edge:64, column:8, row:80};
  const fileLimit = 20;
  const titleLimit = 140;
  const instructionsLimit = 1600;
  const positionLimit = 50000;
  const draftKey = caseId => `stella:case-visualization:drafts:${caseId}`;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;',
  })[char]);
  const icon = name => `<svg class="workflow-icon" aria-hidden="true"><use href="#wf-${name}"/></svg>`;
  const layoutIcon = layout => `<svg viewBox="0 0 32 30" aria-hidden="true">${layoutIcons[layout] || layoutIcons.network}</svg>`;
  const button = (action, label, extra = '', classes = 'small') =>
    `<button type="button" class="button ${classes}" data-v-action="${action}" ${extra}>${label}</button>`;
  const fileName = path => String(path || '').split('/').pop();
  const diagramTarget = {kind:'document'};
  const copy = document => structuredClone(document);

  async function request(url, method = 'GET', body, signal) {
    const response = await fetch(url, {
      method,
      cache:'no-store',
      signal,
      ...(body === undefined ? {} : {headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),
    });
    const data = await response.json().catch(() => null);
    if (!response.ok) {
      const error = new Error(typeof data?.detail === 'string' ? data.detail : '办理失败，请稍后重试');
      error.revisionConflict = response.headers.get('X-Stella-Visualization-Conflict') === 'revision';
      throw error;
    }
    if (!data || typeof data !== 'object' || Array.isArray(data)) throw new Error('未收到有效的办理结果，请重试');
    return data;
  }

  function project(caseId, caseTitle) {
    return {
      caseId, caseTitle, templates:[], diagrams:[], hasFolder:false, loaded:false, recovered:false,
      bindingId:null, scopeNeedsReview:false, visionCapable:null, choosingFiles:false,
      active:'', setup:true, category:'', query:'', fullLibrary:false,
      marked:new Set(), paths:new Set(), recommendations:[], sourceWarnings:[], sources:[],
      catalogWarnings:[], batchWarnings:[], ocr:false, instruction:'', zoom:0, dirty:new Set(), undo:new Map(),
      targets:new Map(), presentations:new Map(), revisionInstructions:new Map(), conflicts:new Set(), draftBindings:new Map(),
      unbacked:false, busy:'', notice:'', error:false,
    };
  }

  function mount(root, options) {
    const cases = new Map();
    let current;
    let view;
    let drag;
    let frame = 0;
    let disposed = false;
    const get = name => root.querySelector(`[data-v-part="${name}"]`);
    const base = state => `/api/case-workflows/cases/${state.caseId}/visualizations`;
    const active = state => state.diagrams.find(item => item.id === state.active);
    const target = state => state.targets.get(state.active) || diagramTarget;
    const canvasTarget = choice => choice.kind === 'document' ? null : choice;
    const presentation = state => state.presentations.get(state.active) || 'auto';
    const currentElement = state => {
      const document = active(state)?.document;
      const choice = target(state);
      return choice.kind === 'document' ? document : document?.[fields[choice.kind]]?.find(item => item.id === choice.id);
    };
    const markedTemplates = state => state.templates.filter(template => state.marked.has(template.id));
    const revInstruction = state => state.revisionInstructions.get(state.active) || '';
    const visible = state => !disposed && current === state;
    function stashDrafts(state) {
      try {
        const drafts = state.diagrams.filter(item => state.dirty.has(item.id)).map(item => {
          const {sources, warnings, ...document} = item.document;
          const {id, revision, template_id} = item;
          return {id, revision, template_id, bindingId:state.draftBindings.get(id), document};
        });
        if (drafts.length) sessionStorage.setItem(draftKey(state.caseId),JSON.stringify(drafts));
        else sessionStorage.removeItem(draftKey(state.caseId));
        state.unbacked = false;
      } catch (_) {
        state.unbacked = Boolean(state.dirty.size);
      }
    }

    function restoreDrafts(state, diagrams, hasFolder, bindingId) {
      if (state.recovered) return 0;
      state.recovered = true;
      let stored;
      try {
        stored = JSON.parse(sessionStorage.getItem(draftKey(state.caseId)) || 'null');
      } catch (_) {
        return 0;
      }
      if (!Array.isArray(stored)) return 0;
      const byId = new Map(diagrams.map(diagram => [diagram.id,diagram]));
      let total = 0;
      for (const draft of stored.slice(0,60)) {
        if (typeof draft?.id !== 'string' || !/^[A-Za-z0-9_-]{1,64}$/.test(draft.id) ||
          !Number.isInteger(draft.revision) || draft.revision < 1 ||
          typeof draft.document?.title !== 'string' || !Object.hasOwn(layouts,draft.document.layout) ||
          state.dirty.has(draft.id)) continue;
        const latest = byId.get(draft.id);
        const bindingChanged = draft.bindingId && bindingId && draft.bindingId !== bindingId;
        const conflicting = bindingChanged || latest?.revision !== draft.revision;
        const sources = conflicting ? [] : latest.document.sources;
        const warnings = conflicting ? [] : latest.document.warnings;
        state.diagrams.push({...draft,document:{...draft.document,sources,warnings}});
        state.dirty.add(draft.id);
        state.draftBindings.set(draft.id,draft.bindingId || bindingId);
        if (hasFolder && conflicting) state.conflicts.add(draft.id);
        total++;
      }
      return total;
    }

    function setCase({caseId,caseTitle}) {
      const id = Number(caseId) || 0;
      if (current?.caseId === id) {
        current.caseTitle = caseTitle || current.caseTitle;
        return false;
      }
      if (!cases.has(id)) cases.set(id, project(id, caseTitle));
      current = cases.get(id);
      if (cases.size > 6) {
        for (const [key,state] of cases) {
          if (state !== current && !state.busy && !state.dirty.size) cases.delete(key);
          if (cases.size <= 6) break;
        }
      }
      current.caseTitle = caseTitle || current.caseTitle;
      drag = null;
      get('dialog')?.close();
      render();
      if (id && !current.busy) void refresh();
      return true;
    }

    function activate(context) {
      if (!setCase(context) && current.caseId && !current.busy) void refresh();
    }

    function updateNotice(state, message, error = false) {
      state.notice = message;
      state.error = error;
      if (!visible(state)) return;
      const notice = get('notice');
      if (!notice) return;
      notice.textContent = message;
      notice.hidden = !message;
      notice.classList.toggle('cv-error', error);
    }

    async function run(state, message, work, revisionTarget) {
      if (state.busy) return;
      state.busy = message;
      updateNotice(state, message);
      if (visible(state)) refreshControls();
      try {
        await work();
      } catch (error) {
        if (revisionTarget && error.revisionConflict) state.conflicts.add(revisionTarget);
        updateNotice(state, error.message, true);
      } finally {
        state.busy = '';
        if (visible(state)) render();
      }
    }

    function refresh(dismissEdits = '') {
      const state = current;
      if (!state?.caseId) return;
      return run(state, '正在读取本案图稿和案卷目录…', async () => {
        const result = await request(base(state));
        const diagrams = result.diagrams || [];
        if (dismissEdits) {
          if (!result.has_folder) throw new Error('案卷暂不可读取，当前草稿已保留。');
          state.dirty.delete(dismissEdits);
          state.conflicts.delete(dismissEdits);
          state.draftBindings.delete(dismissEdits);
          state.undo.delete(dismissEdits);
          state.targets.delete(dismissEdits);
        }
        const bindingChanged = result.binding_id && state.bindingId && result.binding_id !== state.bindingId;
        const restored = restoreDrafts(state,diagrams,result.has_folder,result.binding_id);
        const byId = new Map(diagrams.map(diagram => [diagram.id,diagram]));
        const dirty = new Map(state.diagrams.filter(diagram => state.dirty.has(diagram.id)).map(diagram => [diagram.id,diagram]));
        if (result.has_folder) {
          for (const [id,draft] of dirty) {
            const latest = byId.get(id);
            const origin = state.draftBindings.get(id);
            if ((origin && result.binding_id && origin !== result.binding_id) || latest?.revision !== draft.revision) {
              state.conflicts.add(id);
            } else {
              state.conflicts.delete(id);
              draft.document.sources = latest.document.sources;
              draft.document.warnings = latest.document.warnings;
            }
          }
        }
        state.diagrams = [...diagrams.map(diagram => dirty.get(diagram.id) || diagram),
          ...[...dirty.values()].filter(diagram => !byId.has(diagram.id))];
        state.templates = result.templates || [];
        state.hasFolder = Boolean(result.has_folder);
        if (bindingChanged) {
          state.scopeNeedsReview ||= Boolean(state.paths.size || state.ocr);
          state.paths.clear();
          state.ocr = false;
          state.recommendations = [];
          state.sources = [];
          state.sourceWarnings = [];
        }
        if (result.binding_id) state.bindingId = result.binding_id;
        state.visionCapable = typeof result.vision_capable === 'boolean' ? result.vision_capable : null;
        if (state.visionCapable !== false) state.ocr = false;
        state.catalogWarnings = result.warnings || [];
        state.loaded = true;
        if (!active(state) || restored) {
          state.active = [...dirty.keys()][0] || state.diagrams[0]?.id || '';
          state.setup = !state.active;
        } else {
          const diagram = active(state);
          const selection = target(state);
          if (selection.id && !diagram.document[fields[selection.kind]]?.some(item => item.id === selection.id)) {
            state.targets.delete(diagram.id);
          }
        }
        if (dismissEdits) stashDrafts(state);
        updateNotice(state, restored ? `已恢复 ${restored} 份未保存图稿` : '');
      });
    }

    function scope(state) {
      return {
        ...(state.bindingId ? {binding_id:state.bindingId} : {}),
        ...(state.paths.size ? {paths:[...state.paths]} : {}),
        ...(state.visionCapable === false && state.ocr ? {allow_cloud_ocr:true} : {}),
      };
    }

    function recommend() {
      const state = current;
      if (state.scopeNeedsReview || state.choosingFiles) return;
      return run(state, '正在阅读案卷并判断适合的图稿…', async () => {
        const result = await request(base(state) + '/recommend', 'POST', {
          ...scope(state), instruction:state.instruction.trim(),
        });
        state.recommendations = result.recommendations || [];
        state.sourceWarnings = result.warnings || [];
        state.sources = result.sources || [];
        state.category = '';
        state.query = '';
        state.fullLibrary = false;
        const count = state.recommendations.length;
        const message = result.mode === 'general' ? `提供 ${count} 种通用模板供选择`
          : result.mode === 'keywords' ? `按案卷关键词匹配了 ${count} 种模板`
          : `找到 ${count} 种适合本案的模板`;
        updateNotice(state, count ? message : '本次未得到推荐，请指定材料或自行选择模板。');
      });
    }

    function generate() {
      const state = current;
      if (state.scopeNeedsReview || state.choosingFiles) return;
      return run(state, '正在根据案卷生成图稿…', async () => {
        const result = await request(base(state) + '/generate', 'POST', {
          ...scope(state), template_ids:[...state.marked], instruction:state.instruction.trim(),
        });
        const diagrams = result.diagrams || [];
        state.sources = result.sources || [];
        state.sourceWarnings = result.warnings || [];
        if (!diagrams.length) throw new Error('未生成图稿，请检查材料后重试');
        state.batchWarnings = [...new Set(state.sourceWarnings.filter(warning => !diagrams.some(item =>
          item.document.warnings?.includes(warning))))];
        state.diagrams.unshift(...diagrams);
        state.active = diagrams[0].id;
        state.setup = false;
        state.zoom = 0;
        state.marked.clear();
        state.instruction = '';
        updateNotice(state, `已生成 ${diagrams.length} 份可编辑图稿`);
      });
    }

    function replaceDiagram(state, diagram) {
      const index = state.diagrams.findIndex(item => item.id === diagram.id);
      if (index >= 0) state.diagrams[index] = diagram;
      state.dirty.delete(diagram.id);
      state.conflicts.delete(diagram.id);
      state.draftBindings.delete(diagram.id);
      stashDrafts(state);
      const choice = state.targets.get(diagram.id);
      if (choice?.id && !diagram.document[fields[choice.kind]]?.some(item => item.id === choice.id)) {
        state.targets.delete(diagram.id);
      }
    }

    function save() {
      const state = current;
      const diagram = active(state);
      if (!diagram || !state.dirty.has(diagram.id)) return;
      return run(state, '正在保存修改…', async () => {
        const result = await request(base(state) + '/' + encodeURIComponent(diagram.id), 'PUT', {
          revision:diagram.revision, document:diagram.document,
          ...(state.bindingId ? {binding_id:state.bindingId} : {}),
        });
        replaceDiagram(state, result.diagram);
        updateNotice(state, '图稿已保存');
      },diagram.id);
    }

    function revise() {
      const state = current;
      const diagram = active(state);
      const instruction = revInstruction(state).trim();
      if (!diagram || !instruction) return;
      const before = copy(diagram.document);
      const choice = target(state);
      const positions = view?.movable ? Object.fromEntries([...view.positions].map(([id, {x,y}]) => [
        id, {x:Math.max(0,Math.min(positionLimit,Math.round(x))),y:Math.max(0,Math.min(positionLimit,Math.round(y)))},
      ])) : undefined;
      return run(state, '正在以当前草稿为基础调整…', async () => {
        const result = await request(base(state) + '/' + encodeURIComponent(diagram.id) + '/revise', 'POST', {
          revision:diagram.revision, document:diagram.document, instruction, positions,
          ...(choice.kind === 'document' ? {} : {target:choice}),
          ...(state.bindingId ? {binding_id:state.bindingId} : {}),
        });
        replaceDiagram(state, result.diagram);
        state.undo.set(diagram.id,{revision:result.diagram.revision,document:before});
        state.revisionInstructions.delete(diagram.id);
        updateNotice(state, '已保存调整后的图稿');
      },diagram.id);
    }

    function removeDiagram() {
      const state = current;
      const diagram = active(state);
      if (!diagram) return;
      confirmAction('删除图稿', `确定删除「${diagram.document.title}」？`, async () => {
        await run(state, '正在删除图稿…', async () => {
          const query = new URLSearchParams({revision:diagram.revision});
          if (state.bindingId) query.set('binding_id',state.bindingId);
          await request(base(state) + '/' + encodeURIComponent(diagram.id) + '?' + query, 'DELETE');
          state.diagrams = state.diagrams.filter(item => item.id !== diagram.id);
          state.dirty.delete(diagram.id);
          state.draftBindings.delete(diagram.id);
          state.targets.delete(diagram.id);
          state.presentations.delete(diagram.id);
          state.undo.delete(diagram.id);
          state.conflicts.delete(diagram.id);
          stashDrafts(state);
          state.revisionInstructions.delete(diagram.id);
          state.active = state.diagrams[0]?.id || '';
          state.setup = !state.active;
          updateNotice(state, '图稿已删除');
        },diagram.id);
      });
    }

    function render() {
      cancelAnimationFrame(frame);
      view = null;
      const state = current;
      if (!state.caseId) {
        root.innerHTML = '<p class="panel empty-state">先选择一个案件，再使用诉讼可视化。</p>';
        return;
      }
      const diagram = active(state);
      root.innerHTML = `<section class="panel cv-workbench" aria-labelledby="cv-title">
        <header class="cv-heading">
          <div><h2 id="cv-title">诉讼可视化</h2><p>从案卷提炼关系、时间与争点，形成可编辑的示意图。</p></div>
          <div class="cv-actions">
            ${diagram ? button('setup', state.setup ? '返回图稿' : icon('plus') + '新建示意图', 'data-v-lock') : ''}
            ${!state.loaded && state.error ? button('refresh', '重试') : ''}
          </div>
        </header>
        <p class="cv-notice" data-v-part="notice" role="status" aria-live="polite"></p>
        ${!state.setup && state.batchWarnings.length ? `<div class="cv-batch-warning">${warningMarkup(state.batchWarnings,'本次生成提示',true)}</div>` : ''}
        ${state.loaded ? state.setup ? setupMarkup(state) : editorMarkup(state) : ''}
      </section>
      <dialog class="cv-dialog" data-v-part="dialog" aria-label="图稿操作"></dialog>`;
      updateNotice(state, state.notice, state.error);
      if (state.loaded && state.setup) {
        renderLibrary();
      }
      if (diagram && !state.setup) {
        renderCanvas();
        renderInspector();
      }
      refreshControls();
    }

    function setupMarkup(state) {
      const categories = [...new Set(state.templates.map(template => template.category).filter(Boolean))];
      return `<div class="cv-setup">
        <section class="cv-library" aria-labelledby="cv-library-title">
          <header class="cv-section-heading"><div><h3 id="cv-library-title">模板库 <small>${state.templates.length} 种</small></h3></div>
            <input class="cv-search" data-v-input="search" type="search" aria-label="搜索模板" placeholder="搜索模板" value="${esc(state.query)}" data-v-lock>
          </header>
          <div class="cv-categories" role="group" aria-label="模板分类">
            ${['', ...categories].map(category => button('category', esc(category || '全部'), `data-v-lock data-v-value="${esc(category)}" aria-pressed="${state.category === category}"`, 'small cv-category')).join('')}
          </div>
          <div class="cv-template-grid" data-v-part="templates"></div>
          <div data-v-part="more"></div>
        </section>
        <section class="cv-composer" aria-labelledby="cv-composer-title">
          <h3 id="cv-composer-title">生成示意图</h3>
          <div data-v-part="selected" class="cv-selected"></div>
          <label for="cv-instruction">你想让读者看懂什么？</label>
          <textarea id="cv-instruction" data-v-lock data-v-input="instruction" rows="3" maxlength="${instructionsLimit}" placeholder="例如：画出三层持股关系，再列一张双方付款金额对比表。">${esc(state.instruction)}</textarea>
          ${state.hasFolder ? `<section class="cv-file-scope" aria-label="案卷材料" data-v-part="file-scope">${fileScopeMarkup(state)}</section>`
            : `<div class="cv-binding"><span>当前案件缺少可用的绑定案卷</span>${options.chooseFolder ? button('bind', '绑定案卷', 'data-v-lock') : ''}</div>`}
          <div data-v-part="setup-feedback">${setupFeedback(state)}</div>
          <p class="cv-meta">推荐与生成会将所用材料的相关内容发送给当前配置的 AI。</p>
          <div class="cv-actions">
            ${button('recommend', icon('search') + '推荐模板', 'data-v-lock', 'cv-tool')}
            ${button('generate', '生成图稿', 'data-v-lock', 'primary cv-tool')}
          </div>
        </section>
      </div>`;
    }

    function renderLibrary() {
      const state = current;
      const host = get('templates');
      if (!host) return;
      const list = state.templates;
      const query = state.query.trim().toLocaleLowerCase();
      const recommendation = new Map(state.recommendations.map(item => [item.template_id,item.reason]));
      const rank = new Map(state.recommendations.map((item,index) => [item.template_id,index]));
      const filtered = list.filter(item => (!state.category || item.category === state.category) &&
        (!query || `${item.name} ${item.description} ${item.category} ${layouts[item.layout] || ''}`.toLocaleLowerCase().includes(query)));
      filtered.sort((left,right) => (rank.get(left.id) ?? 999) - (rank.get(right.id) ?? 999));
      const showing = !state.fullLibrary && !query && !state.category ? filtered.slice(0, 8) : filtered;
      host.innerHTML = showing.map(item => {
        const reason = recommendation.get(item.id);
        return `<button type="button" class="cv-template" data-v-action="template" data-v-lock data-v-value="${esc(item.id)}" aria-pressed="${state.marked.has(item.id)}">
          <span class="cv-template-top"><span class="cv-template-icon">${layoutIcon(item.layout)}</span>
            ${recommendation.has(item.id) ? '<span class="cv-recommended">推荐</span>' : ''}
            <span class="cv-template-check">${icon('check')}</span></span>
          <strong>${esc(item.name)}</strong><span>${esc(item.description)}</span>
          ${reason ? `<span class="cv-template-reason">${esc(reason)}</span>` : ''}
        </button>`;
      }).join('') || '<p class="cv-meta">没有符合条件的模板。</p>';
      get('more').innerHTML = showing.length < filtered.length || state.fullLibrary && !query && !state.category ?
        button('library-more', state.fullLibrary ? '收起模板' : `查看全部 ${list.length} 种模板`, 'data-v-lock', 'small cv-text-action') : '';
      renderChosen();
    }

    function renderChosen() {
      const host = get('selected');
      if (!host) return;
      const picked = markedTemplates(current);
      host.innerHTML = picked.length ? `<div class="cv-tags" aria-label="已选模板">${picked.map(template =>
        button('template', `${esc(template.name)} ${icon('close')}`,
          `data-v-lock data-v-value="${esc(template.id)}" aria-label="取消选择${esc(template.name)}"`, 'small cv-tag')).join('')}</div>`
        : '<p class="cv-meta">可选择多种模板，也可直接描述需要的图稿。</p>';
    }

    function fileScopeMarkup(state) {
      const count = state.paths.size;
      const summary = state.scopeNeedsReview ? '待重新选择' : count ? `已指定 ${count} 份` : '自动选择';
      const picked = [...state.paths].map(path => `<li>${button('remove-file',
        `<span>${esc(fileName(path))}</span>${icon('close')}`,
        `data-v-lock data-v-value="${esc(path)}" title="${esc(path)}" aria-label="移除 ${esc(path)}"`,
        'small cv-file-chip')}</li>`).join('');
      return `<div class="cv-file-scope-head">
          <strong>案卷材料 <small>· ${summary}</small></strong>
          <div class="cv-actions">
            ${options.chooseFiles ? button('choose-files',icon('folder') + '选择案件文件','data-v-lock') : ''}
            ${button('refresh-files',icon('refresh'),
              'data-v-lock aria-label="刷新案卷状态" title="刷新案卷状态"','small cv-text-action')}
          </div>
        </div>
        ${picked ? `<ul class="cv-picked-files" aria-label="已指定材料">${picked}</ul>` : ''}
        ${state.scopeNeedsReview ? '<p class="cv-meta">案卷绑定已变化，请重新选择材料。</p>' : ''}
        ${count || state.scopeNeedsReview ? `<div class="cv-actions">
          ${button('files-auto','恢复自动选材','data-v-lock','small cv-text-action')}
        </div>` : ''}
        ${state.visionCapable === false ? `<label class="cv-check"><input type="checkbox" data-v-input="ocr" data-v-lock
          ${state.ocr ? 'checked' : ''}>允许对所用扫描材料进行云端 OCR</label>` : ''}`;
    }

    function renderFiles() {
      const host = get('file-scope');
      if (host) host.innerHTML = fileScopeMarkup(current);
      refreshControls();
    }

    function setupFeedback(state) {
      const warnings = [...new Set([...state.catalogWarnings, ...state.sourceWarnings])];
      const count = new Set(state.sources.filter(source => source.used_chunks === undefined || source.used_chunks > 0)
        .map(source => typeof source === 'string' ? source : source.path)).size;
      return `${count ? `<p class="cv-meta">上次使用材料 ${count} 份</p>` : ''}${warningMarkup(warnings,'材料提示',state.paths.size > 0)}`;
    }

    function warningMarkup(warnings,label = '材料提示',open = false) {
      return warnings?.length ? `<details class="cv-warnings" ${open ? 'open' : ''}><summary>${label} · ${warnings.length} 项</summary>
        <ul>${warnings.map(warning => `<li>${esc(warning)}</li>`).join('')}</ul></details>` : '';
    }

    function editorMarkup(state) {
      const document = active(state).document;
      return `<div class="cv-editor">
        <aside class="cv-drafts" aria-label="本案图稿">
          <h3>本案图稿 <small>${state.diagrams.length}</small></h3>
          <div class="cv-draft-list" data-v-part="drafts">${draftMarkup(state)}</div>
        </aside>
        <section class="cv-stage" aria-label="图稿预览">
          <div class="cv-stage-toolbar">
            <div class="cv-stage-title"><strong data-v-part="stage-title">${esc(document.title)}</strong><span class="cv-meta" data-v-part="save-state"></span></div>
            <div class="cv-actions cv-stage-actions">
              ${button('presentation','逐条查看关系','data-v-part="presentation" hidden')}
              ${button('zoom', '适合窗口', 'data-v-part="zoom" title="切换适合窗口和原尺寸"')}
              ${button('svg', 'SVG', 'data-v-lock aria-label="导出 SVG"')}
              ${button('png', 'PNG', 'data-v-lock aria-label="导出 PNG"')}
            </div>
          </div>
          <div class="cv-canvas" data-v-part="canvas"></div>
          <p class="cv-stage-help cv-meta" data-v-part="stage-help"></p>
        </section>
        <section class="cv-inspector" data-v-part="inspector" aria-label="编辑图稿"></section>
      </div>`;
    }

    function draftMarkup(state) {
      return state.diagrams.map(item => `<button type="button" class="cv-draft" data-v-action="draft" data-v-value="${esc(item.id)}" data-v-lock
        ${item.id === state.active ? 'aria-current="true"' : ''}>
        <span class="cv-draft-icon">${layoutIcon(item.document.layout)}</span><span title="${esc(item.document.title)}"><strong>${esc(item.document.title)}</strong>
        <small>${esc(layouts[item.document.layout] || '示意图')}${state.dirty.has(item.id) ? ' · 有修改' : ''}</small></span>
      </button>`).join('');
    }

    function renderCanvas() {
      const canvas = get('canvas');
      const diagram = active(current);
      if (!canvas || !diagram) return;
      const renderer = window.StellaCaseVisualizationRenderer;
      if (!renderer) {
        canvas.textContent = '画布组件未加载，请刷新页面。';
        return;
      }
      const next = renderer.render(diagram.document, {
        selected:canvasTarget(target(current)),presentation:presentation(current),
      });
      next.svg.classList.toggle('cv-movable',next.movable);
      canvas.classList.toggle('cv-actual', Boolean(current.zoom));
      canvas.replaceChildren(next.svg);
      const toggle = get('presentation');
      toggle.hidden = !next.supportsRelations;
      toggle.textContent = next.presentation === 'relations' ? '切换为连线图' : '逐条查看关系';
      get('stage-help').textContent = next.presentation === 'relations' ?
        '单击主体或关系可编辑，切换为连线图后可拖动节点。' :
        next.movable ? '单击元素编辑，拖动节点可调整位置。' : '单击元素即可编辑。';
      view = next;
    }

    function scheduleCanvas() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(renderCanvas);
    }

    function labelFor(document, choice) {
      if (choice.kind === 'document') return '整张图稿';
      const items = document[fields[choice.kind]] || [];
      const index = items.findIndex(item => item.id === choice.id);
      const item = items[index];
      if (!item) return kinds[choice.kind];
      if (choice.kind === 'row') return item.cells.find(Boolean) || `第 ${index + 1} 行`;
      if (choice.kind === 'edge' && !item.label) {
        const from = document.nodes?.find(node => node.id === item.from)?.label;
        const to = document.nodes?.find(node => node.id === item.to)?.label;
        return [from,to].filter(Boolean).join(' → ') || '连线';
      }
      return item.label || kinds[choice.kind];
    }

    function field(label, key, value, options = {}) {
      const input = options.lines ?
        `<textarea data-v-field="${key}" data-v-lock rows="${options.lines}" maxlength="${options.max || 400}" placeholder="${esc(options.hint)}">${esc(value)}</textarea>`
        : `<input type="text" data-v-field="${key}" data-v-lock maxlength="${options.max || 160}" value="${esc(value)}" placeholder="${esc(options.hint)}">`;
      return `<label class="cv-field"><span>${esc(label)}</span>${input}</label>`;
    }

    function dropdown(label, key, currentValue, values) {
      const choices = Object.entries(values);
      return `<div class="cv-form-choice"><span>${esc(label)}</span>
        <details class="cv-dropdown">
          <summary class="button" aria-label="${esc(label)}">${esc(values[currentValue] || choices[0]?.[1] || '')}${icon('chevron')}</summary>
          <div class="cv-dropdown-options" role="group" aria-label="${esc(label)}">
          ${choices.map(([value,text]) => button('field-choice', esc(text), `data-v-lock data-v-key="${key}" data-v-value="${esc(value)}" aria-pressed="${currentValue === value}"`, 'small cv-option')).join('')}
          </div>
        </details>
      </div>`;
    }

    function renderInspector() {
      const host = get('inspector');
      if (!host) return;
      const state = current;
      const diagram = active(state);
      const document = diagram.document;
      const choice = target(state);
      const item = currentElement(state);
      const documentSelected = choice.kind === 'document' || !item;
      const isTable = ['table','comparison'].includes(document.layout);
      const isDates = ['timeline','periods'].includes(document.layout);
      const isGraph = !isTable && !isDates;
      const itemCount = document[fields[choice.kind]]?.length || 0;
      const itemIndex = document[fields[choice.kind]]?.findIndex(element => element.id === choice.id) ?? -1;
      const nodes = Object.fromEntries((document.nodes || []).map(node => [node.id,node.label || '未命名节点']));
      let selectionFields;
      if (documentSelected) {
        selectionFields = field('标题','title',document.title,{max:titleLimit}) +
          field('副标题','subtitle',document.subtitle,{lines:2,max:320});
      } else if (choice.kind === 'row') {
        selectionFields = (document.columns || []).map((column,index) =>
          field(column.label || `第 ${index + 1} 列`,'cell-' + index,item.cells[index],{lines:2,max:420})).join('');
      } else {
        const labelLimit = {node:130, edge:120, column:50};
        selectionFields = field(choice.kind === 'edge' ? '连线文字' : choice.kind === 'column' ? '表头文字' : '节点文字',
          'label',item.label,{lines:choice.kind === 'node' ? 2 : 0,max:labelLimit[choice.kind]});
        if (choice.kind === 'edge') {
          selectionFields += dropdown('起点','from',item.from,nodes) + dropdown('终点','to',item.to,nodes);
        }
        if (choice.kind === 'node') {
          selectionFields += field('补充说明','detail',item.detail,{lines:2,max:360});
          if (document.layout === 'flow') selectionFields += dropdown('节点形状','kind',item.kind || 'step',flowKinds);
          if (isDates) selectionFields += field(document.layout === 'periods' ? '起始日期' : '日期','date',item.date,{max:65,hint:'如 2024-03-15'});
          if (isDates) selectionFields += field('结束日期（可选）','end_date',item.end_date,{max:65,hint:'如 2024-06-30'});
        }
      }
      if (!documentSelected && choice.kind !== 'column') {
        selectionFields += dropdown('事实标注','status',item.status || '',statuses);
        selectionFields += `<label class="cv-check"><input type="checkbox" data-v-field="emphasis" data-v-lock ${item.emphasis ? 'checked' : ''}>突出显示</label>`;
      }
      const picker = documentSelected ? '' : button('select-document','整张图','data-v-lock','small cv-text-action');
      const rows = choice.kind === 'row' || choice.kind === 'column' || choice.kind === 'node' && isDates;
      const orderedActions = !documentSelected && rows ? [
        button('move-up','上移',`data-v-lock ${itemIndex === 0 ? 'data-v-disabled' : ''}`),
        button('move-down','下移',`data-v-lock ${itemIndex + 1 === itemCount ? 'data-v-disabled' : ''}`),
      ].join('') : '';
      const editableByCount = choice.kind === 'column' ? itemCount > 2 :
        ['row','node'].includes(choice.kind) ? itemCount > 1 : true;
      const addActions = isTable ? [['row','添加行'],['column','添加列']] :
        isGraph ? [['node','添加节点'],['edge','添加连线']] : [['node',document.layout === 'periods' ? '添加期间' : '添加事件']];
      const currentTarget = labelFor(document,choice);
      const canUndo = state.undo.get(diagram.id)?.revision === diagram.revision && !state.conflicts.has(diagram.id);
      host.innerHTML = `
        <div class="cv-inspector-heading"><h3>编辑${documentSelected ? '图稿' : kinds[choice.kind]}</h3>${picker}</div>
        ${selectionFields}
        <div class="cv-actions cv-structure">
          ${addActions.map(([key,label]) => {
            const disabled = (document[fields[key]]?.length || 0) >= limits[key] ||
              key === 'edge' && (document.nodes?.length || 0) < 2;
            return button('add',label,`data-v-lock data-v-value="${key}" ${disabled ? 'data-v-disabled' : ''}`);
          }).join('')}
          ${orderedActions}
          ${!documentSelected && isGraph && choice.kind === 'node' && ('x' in item || 'y' in item) ?
            button('reset-position','恢复自动位置','data-v-lock') : ''}
          ${!documentSelected && editableByCount ? button('remove-element',`删除${kinds[choice.kind]}`,'data-v-lock','small cv-text-action') : ''}
        </div>
        <section class="cv-ai-edit" aria-labelledby="cv-ai-title">
          <h4 id="cv-ai-title">AI 微调</h4>
          <p class="cv-meta">调整范围 · <span title="${esc(currentTarget)}">${esc(currentTarget)}</span></p>
          <textarea data-v-input="revision" rows="3" maxlength="${instructionsLimit}" data-v-lock aria-label="AI 微调指令"
            placeholder="${documentSelected ? '例如：统一双方称谓，突出付款节点。' : '例如：改为“第三期价款”，并突出显示。'}">${esc(revInstruction(state))}</textarea>
          <p class="cv-meta">AI 使用当前图稿及其已有出处。</p>
          <div class="cv-actions">
            ${button('revise','交给 AI 调整','data-v-lock')}
            ${canUndo ? button('undo','撤回上次 AI 调整','data-v-lock','small cv-text-action') : ''}
          </div>
        </section>
        ${renderReferences(document,item,documentSelected)}
        ${warningMarkup(document.warnings)}
        ${!state.hasFolder ? `<p class="cv-meta">绑定案卷暂不可读取。可先导出草稿，或刷新以重新检查案卷。</p>
          ${button('refresh','重新检查案卷','data-v-lock','small cv-text-action')}` : ''}
        ${state.conflicts.has(diagram.id) ? `<p class="cv-meta">当前草稿与案卷中的版本有差异。可先导出草稿，再重新读取已保存版本。</p>
          ${button('reload-draft','重新读取已保存版本','data-v-lock','small cv-text-action')}` : ''}
        <div class="cv-inspector-footer">
          ${button('remove-draft','删除图稿','data-v-lock','small cv-text-action')}
          ${button('save','保存修改','data-v-lock','small primary')}
        </div>`;
      refreshControls();
    }

    function renderReferences(document, item, documentSelected) {
      const sources = document.sources || [];
      const refs = item.source_ids || [];
      const list = documentSelected ? sources : sources.filter(source => refs.includes(source.id));
      const previewAllowed = current.hasFolder && !current.conflicts.has(current.active);
      if (!sources.length) return '<p class="cv-meta cv-no-references">图稿暂无材料出处。</p>';
      const source = entry => `<li>
        ${previewAllowed ? button('open-source', icon('document') + esc(fileName(entry.path)), `data-v-value="${esc(entry.id)}" title="${esc(entry.path)}"`, 'small cv-source-button')
          : `<strong title="${esc(entry.path)}">${esc(fileName(entry.path))}</strong>`}
        ${entry.locator ? `<span>${esc(entry.locator)}</span>` : ''}
        ${entry.quote ? `<blockquote>${esc(entry.quote)}</blockquote>` : ''}
      </li>`;
      return `<details class="cv-references" ${!documentSelected && list.length ? 'open' : ''}>
        <summary>${documentSelected ? '案卷出处' : '所选元素出处'} · ${list.length} 条</summary>
        ${list.length ? `<ul>${list.map(source).join('')}</ul>` : '<p class="cv-meta">所选元素暂无出处。</p>'}
        ${!documentSelected && target(current).kind !== 'column' ? `<details class="cv-assign-sources"><summary>关联或移除出处</summary>
          <div>${sources.map(entry => `<label class="cv-check cv-file"><input type="checkbox" value="${esc(entry.id)}"
            data-v-lock data-v-input="reference" ${refs.includes(entry.id) ? 'checked' : ''}>
            <span>${esc(fileName(entry.path))}${entry.locator ? `<small>${esc(entry.locator)}</small>` : ''}</span></label>`).join('')}</div>
          </details>` : ''}
      </details>`;
    }

    function refreshControls() {
      const state = current;
      const diagram = active(state);
      root.querySelectorAll('[data-v-lock]').forEach(element => {
        element.disabled = Boolean(state.busy) || element.hasAttribute('data-v-disabled');
      });
      const disable = (action,test) => {
        const element = root.querySelector(`[data-v-action="${action}"]`);
        if (element) element.disabled = Boolean(state.busy) || test;
        return element;
      };
      const scopeBlocked = !state.hasFolder || state.scopeNeedsReview || state.choosingFiles;
      disable('choose-files',state.choosingFiles);
      disable('recommend',scopeBlocked);
      const generateButton = disable('generate',scopeBlocked || !state.marked.size && !state.instruction.trim());
      if (generateButton) generateButton.textContent = state.marked.size ? `生成 ${state.marked.size} 份图稿` : '生成图稿';
      if (!diagram || state.setup) return;
      const conflicted = !state.hasFolder || state.conflicts.has(diagram.id);
      disable('revise',conflicted || !revInstruction(state).trim());
      const hasChanges = state.dirty.has(diagram.id);
      disable('save',conflicted || !hasChanges);
      disable('remove-draft',conflicted);
      get('save-state').textContent = hasChanges ?
        state.unbacked ? '有未保存的修改，请在关闭前保存' : '有未保存的修改' : '已保存';
      get('stage-title').textContent = diagram.document.title;
      get('zoom').textContent = state.zoom ? '原尺寸' : '适合窗口';
    }

    function edited(redrawList = false) {
      const diagram = active(current);
      if (!diagram) return;
      const newlyDirty = !current.dirty.has(diagram.id);
      current.dirty.add(diagram.id);
      if (newlyDirty) current.draftBindings.set(diagram.id,current.bindingId);
      if (current.undo.delete(diagram.id)) root.querySelector('[data-v-action="undo"]')?.remove();
      stashDrafts(current);
      if (redrawList || newlyDirty) get('drafts').innerHTML = draftMarkup(current);
      scheduleCanvas();
      refreshControls();
    }

    function updateField(key,value) {
      const choice = target(current);
      const item = currentElement(current);
      if (!item) return;
      if (choice.kind === 'edge' && (key === 'from' && value === item.to || key === 'to' && value === item.from)) {
        updateNotice(current,'连线的起点和终点应为不同节点。',true);
        return;
      }
      if (key === 'emphasis' && value && !item.emphasis) {
        const document = active(current).document;
        const count = [...document.nodes || [], ...document.edges || [], ...document.rows || []]
          .filter(element => element.emphasis).length;
        if (count >= 2) {
          get('inspector').querySelector('[data-v-field="emphasis"]').checked = false;
          updateNotice(current,'一张示意图最多突出两处，请先取消其他重点。',true);
          return;
        }
      }
      if (key.startsWith('cell-')) item.cells[Number(key.slice(5))] = value;
      else item[key] = value;
      if (['row','node','edge'].includes(choice.kind) && !['emphasis','status','kind'].includes(key)) {
        item.status = 'manual';
        const status = get('inspector').querySelector('[aria-label="事实标注"]');
        if (status) status.firstChild.textContent = statuses.manual;
      }
      updateNotice(current,'');
      edited(key === 'title');
    }

    function chooseTarget(choice,focus = false) {
      current.targets.set(current.active,choice);
      if (view) window.StellaCaseVisualizationRenderer.setSelected?.(view.svg,canvasTarget(choice));
      renderInspector();
      if (focus) get('inspector').querySelector('input,textarea')?.focus();
    }

    function addElement(kind) {
      const document = active(current).document;
      const list = document[fields[kind]] ||= [];
      if (list.length >= limits[kind]) return;
      const id = kind + '_' + crypto.getRandomValues(new Uint32Array(2)).join('');
      const nodeIds = document.nodes?.map(node => node.id) || [];
      if (kind === 'node') list.push({id,label:'新节点',status:'manual'});
      if (kind === 'edge') list.push({id,from:nodeIds[0],to:nodeIds[1],label:'',status:'manual'});
      if (kind === 'row') list.push({id,cells:document.columns.map(() => ''),status:'manual'});
      if (kind === 'column') {
        list.push({id,label:'新列'});
        (document.rows || []).forEach(row => row.cells.push(''));
      }
      chooseTarget({kind,id},true);
      edited(true);
    }

    function moveElement(offset) {
      const document = active(current).document;
      const choice = target(current);
      const list = document[fields[choice.kind]];
      const index = list.findIndex(item => item.id === choice.id);
      const next = index + offset;
      if (next < 0 || next >= list.length) return;
      [list[index],list[next]] = [list[next],list[index]];
      if (choice.kind === 'column') (document.rows || []).forEach(row => {
        [row.cells[index],row.cells[next]] = [row.cells[next],row.cells[index]];
      });
      edited(true);
      renderInspector();
    }

    function removeElement() {
      const document = active(current).document;
      const choice = target(current);
      const list = document[fields[choice.kind]];
      const index = list.findIndex(item => item.id === choice.id);
      if (index < 0) return;
      const hasEdges = choice.kind === 'node' && document.edges?.some(edge => edge.from === choice.id || edge.to === choice.id);
      const remove = () => {
        list.splice(index,1);
        if (hasEdges) document.edges = document.edges.filter(edge => edge.from !== choice.id && edge.to !== choice.id);
        if (choice.kind === 'column') (document.rows || []).forEach(row => row.cells.splice(index,1));
        chooseTarget(diagramTarget);
        edited(true);
      };
      if (hasEdges) confirmAction('删除节点','与该节点相连的线也会一并删除。',remove);
      else remove();
    }

    function confirmAction(title,message,action,label = '确认删除') {
      const dialog = get('dialog');
      const opener = document.activeElement;
      dialog.setAttribute('aria-label',title);
      dialog.classList.remove('cv-preview');
      dialog.innerHTML = `<h3>${esc(title)}</h3><p>${esc(message)}</p>
        <div class="cv-actions">
          <button class="button small" type="button" data-cv-cancel autofocus>取消</button>
          <button class="button small primary" type="button" data-cv-confirm>${esc(label)}</button>
        </div>`;
      dialog.querySelector('[data-cv-cancel]').onclick = () => dialog.close();
      dialog.querySelector('[data-cv-confirm]').onclick = () => { dialog.close(); void action(); };
      dialog.addEventListener('close',() => {
        if (!dialog.open) opener?.focus({preventScroll:true});
      },{once:true});
      dialog.showModal();
    }

    async function openSource(id,opener) {
      const state = current;
      const source = active(state)?.document.sources?.find(item => item.id === id);
      if (!source) return;
      if (options.openSource) return options.openSource(source.path,source.locator);
      const dialog = get('dialog');
      dialog.setAttribute('aria-label','案卷原文');
      dialog.classList.add('cv-preview');
      dialog.innerHTML = `<header><div><h3>${esc(fileName(source.path))}</h3><p class="cv-meta">${esc(source.locator || source.path)}</p></div>
        <button class="button small" type="button" data-cv-cancel autofocus aria-label="关闭原文">关闭</button></header>
        ${source.quote ? `<blockquote>${esc(source.quote)}</blockquote>` : ''}
        <p class="cv-source-changed" role="status" hidden>原文件在记录引句后发生修改。上方保留当时的引句，请重新核对原文及位置。</p>
        ${!source.version ? '<p class="cv-meta">这条引句未记录文件版本。下方显示当前案卷里的原件。</p>' : ''}
        <div class="cv-preview-body" role="status">正在读取原文…</div>`;
      const body = dialog.querySelector('.cv-preview-body');
      const controller = new AbortController();
      const activePreview = () => visible(state) && dialog.open && body.isConnected;
      dialog.querySelector('[data-cv-cancel]').onclick = () => dialog.close();
      dialog.addEventListener('close',() => {
        controller.abort();
        if (dialog.open || !body.isConnected) return;
        dialog.classList.remove('cv-preview');
        dialog.replaceChildren();
        opener?.focus({preventScroll:true});
      },{once:true});
      dialog.showModal();
      try {
        const result = await request(`/api/case-manager/cases/${state.caseId}/local-files/preview`,'POST',{path:source.path},controller.signal);
        if (!activePreview()) return;
        if (source.version && typeof result.size === 'number' && typeof result.modified_at === 'string') {
          const version = source.version;
          const timeMatches = version.modified_ns && result.modified_ns ? version.modified_ns === result.modified_ns :
            version.modified_at === result.modified_at;
          dialog.querySelector('.cv-source-changed').hidden = version.size === result.size && timeMatches;
        }
        body.removeAttribute('role');
        if (['pdf','html_url','html'].includes(result.preview_kind)) {
          const frame = document.createElement('iframe');
          frame.title = `预览 ${result.name}`;
          frame.referrerPolicy = 'no-referrer';
          if (result.preview_kind === 'html') {
            frame.setAttribute('sandbox','');
            frame.srcdoc = result.content;
          } else {
            const page = String(source.locator || '').match(/(?:第\s*)?(\d+)\s*页|\bpage\s*(\d+)/i);
            frame.src = result.url + (result.preview_kind === 'pdf' && page ? '#page=' + (page[1] || page[2]) : '');
            if (result.preview_kind === 'html_url') frame.setAttribute('sandbox','');
          }
          body.replaceChildren(frame);
        } else if (['image','thumbnail'].includes(result.preview_kind)) {
          const image = document.createElement('img');
          image.alt = result.name;
          image.src = result.url || result.data_url;
          body.replaceChildren(image);
        } else if (result.preview_kind === 'text') {
          const pre = document.createElement('pre');
          pre.textContent = result.content;
          body.replaceChildren(pre);
        } else {
          body.innerHTML = `<p>当前环境无法内嵌预览此文件。请在案件文件中打开原件。</p>`;
        }
      } catch (error) {
        if (error.name !== 'AbortError' && activePreview()) body.textContent = error.message;
      }
    }

    async function saveExport(blob,name,caseId) {
      const url = URL.createObjectURL(blob);
      try {
        const downloads = window.ApexDownloads;
        const link = document.createElement('a');
        link.href = url;
        if (downloads) {
          const registered = await downloads.fetch(url,{}, {
            name,case_id:caseId,category:'case',purpose:'case',source:'案件中台 · 诉讼可视化',
          });
          if (!registered.ok) throw new Error('文件未能保存到下载中心，请重试');
          link.href = downloads.objectURL(await registered.blob());
        }
        link.download = name;
        document.body.append(link);
        link.click();
        link.remove();
      } finally {
        setTimeout(() => URL.revokeObjectURL(url),1500);
      }
    }

    async function exportDiagram(format) {
      const diagram = active(current);
      if (!diagram || !view) return;
      const state = current;
      const renderer = window.StellaCaseVisualizationRenderer;
      const exportedPresentation = presentation(state);
      const filename = (diagram.document.title.replace(/[\\/:*?"<>|\u0000-\u001f]/g,'-').trim().slice(0,100) || '诉讼示意图') + '.' + format;
      await run(state, `正在导出 ${format.toUpperCase()}…`, async () => {
        const svg = new Blob([renderer.serialize(diagram.document,{presentation:exportedPresentation})],
          {type:'image/svg+xml;charset=utf-8'});
        if (format === 'svg') await saveExport(svg,filename,state.caseId);
        else {
          const url = URL.createObjectURL(svg);
          try {
            const image = new Image();
            await new Promise((resolve,reject) => {
              image.onload = resolve;
              image.onerror = () => reject(new Error('无法生成 PNG，请尝试导出 SVG'));
              image.src = url;
            });
            const width = image.naturalWidth;
            const height = image.naturalHeight;
            const scale = Math.min(2,8192 / Math.max(width,height),Math.sqrt(20000000 / (width * height)));
            const canvas = document.createElement('canvas');
            canvas.width = Math.max(1,Math.round(width * scale));
            canvas.height = Math.max(1,Math.round(height * scale));
            canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
            const blob = await new Promise(resolve => canvas.toBlob(resolve,'image/png'));
            if (!blob) throw new Error('无法生成 PNG，请尝试导出 SVG');
            await saveExport(blob,filename,state.caseId);
          } finally {
            URL.revokeObjectURL(url);
          }
        }
        updateNotice(state,`已准备 ${format.toUpperCase()} 下载`);
      });
    }

    function clearRecommendations() {
      const state = current;
      state.recommendations = [];
      state.sourceWarnings = [];
      state.sources = [];
      renderLibrary();
      get('setup-feedback').innerHTML = setupFeedback(state);
    }

    async function bindFolder() {
      const state = current;
      try {
        if (await options.chooseFolder() && visible(state)) await refresh();
      } catch (error) {
        updateNotice(state,error.message,true);
      }
    }

    function draft(id) {
      current.active = id;
      current.setup = false;
      current.zoom = 0;
      updateNotice(current,'');
      render();
      get('drafts')?.querySelector('[aria-current]')?.focus({preventScroll:true});
    }

    function toggleTemplate(button, id) {
      if (current.marked.has(id)) current.marked.delete(id);
      else if (current.marked.size < 6) current.marked.add(id);
      else return updateNotice(current,'每次最多生成六份图稿。',true);
      root.querySelectorAll('.cv-template').forEach(element => {
        element.setAttribute('aria-pressed',String(current.marked.has(element.dataset.vValue)));
        if (!button.classList.contains('cv-template') && element.dataset.vValue === id) element.focus();
      });
      renderChosen();
      updateNotice(current,'');
      refreshControls();
    }

    async function chooseFiles(opener) {
      const state = current;
      const binding = state.bindingId;
      if (!options.chooseFiles || state.choosingFiles) return;
      state.choosingFiles = true;
      refreshControls();
      try {
        const selected = await options.chooseFiles({paths:[...state.paths],limit:fileLimit});
        if (!visible(state) || !Array.isArray(selected) || !selected.length) return;
        if (binding !== state.bindingId) throw new Error('案卷绑定已变化，请重新选择文件。');
        const paths = new Set(selected);
        if (paths.size > fileLimit) throw new Error(`一次最多指定 ${fileLimit} 份文件。`);
        state.paths = paths;
        state.scopeNeedsReview = false;
        clearRecommendations();
        updateNotice(state,'');
      } catch (error) {
        updateNotice(state,error.message,true);
      } finally {
        state.choosingFiles = false;
        if (visible(state)) {
          const restoreFocus = document.activeElement === opener || document.activeElement === document.body;
          renderFiles();
          if (restoreFocus) root.querySelector('[data-v-action="choose-files"]')?.focus({preventScroll:true});
        }
      }
    }

    function onClick(event) {
      if (event.defaultPrevented) return;
      const selector = event.target.closest('[data-diagram-kind]');
      if (selector && !current.busy) {
        if (selector.closest('[data-v-part="canvas"]')) {
          chooseTarget({kind:selector.dataset.diagramKind,id:selector.dataset.diagramId});
        }
        return;
      }
      const control = event.target.closest('[data-v-action]');
      if (!control || control.disabled || current.busy) return;
      const id = control.dataset.vValue;
      const state = current;
      const item = currentElement(state);
      switch (control.dataset.vAction) {
        case 'refresh':
        case 'refresh-files': void refresh(); break;
        case 'choose-files': void chooseFiles(control); break;
        case 'recommend': void recommend(); break;
        case 'generate': void generate(); break;
        case 'save': void save(); break;
        case 'revise': void revise(); break;
        case 'remove-draft': removeDiagram(); break;
        case 'reload-draft':
          confirmAction('重新读取图稿','重新读取会丢弃本窗口对这份图稿的未保存修改。',() => refresh(state.active),'重新读取');
          break;
        case 'bind': void bindFolder(); break;
        case 'setup':
          state.setup = !state.setup;
          render();
          root.querySelector('[data-v-action="setup"]')?.focus({preventScroll:true});
          break;
        case 'draft': draft(id); break;
        case 'category':
          state.category = id;
          root.querySelectorAll('[data-v-action="category"]').forEach(button =>
            button.setAttribute('aria-pressed',String(button.dataset.vValue === id)));
          renderLibrary();
          break;
        case 'library-more':
          state.fullLibrary = !state.fullLibrary;
          renderLibrary();
          root.querySelector('[data-v-action="library-more"]')?.focus({preventScroll:true});
          break;
        case 'template': toggleTemplate(control,id); break;
        case 'files-auto':
          state.paths.clear();
          state.scopeNeedsReview = false;
          clearRecommendations();
          renderFiles();
          root.querySelector('[data-v-action="choose-files"]')?.focus({preventScroll:true});
          break;
        case 'remove-file':
          state.paths.delete(id);
          clearRecommendations();
          renderFiles();
          (root.querySelector('[data-v-action="remove-file"]') ||
            root.querySelector('[data-v-action="choose-files"]'))?.focus({preventScroll:true});
          break;
        case 'presentation':
          if (view?.supportsRelations) {
            state.presentations.set(state.active,view.presentation === 'relations' ? 'connections' : 'relations');
            renderCanvas();
          }
          break;
        case 'zoom':
          state.zoom = 1 - state.zoom;
          get('canvas').classList.toggle('cv-actual',Boolean(state.zoom));
          refreshControls();
          break;
        case 'svg': void exportDiagram('svg'); break;
        case 'png': void exportDiagram('png'); break;
        case 'open-source': void openSource(id,control); break;
        case 'select-document': chooseTarget(diagramTarget,true); break;
        case 'add': addElement(id); break;
        case 'move-up': moveElement(-1); break;
        case 'move-down': moveElement(1); break;
        case 'remove-element': removeElement(); break;
        case 'field-choice': {
          const label = control.closest('.cv-dropdown').querySelector('summary').getAttribute('aria-label');
          updateField(control.dataset.vKey,id);
          renderInspector();
          [...get('inspector').querySelectorAll('.cv-dropdown summary')].find(el => el.getAttribute('aria-label') === label)?.focus({preventScroll:true});
          break;
        }
        case 'reset-position':
          delete item.x;
          delete item.y;
          edited();
          renderInspector();
          break;
        case 'undo': {
          const diagram = active(state);
          const previous = state.undo.get(diagram.id);
          if (previous?.revision !== diagram.revision || state.conflicts.has(diagram.id)) return;
          diagram.document = previous.document;
          state.undo.delete(diagram.id);
          state.targets.delete(diagram.id);
          updateNotice(state,'已恢复调整前的内容，保存后更新图稿。');
          state.dirty.add(diagram.id);
          state.draftBindings.set(diagram.id,state.bindingId);
          stashDrafts(state);
          render();
          break;
        }
      }
    }

    function onInput(event) {
      const input = event.target;
      if (input.disabled || current.busy || input.type === 'checkbox') return;
      const state = current;
      if (input.dataset.vField) return updateField(input.dataset.vField,input.value);
      switch (input.dataset.vInput) {
        case 'search':
          state.query = input.value;
          renderLibrary();
          break;
        case 'instruction':
          state.instruction = input.value;
          refreshControls();
          break;
        case 'revision':
          state.revisionInstructions.set(state.active,input.value);
          refreshControls();
          break;
      }
    }

    function onChange(event) {
      const input = event.target;
      if (input.disabled || current.busy || input.type !== 'checkbox') return;
      if (input.dataset.vField) return updateField(input.dataset.vField,input.checked);
      switch (input.dataset.vInput) {
        case 'ocr':
          if (current.visionCapable === false) {
            current.ocr = input.checked;
            clearRecommendations();
          }
          break;
        case 'reference': {
          const item = currentElement(current);
          const references = new Set(item.source_ids || []);
          if (input.checked && references.size >= 8) {
            input.checked = false;
            return updateNotice(current,'每个图元最多关联八条出处。',true);
          }
          if (input.checked) references.add(input.value);
          else references.delete(input.value);
          item.source_ids = [...references];
          const selectedId = input.value;
          edited();
          renderInspector();
          const chooser = get('inspector').querySelector('.cv-assign-sources');
          chooser.closest('.cv-references').open = true;
          chooser.open = true;
          [...chooser.querySelectorAll('input')].find(el => el.value === selectedId)?.focus({preventScroll:true});
          break;
        }
      }
    }

    function onKey(event) {
      if (event.defaultPrevented || event.isComposing || current.busy) return;
      if (event.key === 'Escape' && event.target.closest('[data-v-part="inspector"]') && !get('dialog')?.open) {
        const revealedMenu = event.target.closest('details[open]');
        if (revealedMenu) {
          event.preventDefault();
          revealedMenu.open = false;
          revealedMenu.querySelector('summary')?.focus();
          return;
        }
        const selected = view?.svg.querySelector('[data-diagram-kind][aria-pressed="true"]') ||
          (target(current).kind === 'document' ? view?.svg.querySelector('[data-diagram-kind="document"]') : null);
        if (selected) {
          event.preventDefault();
          selected.focus();
        }
        return;
      }
      if (!['Enter',' '].includes(event.key)) return;
      const selector = event.target.closest('[data-diagram-kind]');
      if (!selector || !selector.closest('[data-v-part="canvas"]')) return;
      event.preventDefault();
      chooseTarget({kind:selector.dataset.diagramKind,id:selector.dataset.diagramId},true);
    }

    function pointerDown(event) {
      if (current.busy || event.button !== 0 || !event.isPrimary || !view?.movable) return;
      const node = event.target.closest('[data-diagram-kind="node"]');
      if (!node || !view.svg.contains(node)) return;
      const id = node.dataset.diagramId;
      const position = view.positions.get(id);
      const matrix = view.svg.getScreenCTM();
      if (!position || !matrix) return;
      const inverse = matrix.inverse();
      const start = new DOMPoint(event.clientX,event.clientY).matrixTransform(inverse);
      drag = {id,node,start,inverse,position,pointer:event.pointerId,svg:view.svg,
        transform:node.getAttribute('transform'),x:event.clientX,y:event.clientY,moved:false,state:current};
    }

    function pointerMove(event) {
      if (!drag || drag.pointer !== event.pointerId) return;
      if (!drag.moved && Math.hypot(event.clientX - drag.x,event.clientY - drag.y) < 5) return;
      if (!drag.moved) {
        drag.svg.setPointerCapture(event.pointerId);
        drag.svg.classList.add('cv-dragging');
      }
      drag.moved = true;
      const point = new DOMPoint(event.clientX,event.clientY).matrixTransform(drag.inverse);
      drag.left = Math.round(Math.max(20,Math.min(positionLimit,drag.position.x + point.x - drag.start.x)));
      drag.top = Math.round(Math.max(110,Math.min(positionLimit,drag.position.y + point.y - drag.start.y)));
      drag.node.setAttribute('transform',`translate(${drag.left - drag.position.x} ${drag.top - drag.position.y}) ${drag.transform || ''}`);
    }

    function pointerEnd(event) {
      if (!drag || drag.pointer !== event.pointerId) return;
      const motion = drag;
      drag = null;
      if (!motion.moved || !visible(motion.state)) return;
      if (motion.svg.hasPointerCapture(motion.pointer)) motion.svg.releasePointerCapture(motion.pointer);
      if (event.type === 'pointercancel' || current.busy) {
        renderCanvas();
        return;
      }
      const item = active(current)?.document.nodes?.find(node => node.id === motion.id);
      if (!item) return;
      item.x = motion.left;
      item.y = motion.top;
      chooseTarget({kind:'node',id:motion.id});
      edited();
    }

    const listeners = {click:onClick,input:onInput,change:onChange,keydown:onKey,
      pointerdown:pointerDown,pointermove:pointerMove,pointerup:pointerEnd,pointercancel:pointerEnd};
    const guardUnbackedEdits = event => {
      if (![...cases.values()].some(state => state.unbacked)) return;
      event.preventDefault();
      event.returnValue = '';
    };
    for (const [name,listener] of Object.entries(listeners)) root.addEventListener(name,listener);
    window.addEventListener('beforeunload',guardUnbackedEdits);
    setCase(options);
    return {
      activate,setCase,refresh,
      canLeave:() => ![...cases.values()].some(state => state.unbacked),
      destroy() {
        disposed = true;
        cancelAnimationFrame(frame);
        for (const [name,listener] of Object.entries(listeners)) root.removeEventListener(name,listener);
        window.removeEventListener('beforeunload',guardUnbackedEdits);
        root.replaceChildren();
      },
    };
  }

  window.CaseVisualization = {mount};
})();
