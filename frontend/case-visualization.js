(function () {
  'use strict';

  const layoutIcons = {
    network: '<rect x="3" y="10" width="7" height="8" rx="1"/><rect x="21" y="3" width="7" height="7" rx="1"/><rect x="21" y="19" width="7" height="7" rx="1"/><path d="m10 13 11-6M10 15l11 7"/>',
    tree: '<rect x="12" y="3" width="8" height="6" rx="1"/><rect x="3" y="20" width="8" height="6" rx="1"/><rect x="21" y="20" width="8" height="6" rx="1"/><path d="M16 9v5m-9 6v-6h18v6"/>',
    flow: '<rect x="2" y="10" width="7" height="8" rx="2"/><path d="M14 10h4l2 4-2 4h-4l-2-4zM9 14h3m8 0h3"/><rect x="23" y="10" width="7" height="8" rx="2"/>',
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
  const periodKinds = {'':'期间', event:'日期节点'};
  const edgeDirections = {'':'沿用版式', forward:'从起点到终点', both:'双向', none:'无箭头'};
  const reviewStates = {pending:'待核对', stale:'需重新核对', confirmed:'本版已对照'};
  const reviewPartyColumn = /^(?:原告|被告|上诉人|被上诉人|申请人|被申请人|被?申请执行人|被执行人|被?反诉人|第三人|案外人|[甲乙丙丁]方)/;
  const headingTypes = {label:'图名或问题', fact:'事实陈述', summary:'图稿归纳'};
  const reviewSourceVersions = {current:'与记录的版本一致', changed:'原件已变化', missing:'原件缺失或不可读取',
    unknown:'旧稿没有原件版本记录', unchecked:'尚未检查原件版本'};
  const limits = {node:36, edge:64, column:8, row:80};
  const fileLimit = 20;
  const titleLimit = 140;
  const instructionsLimit = 1600;
  const positionLimit = 50000;
  const undoLimit = 30;
  const emphasisStyles = {off:'无', fill:'底色', outline:'加粗边框', both:'底色和加粗边框'};
  const edgeEmphasisStyles = {off:'无', fill:'底色', outline:'加粗连线', both:'底色和加粗连线'};
  const diagramColors = {'':'默认', red:'红色', blue:'蓝色', green:'绿色', gold:'金色', gray:'灰色', black:'黑色'};
  const diagramShapes = {'':'默认', rounded:'圆角矩形', rectangle:'矩形', pill:'胶囊形'};
  const textAlignments = {'':'默认（居中）', left:'左对齐', center:'居中', right:'右对齐'};
  // Keep 14-unit diagram text at a rendered size of at least 12 CSS pixels.
  const readingScale = 12 / 14;
  const zoomLabel = zoom => zoom === 'overview' ? '恢复阅读尺寸' : '缩放至整图';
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
  const sourceVersionWarnings = {
    changed:'原件已变化', missing:'原件缺失', unknown:'未记录可比对的文件版本',
  };
  const materialKey = source => source.material_key || source.id;

  function citationExportIndex(result, names, document) {
    const sources = [];
    const byId = new Map(result.sources.map(source => [source.id,source]));
    const rowNumbers = new Map((document.rows || []).map((row,index) => [row.id,index + 1]));
    const columnNames = new Map((document.columns || []).map(column => [column.id,column.label]));
    const numbers = new Map();
    const indexedRows = new Set();
    const pendingCells = new Map();
    let pending = false;
    const items = [];
    for (const item of result.items) {
      const refs = [];
      let unchecked = item.state !== 'confirmed';
      for (const id of item.source_ids) {
        const source = byId.get(id);
        const name = source && names.get(materialKey(source));
        if (!name) {
          unchecked = true;
          continue;
        }
        const warning = sourceVersionWarnings[source.version_state] || '';
        const match = /^(第\s*[1-9]\d{0,5}\s*(?:页|段|表第\s*[1-9]\d{0,5}\s*行)|表格第\s*[1-9]\d{0,5}\s*行|(?:脚注|尾注)\s+[1-9]\d{0,5})(?=$|\s*[（(])/
          .exec((source.locator || '').trim());
        const locator = source.version_state === 'current' && match ? match[1] : '';
        const locatorWarning = warning || (locator ? '' : '定位待核');
        const locationKey = JSON.stringify([materialKey(source),locator,locatorWarning]);
        if (!numbers.has(locationKey)) {
          numbers.set(locationKey,sources.length + 1);
          sources.push({number:sources.length + 1,label:name,locator,warning:locatorWarning});
        }
        refs.push(numbers.get(locationKey));
        unchecked ||= Boolean(locatorWarning);
      }
      pending ||= unchecked;
      const {kind,id,column_id} = item.target;
      const rowNumber = (kind === 'row' || kind === 'cell') && rowNumbers.get(id);
      const column = columnNames.get(column_id);
      const summary = kind === 'title' && item.heading_type === 'summary';
      if (rowNumber && refs.length) indexedRows.add(id);
      if (!refs.length && unchecked && rowNumber && column) {
        if (!pendingCells.has(rowNumber)) pendingCells.set(rowNumber,[]);
        pendingCells.get(rowNumber).push(column);
      } else if (refs.length || unchecked || summary) {
        const label = rowNumber ? [`第 ${rowNumber} 行`,column].filter(Boolean).join(' · ') :
          summary ? '标题与副标题（本图归纳）' : item.label;
        items.push({label,numbers:[...new Set(refs)],pending:unchecked});
      }
    }
    for (const [rowNumber,columns] of pendingCells) {
      items.push({label:`第 ${rowNumber} 行 · ${columns.join('、')}`,numbers:[],pending:true});
    }
    return {items,sources,pending,indexedRows:[...indexedRows]};
  }

  async function request(url, method = 'GET', body, signal) {
    const file = body instanceof Blob;
    const response = await fetch(url, {
      method,
      cache:'no-store',
      signal,
      ...(body === undefined ? {} : {headers:{'Content-Type':file ? body.type : 'application/json'},body:file ? body : JSON.stringify(body)}),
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
      catalogWarnings:[], batchWarnings:[], ocr:false, instruction:'', zoom:'reading', dirty:new Set(), undo:new Map(),
      targets:new Map(), presentations:new Map(), revisionInstructions:new Map(), conflicts:new Set(), draftBindings:new Map(),
      unbacked:false, busy:'', generating:false, notice:'', error:false, showUncertain:false, multi:new Map(), groups:new Map(), warningViews:new Map(), boxMode:false,
    };
  }

  function mount(root, options) {
    const cases = new Map();
    let current;
    let view;
    let drag;
    let marquee;
    let suppressClick = false;
    let fieldEdit;
    let trackpadPinch;
    let touchDistance = 0;
    let frame = 0;
    let disposed = false;
    let loadingAnimation;
    const get = name => root.querySelector(`[data-v-part="${name}"]`);
    const base = state => `/api/case-workflows/cases/${state.caseId}/visualizations`;
    const active = state => state.diagrams.find(item => item.id === state.active);
    const target = state => state.targets.get(state.active) || diagramTarget;
    const selection = state => state.multi.get(state.active) || [];
    const canvasTarget = choice => choice.kind === 'document' ? null : choice;
    const presentation = state => state.presentations.get(state.active) ||
      (active(state)?.document.layout === 'network' ? 'connections' : 'auto');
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

    let fullscreenFrame = null;
    let fullscreenFrameStyle = '';
    let fullscreenHost = null;
    let fullscreenHostStyle = '';
    let fullscreenAttempt = 0;
    function syncFullscreenButton() {
      const control = get('fullscreen');
      if (!control) return;
      const enabled = root.classList.contains('cv-fullscreen');
      control.textContent = enabled ? '退出展开' : '展开编辑区';
      control.setAttribute('aria-pressed', String(enabled));
    }
    function exitFullscreen(restoreFocus = true) {
      fullscreenAttempt++;
      if (!root.classList.contains('cv-fullscreen') && !fullscreenFrame) return;
      root.classList.remove('cv-fullscreen');
      if (fullscreenFrame) {
        fullscreenFrame.style.cssText = fullscreenFrameStyle;
        fullscreenFrame = null;
      }
      if (fullscreenHost) {
        fullscreenHost.style.cssText = fullscreenHostStyle;
        fullscreenHost = null;
      }
      if (document.fullscreenElement === root) void document.exitFullscreen().catch(() => {});
      syncFullscreenButton();
      if (restoreFocus) get('fullscreen')?.focus({preventScroll:true});
    }
    async function toggleFullscreen() {
      if (root.classList.contains('cv-fullscreen')) return exitFullscreen();
      const attempt = ++fullscreenAttempt;
      root.classList.add('cv-fullscreen');
      syncFullscreenButton();
      try {
        if (!root.requestFullscreen) throw new Error('fullscreen unavailable');
        await root.requestFullscreen();
        if (attempt !== fullscreenAttempt) {
          if (document.fullscreenElement === root) await document.exitFullscreen().catch(() => {});
          return;
        }
      } catch (_) {
        if (attempt !== fullscreenAttempt) return;
        // WKWebView may not implement fullscreen; expand the same-origin
        // workbench frame within the application window instead.
        try {
          const frameElement = window.frameElement;
          if (frameElement) {
            fullscreenFrame = frameElement;
            fullscreenFrameStyle = frameElement.style.cssText;
            Object.assign(frameElement.style, {position:'fixed', inset:'0', width:'100vw', height:'100vh', zIndex:'2147483647'});
            const host = frameElement.closest('.tab-content-area');
            if (host) {
              fullscreenHost = host;
              fullscreenHostStyle = host.style.cssText;
              for (const [name, value] of Object.entries({top:'0',left:'0',right:'0',bottom:'0','z-index':'2147483646'})) {
                host.style.setProperty(name,value,'important');
              }
            }
          }
        } catch (_) { /* Standalone fallback fills this document. */ }
      }
      get('fullscreen')?.focus({preventScroll:true});
    }
    function fullscreenChanged() {
      if (root.classList.contains('cv-fullscreen') && !fullscreenFrame && document.fullscreenElement !== root) {
        fullscreenAttempt++;
        root.classList.remove('cv-fullscreen');
        syncFullscreenButton();
      }
    }

    function setCase({caseId,caseTitle}) {
      const id = Number(caseId) || 0;
      if (current?.caseId === id) {
        current.caseTitle = caseTitle || current.caseTitle;
        return false;
      }
      if (current) exitFullscreen(false);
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
      get('review')?.close();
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

    async function run(state, message, work, revisionTarget, generating = false) {
      if (state.busy) return;
      state.busy = message;
      state.generating = generating;
      updateNotice(state, message);
      if (visible(state)) {
        if (generating) {
          render();
          get('generation-status')?.focus({preventScroll:true});
        } else refreshControls();
      }
      try {
        await work();
      } catch (error) {
        if (revisionTarget && error.revisionConflict) state.conflicts.add(revisionTarget);
        updateNotice(state, error.message, true);
      } finally {
        if (generating && visible(state)) await window.StellaDotGridLoader?.fadeOut(get('generation-status'));
        const restoreFocus = generating && visible(state) && get('generation-status')?.contains(document.activeElement);
        state.busy = '';
        state.generating = false;
        if (visible(state)) {
          render();
          if (restoreFocus && !root.hidden) (state.setup ? root.querySelector('[data-v-action=generate]') : get('canvas'))?.focus({preventScroll:true});
        }
      }
    }

    function refresh(dismissEdits = '') {
      const state = current;
      if (!state?.caseId) return;
      return run(state, '正在读取本案图稿和案卷目录…', async () => {
        const records = window.StellaCaseTaskResults;
        const [result,rows] = await Promise.all([request(base(state)),records?.list(state.caseId,'case_visualization')]);
        const {diagrams,selected} = await window.StellaCaseTaskDiagram.merge(state.caseId,result.diagrams||[],rows);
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
          for (const previous of state.diagrams) {
            if (bindingChanged || !dirty.has(previous.id) && byId.get(previous.id)?.revision !== previous.revision) {
              state.undo.delete(previous.id);
            }
          }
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
          const previous = state.active;
          state.active = [...dirty.keys()][0] || state.diagrams[0]?.id || '';
          state.setup = !state.active;
          if (state.active !== previous) state.zoom = 'reading';
        } else {
          const diagram = active(state);
          const selection = target(state);
          if (selection.id && !diagram.document[fields[selection.kind]]?.some(item => item.id === selection.id)) {
            state.targets.delete(diagram.id);
          }
        }
        if (selected && !restored && (selected.requested || !state.deliverySeen)) {
          window.StellaCaseTaskDiagram.apply(state,selected);
          state.deliverySeen = selected.delivery.id;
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
        state.libraryAuthor = '';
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
        state.zoom = 'reading';
        state.marked.clear();
        state.instruction = '';
        updateNotice(state, `已生成 ${diagrams.length} 份可编辑图稿`);
      }, undefined, true);
    }

    async function regenerate() {
      const state = current;
      const original = active(state);
      if (!original || !state.bindingId || !state.hasFolder || state.conflicts.has(original.id)) return;
      await run(state, '正在重新读取案卷并生成图稿…', async () => {
        if (original.delivery) await window.StellaCaseTaskResults.commit(original);
        const result = await request(base(state) + '/' + encodeURIComponent(original.id) + '/regenerate', 'POST', {
          revision:original.revision, binding_id:state.bindingId,
        });
        const diagram = result.diagrams?.[0];
        if (!diagram?.id || diagram.id === original.id) throw new Error('未收到新图稿，请重试。');
        state.diagrams.unshift(diagram);
        state.active = diagram.id;
        state.zoom = 'reading';
        state.batchWarnings = (result.warnings || []).filter(warning => !diagram.document.warnings?.includes(warning));
        updateNotice(state, '已生成新图稿，原图稿已保留。');
      },original.id, true);
      if (visible(state)) {
        if (state.active !== original.id) get('drafts')?.querySelector('[aria-current]')?.focus({preventScroll:true});
        else (get('regenerate')?.disabled ? get('canvas') : get('regenerate'))?.focus({preventScroll:true});
      }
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
        if (diagram.delivery) await window.StellaCaseTaskResults.commit(diagram);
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
      const before = undoSnapshot(state, 'revise');
      const choice = target(state);
      const positions = view?.movable ? Object.fromEntries([...view.positions].map(([id, {x,y}]) => [
        id, {x:Math.max(0,Math.min(positionLimit,Math.round(x))),y:Math.max(0,Math.min(positionLimit,Math.round(y)))},
      ])) : undefined;
      return run(state, '正在以当前草稿为基础调整…', async () => {
        if (diagram.delivery) await window.StellaCaseTaskResults.commit(diagram);
        const result = await request(base(state) + '/' + encodeURIComponent(diagram.id) + '/revise', 'POST', {
          revision:diagram.revision, document:diagram.document, instruction, positions,
          ...(choice.kind === 'document' ? {} : {target:choice}),
          ...(state.bindingId ? {binding_id:state.bindingId} : {}),
        });
        replaceDiagram(state, result.diagram);
        pushUndo(state,diagram.id,before);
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
          if (diagram.delivery) await window.StellaCaseTaskResults.commit(diagram);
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
          state.zoom = 'reading';
          updateNotice(state, '图稿已删除');
        },diagram.id);
      });
    }

    function render() {
      loadingAnimation?.destroy();
      loadingAnimation = null;
      get('review')?.close();
      get('citation-export')?.close();
      cancelAnimationFrame(frame);
      view = null;
      fieldEdit = null;
      trackpadPinch = null;
      touchDistance = 0;
      const state = current;
      const diagram = active(state);
      options.actions.innerHTML = diagram ? button('setup', state.setup ? '返回图稿' : icon('plus') + '新建示意图', 'data-v-lock', state.setup ? 'workflow-tool' : 'workflow-tool export-trigger') : '';
      if (!state.caseId && !diagram?.delivery && !state.libraryAuthor) {
        root.innerHTML = '<p class="panel empty-state">先选择一个案件，再使用诉讼可视化。</p>';
        return;
      }
      root.innerHTML = `<section class="panel cv-workbench" aria-label="诉讼可视化工作区">
        <p class="cv-notice" data-v-part="notice" role="status" aria-live="polite"></p>
        ${!state.loaded && state.error ? button('refresh', '重试') : ''}
        ${(!state.setup || state.libraryAuthor) && state.batchWarnings.length ? `<div class="cv-batch-warning">${warningMarkup(state.batchWarnings,'本次生成提示',true)}</div>` : ''}
        ${state.loaded ? state.setup ? setupMarkup(state) : editorMarkup(state) : ''}
        ${state.generating ? `<div class="cv-generation-overlay stella-loader-enter" data-v-part="generation-status" tabindex="-1" role="status" aria-live="polite">
          <div class="cv-generation-card"><div class="cv-generation-dots" data-v-part="generation-dots" aria-hidden="true"></div>
          <h3>正在生成图稿</h3><p>已提交请求，正在读取案卷并生成图稿，请稍候。</p>
          <progress aria-label="图稿生成中，进度尚不可确定"></progress>
          <p class="cv-meta">生成时间取决于材料和 AI 响应速度</p></div></div>` : ''}
      </section>
      <dialog class="cv-dialog" data-v-part="dialog" aria-label="图稿操作"></dialog>`;
      updateNotice(state, state.notice, state.error);
      if (state.generating) {
        root.querySelector('.cv-setup, .cv-editor')?.setAttribute('inert', '');
        loadingAnimation = window.StellaDotGridLoader?.mount(get('generation-dots'), {visibilityRoot:root});
      }
      if (state.loaded && state.setup) {
        renderLibrary();
      }
      if (diagram && !state.setup) {
        const canvas = get('canvas');
        for (const [name,listener] of Object.entries(zoomListeners)) canvas.addEventListener(name,listener,{passive:false});
        renderCanvas();
        renderInspector();
      }
      refreshControls();
    }

    function setupMarkup(state) {
      const categories = [...new Set(state.templates.map(template => template.category).filter(Boolean))];
      return `<div class="cv-setup">
        <section class="cv-library" aria-labelledby="cv-library-title">
          <header class="cv-section-heading"><div><h3 id="cv-library-title">模板库 <small>${state.templates.length} 种${state.libraryAuthor?' · 由 '+esc(state.libraryAuthor)+' 生成':''}</small></h3></div>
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
          <p class="cv-meta">直接提交会将相关材料发送给当前配置的 AI。${window.StellaCaseTaskEntry ? '交给任务中心时，请核对或补选原件。' : ''}</p>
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
              ${button('regenerate','重新生成','data-v-lock data-v-part="regenerate" title="重新生成一份图稿，保留当前图稿"')}
              ${button('undo','撤销','data-v-lock data-v-part="undo" title="撤销当前图稿的上一步编辑"')}
              ${document.layout === 'network' ? `<details class="cv-dropdown"><summary class="button small" aria-label="按类别全选">按类别全选${icon('chevron')}</summary><div class="cv-dropdown-options" role="group" aria-label="选择元素类别">${Object.entries(window.StellaCaseVisualizationRenderer.nodeTypes).map(([value,label]) => button('select-type',esc(label),`data-v-value="${esc(value)}" data-v-lock`,'small cv-option')).join('')}</div></details>
                ${button('box-mode',state.boxMode ? '退出框选' : '框选模式',`data-v-part="box-mode" aria-pressed="${state.boxMode}" title="开启后可用鼠标左键或触控板拖动框选；也可直接按住鼠标右键拖动"`)}` : ''}
              ${button('presentation','逐条查看关系','data-v-part="presentation" hidden')}
              ${document.layout === 'network' ? button('uncertain', state.showUncertain ? '隐藏待核实' : '显示待核实', `data-v-part="uncertain" aria-pressed="${state.showUncertain}"`) : ''}
              ${button('fullscreen', root.classList.contains('cv-fullscreen') ? '退出展开' : '展开编辑区', 'data-v-part="fullscreen" title="让编辑区铺满窗口，仍可编辑图稿" aria-pressed="' + root.classList.contains('cv-fullscreen') + '"')}
              ${button('review','图稿复核','data-v-lock')}
              ${button('svg', 'SVG', 'data-v-lock aria-label="导出 SVG"')}
              ${button('png', 'PNG', 'data-v-lock aria-label="导出 PNG"')}
            </div>
          </div>
          <div class="cv-canvas" data-v-part="canvas" role="group" aria-label="图稿画布" tabindex="0"></div>
          <div class="cv-stage-footer">
            <p class="cv-meta" data-v-part="stage-help"></p>
            ${button('zoom',zoomLabel(state.zoom),'data-v-part="zoom" title="调整图稿在画布中的显示大小"','small')}
          </div>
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
        selected:current.groups.get(current.active)?.length ? {kind:'edge',id:current.groups.get(current.active)[0]} : canvasTarget(target(current)),
        presentation:presentation(current),showUncertain:current.showUncertain,
      });
      next.svg.classList.toggle('cv-movable',next.movable);
      canvas.style.setProperty('--cv-reading-width', `${Math.ceil(next.svg.viewBox.baseVal.width * readingScale)}px`);
      applyCanvasZoom(canvas,next.svg);
      canvas.replaceChildren(next.svg);
      markSelection(next.svg,selection(current));
      canvas.classList.toggle('cv-box-mode',current.boxMode);
      const toggle = get('presentation');
      const uncertain = get('uncertain');
      if (uncertain) {
        uncertain.textContent = current.showUncertain ? '隐藏待核实' : '显示待核实';
        uncertain.setAttribute('aria-pressed', String(current.showUncertain));
      }
      toggle.hidden = !next.supportsRelations;
      toggle.textContent = next.presentation === 'relations' ? '切换为连线图' :
        diagram.document.layout === 'network' ? '按主体查看关系' : '逐条查看关系';
      get('stage-help').textContent = current.boxMode ? '框选模式：拖动画框选择节点和连线；再次点击按钮退出。' : next.presentation === 'relations' ?
        '单击名称或关系可编辑。切换为连线图可查看原摆放并拖动节点。' :
        next.hasAdditionalRelations ? '可拖动节点调整位置。其余关系在图下，也可按主体查看全部关系。' :
        next.movable ? '单击元素编辑，拖动节点可调整位置。' : '单击元素即可编辑。';
      if (next.hasUnconnectedNodes) get('stage-help').textContent += ' 未连接节点在图下，可点选核对出处。';
      view = next;
    }

    function scheduleCanvas() {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(renderCanvas);
    }

    function applyCanvasZoom(canvas,svg) {
      const zoom = current.zoom;
      canvas.classList.toggle('cv-reading',zoom === 'reading');
      canvas.classList.toggle('cv-overview',zoom === 'overview');
      const {width,height} = svg.viewBox.baseVal;
      canvas.style.setProperty('--cv-paper-ratio',width / height);
      canvas.style.setProperty('--cv-zoom-width',typeof zoom === 'number' ? `${svg.viewBox.baseVal.width * zoom}px` : '');
      const control = get('zoom');
      const label = zoomLabel(zoom);
      if (control.textContent !== label) control.textContent = label;
    }

    function zoomCanvas(canvas,factor,x,y) {
      const svg = view?.svg;
      if (!svg || !canvas?.contains(svg) || factor === 1) return;
      const bounds = svg.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      const scale = bounds.width / svg.viewBox.baseVal.width;
      const zoom = Math.max(Math.min(scale,.12),Math.min(4,scale * factor));
      if (zoom === scale) return;
      current.zoom = zoom;
      applyCanvasZoom(canvas,svg);
      // Keep the point under the gesture fixed as the SVG grows or shrinks.
      const resized = svg.getBoundingClientRect();
      canvas.scrollLeft += resized.left + (x - bounds.left) * resized.width / bounds.width - x;
      canvas.scrollTop += resized.top + (y - bounds.top) * resized.height / bounds.height - y;
    }

    function wheelZoom(event) {
      if (!event.ctrlKey || !event.cancelable) return;
      event.preventDefault();
      const canvas = event.currentTarget;
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? canvas.clientHeight : 1;
      if (!trackpadPinch && !touchDistance) {
        zoomCanvas(canvas,Math.exp(-event.deltaY * unit / 100),event.clientX,event.clientY);
      }
    }

    function gestureZoom(event) {
      if (event.type === 'gesturestart') {
        trackpadPinch = {canvas:event.currentTarget,scale:1};
      }
      if (!trackpadPinch) return;
      event.preventDefault();
      if (event.type === 'gestureend') {
        trackpadPinch = null;
      } else if (event.type === 'gesturechange' && Number.isFinite(event.scale) && event.scale > 0) {
        if (!touchDistance) {
          zoomCanvas(trackpadPinch.canvas,event.scale / trackpadPinch.scale,event.clientX,event.clientY);
        }
        trackpadPinch.scale = event.scale;
      }
    }

    function touchZoom(event) {
      const canvas = event.currentTarget;
      const [first,second] = event.touches;
      if (event.touches.length !== 2 || !canvas.contains(first.target) || !canvas.contains(second.target)) {
        touchDistance = 0;
        return;
      }
      const distance = Math.hypot(first.clientX - second.clientX,first.clientY - second.clientY);
      if (!distance) return;
      event.preventDefault();
      if (touchDistance && event.type === 'touchmove') {
        zoomCanvas(canvas,distance / touchDistance,(first.clientX + second.clientX) / 2,(first.clientY + second.clientY) / 2);
      }
      touchDistance = distance;
      if (drag) {
        const motion = drag;
        drag = null;
        if (motion.moved) {
          if (motion.svg.hasPointerCapture(motion.pointer)) motion.svg.releasePointerCapture(motion.pointer);
          motion.svg.classList.remove('cv-dragging');
          if (motion.transform === null) motion.node.removeAttribute('transform');
          else motion.node.setAttribute('transform',motion.transform);
        }
      }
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
          <summary class="button" aria-label="${esc(label)}">${esc(currentValue === '__mixed' ? '不一致' : values[currentValue] || choices[0]?.[1] || '')}${icon('chevron')}</summary>
          <div class="cv-dropdown-options" role="group" aria-label="${esc(label)}">
          ${choices.map(([value,text]) => button('field-choice', esc(text), `data-v-lock data-v-key="${key}" data-v-value="${esc(value)}" aria-pressed="${currentValue === value}"`, 'small cv-option')).join('')}
          </div>
        </details>
      </div>`;
    }

    function orderLabel(document, kind, item) {
      const values = kind === 'row' ? item.cells.filter((_, i) =>
        !window.StellaCaseVisualizationRenderer.isSourceColumn(document.columns[i].label)) : [item.date, item.label];
      return values.filter(Boolean).join(' · ') || '未命名' + kinds[kind];
    }

    function orderEditor(document, choice) {
      const items = document[fields[choice.kind]];
      const label = {row:'行', column:'列', node:document.layout === 'periods' ? '期间' : '事件'}[choice.kind];
      return `<details class="cv-dropdown">
        <summary class="button">拖动调整${label}顺序${icon('chevron')}</summary>
        <div class="cv-dropdown-options cv-order" data-v-part="order" data-reorder-list>
          ${items.map((item, index) => {
            const title = esc(orderLabel(document, choice.kind, item));
            return `<div aria-current="${item.id === choice.id}">
              <button type="button" class="apex-reorder-grip" data-v-lock aria-label="拖动排序" aria-describedby="cv-order-${index}"></button>
              <span id="cv-order-${index}" title="${title}">${title}</span>
            </div>`;
          }).join('')}
        </div>
      </details>`;
    }

    function renderInspector() {
      const host = get('inspector');
      if (!host) return;
      fieldEdit = null;
      const state = current;
      const previousWarning = host.querySelector('[data-v-part="diagram-warnings"]');
      if (previousWarning) state.warningViews.set(previousWarning.dataset.diagramId,
        {fingerprint:previousWarning.dataset.warningFingerprint,open:previousWarning.open});
      const diagram = active(state);
      const document = diagram.document;
      const warningFingerprint = JSON.stringify(document.warnings || []);
      const warningView = state.warningViews.get(diagram.id);
      const warningOpen = warningView?.fingerprint === warningFingerprint ? warningView.open :
        document.warnings?.some(warning => /未连接节点|待核实建议|未获引句直接支持/.test(warning));
      const choice = target(state);
      const item = currentElement(state);
      const grouped = state.groups.get(state.active);
      if (grouped?.length) {
        const edges = grouped.map(id => document.edges.find(edge => edge.id === id)).filter(Boolean);
        host.innerHTML = `<div class="cv-inspector-heading"><h3>合并显示的关系 · ${edges.length} 条</h3>${button('clear-group','整张图','data-v-lock','small cv-text-action')}</div>
          <p class="cv-meta">选择一条关系，可单独编辑并查看其出处。</p>
          <div class="cv-group-relations">${edges.map(edge => button('group-edge',
            `${esc(edge.label || '未命名关系')}<small> · ${esc(statuses[edge.status] || '未标注')} · ${edge.source_ids?.length || 0} 条出处</small>`,
            `data-v-lock data-v-value="${esc(edge.id)}"`, 'small cv-option')).join('')}</div>
          <div class="cv-inspector-footer">${button('save','保存修改','data-v-lock','small primary')}</div>`;
        refreshControls();
        return;
      }
      const selected = selection(state);
      if (selected.length) {
        const nodes = selected.filter(entry => entry.kind === 'node').length;
        const edges = selected.length - nodes;
        const common = (key,kind) => {
          const values = selected.filter(entry => !kind || entry.kind === kind)
            .map(entry => document[fields[entry.kind]]?.find(item => item.id === entry.id)?.[key] || '');
          return values.every(value => value === values[0]) ? values[0] : '__mixed';
        };
        host.innerHTML = `<div class="cv-inspector-heading"><h3>批量编辑 · ${selected.length} 项</h3>${button('clear-selection','取消选择','data-v-lock','small cv-text-action')}</div>
          <p class="cv-meta">已选 ${nodes} 个节点、${edges} 条连线。颜色适用于节点和连线，形状仅适用于节点。</p>
          ${dropdown('颜色','batch-color',common('color'),diagramColors)}
          ${nodes ? dropdown('节点形状','batch-shape',common('shape','node'),diagramShapes) : ''}
          ${nodes ? dropdown('节点文字对齐','batch-text_align',common('text_align','node'),textAlignments) : ''}
          <div class="cv-inspector-footer">${button('save','保存修改','data-v-lock','small primary')}</div>`;
        refreshControls();
        return;
      }
      const documentSelected = choice.kind === 'document' || !item;
      const isTable = ['table','comparison'].includes(document.layout);
      const isDates = ['timeline','periods'].includes(document.layout);
      const isGraph = !isTable && !isDates;
      const itemCount = document[fields[choice.kind]]?.length || 0;
      const nodes = Object.fromEntries((document.nodes || []).map(node => [node.id,node.label || '未命名节点']));
      let selectionFields;
      if (documentSelected) {
        selectionFields = field('标题','title',document.title,{max:titleLimit}) +
          field('副标题','subtitle',document.subtitle,{lines:2,max:320});
      } else if (choice.kind === 'row') {
        selectionFields = (document.columns || []).map((column,index) =>
          field(column.label || `第 ${index + 1} 列`,'cell-' + index,item.cells[index],{lines:2,max:420}) +
          (window.StellaCaseVisualizationRenderer.sourceCellText(document,item,index) !== null ?
            `<p class="cv-meta">图稿展示本行已关联的材料与位置，请在下方核对原文。旧图中的 p 编号是内部摘录编号。</p>` : '')).join('');
      } else {
        const labelLimit = {node:130, edge:120, column:50};
        selectionFields = field(choice.kind === 'edge' ? '连线文字' : choice.kind === 'column' ? '表头文字' : '节点文字',
          'label',item.label,{lines:choice.kind === 'node' ? 2 : 0,max:labelLimit[choice.kind]});
        if (choice.kind === 'edge') {
          selectionFields += dropdown('起点','from',item.from,nodes) + dropdown('终点','to',item.to,nodes);
          selectionFields += dropdown('箭头方向','direction',item.direction || '',edgeDirections);
        }
        if (choice.kind === 'node') {
          const renderer = window.StellaCaseVisualizationRenderer;
          const isPeriod = document.layout === 'periods';
          const point = isPeriod && item.type === 'event' && !item.end_date;
          const nodeType = isGraph ? renderer.nodeType(item,document.layout) : '';
          if (isGraph) {
            const types = renderer.nodeTypes;
            const automatic = renderer.nodeType({...item,type:''},document.layout);
            selectionFields += dropdown('元素类型','type',item.type || '',{
              '':automatic && automatic !== 'generic' ? `自动 · ${types[automatic]}` : '自动',
              ...types,
            });
          }
          if (isPeriod) selectionFields += dropdown('时间类型','type',point ? 'event' : '',periodKinds);
          selectionFields += field('补充说明','detail',item.detail,{lines:2,max:360});
          if (document.layout === 'flow') selectionFields += dropdown('流程角色','kind',item.kind || 'step',flowKinds);
          if (isDates || nodeType === 'event' || item.date || item.end_date) {
            selectionFields += field(isPeriod && !point ? '起始日期' : '日期','date',item.date,{max:65,hint:'如 2024-03-15'});
            if (!point) selectionFields += field('结束日期（可选）','end_date',item.end_date,{max:65,hint:'如 2024-06-30'});
          }
        }
      }
      if (!documentSelected && choice.kind !== 'column') {
        if (item.status === 'uncertain' && ['claimed','disputed'].includes(item.reported_status)) {
          selectionFields += `<p class="cv-meta">待核实；原标${item.reported_status === 'claimed' ? '一方主张' : '存在争议'}，引句不足以核验，请核对出处。</p>`;
        }
        selectionFields += dropdown('事实标注','status',item.status || '',statuses);
        const defaultEmphasis = document.layout === 'network' && choice.kind === 'node';
        selectionFields += dropdown('突出显示','emphasis_style',item.emphasis ? item.emphasis_style || 'both' :
          defaultEmphasis && !item.emphasis_override ? 'default' : 'off',
          defaultEmphasis ? {default:'默认',...emphasisStyles} : choice.kind === 'edge' ? edgeEmphasisStyles : emphasisStyles);
      }
      if (document.layout === 'network' && !documentSelected && ['node','edge'].includes(choice.kind)) {
        selectionFields += dropdown('颜色','color',item.color || '',diagramColors);
        if (choice.kind === 'node') selectionFields += dropdown('形状','shape',item.shape || '',diagramShapes) +
          dropdown('文字对齐','text_align',item.text_align || '',textAlignments);
      }
      const picker = documentSelected ? '' : button('select-document','整张图','data-v-lock','small cv-text-action');
      const canOrder = choice.kind === 'row' || choice.kind === 'column' || choice.kind === 'node' && isDates;
      const editableByCount = choice.kind === 'column' ? itemCount > 2 :
        ['row','node'].includes(choice.kind) ? itemCount > 1 : true;
      const addActions = isTable ? [['row','添加行'],['column','添加列']] :
        isGraph ? [['node','添加节点'],['edge','添加连线']] : [['node',document.layout === 'periods' ? '添加期间' : '添加事件']];
      const currentTarget = labelFor(document,choice);
      const previous = state.undo.get(diagram.id)?.at(-1);
      const canUndo = previous && !state.conflicts.has(diagram.id);
      const canArrange = document.layout === 'network' && document.nodes.some(node => 'x' in node || 'y' in node);
      host.innerHTML = `
        <div class="cv-inspector-heading"><h3>编辑${documentSelected ? '图稿' : kinds[choice.kind]}</h3>${picker}</div>
        ${!documentSelected && canOrder && itemCount > 1 ? orderEditor(document,choice) : ''}
        ${selectionFields}
        <div class="cv-actions cv-structure">
          ${addActions.map(([key,label]) => {
            const disabled = (document[fields[key]]?.length || 0) >= limits[key] ||
              key === 'edge' && (document.nodes?.length || 0) < 2;
            return button('add',label,`data-v-lock data-v-value="${key}" ${disabled ? 'data-v-disabled' : ''}`);
          }).join('')}
          ${canArrange ? button('arrange','重新排布','data-v-lock title="按现有关系重新排布全部节点"') : ''}
          ${canUndo && previous.action === 'arrange' ? button('undo','撤回重新排布','data-v-lock','small cv-text-action') : ''}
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
            ${canUndo && previous.action === 'revise' ? button('undo','撤回上次 AI 调整','data-v-lock','small cv-text-action') : ''}
          </div>
        </section>
        ${renderReferences(document,item,documentSelected)}
        ${warningMarkup(document.warnings,'图稿提示',warningOpen).replace('<details ',
          `<details data-v-part="diagram-warnings" data-diagram-id="${esc(diagram.id)}" data-warning-fingerprint="${esc(warningFingerprint)}" `)}
        ${!state.hasFolder ? `<p class="cv-meta">绑定案卷暂不可读取。可先导出草稿，或刷新以重新检查案卷。</p>
          ${button('refresh','重新检查案卷','data-v-lock','small cv-text-action')}` : ''}
        ${state.conflicts.has(diagram.id) ? `<p class="cv-meta">当前草稿与案卷中的版本有差异。可先导出草稿，再重新读取已保存版本。</p>
          ${button('reload-draft','重新读取已保存版本','data-v-lock','small cv-text-action')}` : ''}
        <div class="cv-inspector-footer">
          ${button('remove-draft','删除图稿','data-v-lock','small cv-text-action')}
          ${button('save','保存修改','data-v-lock','small primary')}
        </div>`;
      get('order')?.addEventListener('apex:reorder', moveElement);
      refreshControls();
    }

    function renderReferences(document, item, documentSelected) {
      const sources = document.sources || [];
      const refs = item.source_ids || [];
      const cellRefs = Object.values(item.cell_source_ids || {}).flat();
      const linked = new Set([...refs, ...cellRefs]);
      const list = documentSelected ? sources : sources.filter(source => linked.has(source.id));
      const previewAllowed = current.hasFolder && !current.conflicts.has(current.active);
      if (!sources.length) return '<p class="cv-meta cv-no-references">图稿暂无材料出处。</p>';
      const source = entry => `<li>
        ${previewAllowed && (entry.verified!==false || entry.bound) ? button('open-source', icon('document') + esc(fileName(entry.path)), `data-v-value="${esc(entry.id)}" title="${esc(entry.path)}"`, 'small cv-source-button')
          : `<strong title="${esc(entry.path)}">${esc(fileName(entry.path))}</strong>`}
        ${entry.locator ? `<span>${esc(entry.locator)}</span>` : ''}
        ${entry.quote ? `<blockquote>${esc(entry.quote)}</blockquote>` : ''}
      </li>`;
      return `<details class="cv-references" ${!documentSelected && list.length ? 'open' : ''}>
        <summary>${documentSelected ? '案卷出处' : '所选元素出处'} · ${list.length} 条</summary>
        ${list.length ? `<ul>${list.map(source).join('')}</ul>` : '<p class="cv-meta">所选元素暂无出处。</p>'}
        ${!documentSelected && target(current).kind !== 'column' ? `<details class="cv-assign-sources"><summary>${target(current).kind === 'row' ? '调整行级出处' : '关联或移除出处'}</summary>
          <div>${sources.map(entry => `<label class="cv-check cv-file"><input type="checkbox" value="${esc(entry.id)}"
            data-v-lock data-v-input="reference" ${refs.includes(entry.id) ? 'checked' : ''}>
            <span>${esc(fileName(entry.path))}${entry.locator ? `<small>${esc(entry.locator)}</small>` : ''}</span></label>`).join('')}</div>
          </details>` : ''}
      </details>`;
    }

    function taskDraft(action) {
      const state = current;
      const diagram = active(state);
      if (action === 'regenerate' || action === 'revise') {
        const revision = action === 'revise';
        const choice = target(state);
        const selected = revision && choice.kind !== 'document' ? '选中对象：' + JSON.stringify(choice) : '';
        return options.caseTask({
          diagramTemplates:[diagram.template_id],
          paths:revision ? [] : (diagram.document.sources || []).map(item=>item.path),
          text:['已选模板：'+state.templates.find(item=>item.id===diagram.template_id).name,revision ? revInstruction(state) : '请根据原图稿及其出处重新制图。',selected].filter(Boolean).join('\n'),
          content:JSON.stringify(diagram.document,null,2), name:'当前图稿.txt'
        });
      }
      const recommending = action === 'recommend';
      const templates = state.templates.filter(item=>recommending || state.marked.has(item.id)).map(item=>item.name);
      const goal = recommending ? '本次先推荐适合的图稿模板并说明理由。可选模板：' : '已选模板：';
      return options.caseTask({paths:[...state.paths],diagramTemplates:recommending ? null : [...state.marked],
        text:[templates.length && goal+templates.join('、'),
        state.instruction.trim()].filter(Boolean).join('\n')});
    }

    function refreshControls() {
      const state = current;
      const diagram = active(state);
      root.querySelectorAll('[data-v-lock]').forEach(element => {
        element.disabled = Boolean(state.busy) || element.hasAttribute('data-v-disabled');
      });
      const setupButton = options.actions.querySelector('[data-v-action="setup"]');
      if (setupButton) setupButton.disabled = Boolean(state.busy);
      const disable = (action,test) => {
        const element = root.querySelector(`[data-v-action="${action}"]`);
        if (element) element.disabled = Boolean(state.busy) || test;
        if (element && options.caseTask && ['recommend','generate','regenerate','revise'].includes(action))
          window.StellaCaseTaskEntry?.(element, () => taskDraft(action));
        return element;
      };
      const scopeBlocked = !state.hasFolder || state.scopeNeedsReview || state.choosingFiles;
      disable('choose-files',state.choosingFiles);
      disable('recommend',scopeBlocked);
      const generateButton = disable('generate',scopeBlocked || !state.marked.size && !state.instruction.trim());
      if (generateButton) generateButton.textContent = state.marked.size ? `生成 ${state.marked.size} 份图稿` : '生成图稿';
      if (!diagram || state.setup) return;
      const conflicted = !state.hasFolder || state.conflicts.has(diagram.id);
      disable('regenerate',conflicted || !state.bindingId);
      disable('undo',state.conflicts.has(diagram.id) || !state.undo.get(diagram.id)?.length);
      disable('revise',conflicted || !revInstruction(state).trim());
      disable('review',conflicted || !state.bindingId);
      disable('svg',!diagram.delivery && (conflicted || !state.bindingId));
      disable('png',!diagram.delivery && (conflicted || !state.bindingId));
      const hasChanges = state.dirty.has(diagram.id);
      disable('save',conflicted || !hasChanges);
      disable('remove-draft',conflicted);
      get('save-state').textContent = hasChanges ?
        state.unbacked ? '有未保存的修改，请在关闭前保存' : '有未保存的修改' : '已保存';
      if (diagram.generated_by) get('save-state').textContent = '由 '+diagram.generated_by+' 生成' +
        (hasChanges ? ' · '+get('save-state').textContent : '');
      get('stage-title').textContent = diagram.document.title;
    }

    function undoSnapshot(state, action) {
      const diagram = active(state);
      const {sources,warnings,...editable} = diagram.document;
      return {
        action, revision:diagram.revision, dirty:state.dirty.has(diagram.id),
        document:{...copy(editable),sources,warnings}, target:state.targets.get(diagram.id),
        presentation:state.presentations.get(diagram.id),
      };
    }

    function pushUndo(state,id,snapshot) {
      let history = state.undo.get(id);
      if (!history) state.undo.set(id,history = []);
      history.push(snapshot);
      if (history.length > undoLimit) history.shift();
    }

    function recordUndo(action,input) {
      if (input && fieldEdit === input) return;
      fieldEdit = input;
      pushUndo(current,current.active,undoSnapshot(current,action));
    }

    function undoEdit() {
      const state = current;
      const diagram = active(state);
      if (state.conflicts.has(diagram.id)) return;
      const history = state.undo.get(diagram.id);
      const previous = history?.pop();
      if (!previous) return;
      if (!history.length) state.undo.delete(diagram.id);
      diagram.document = previous.document;
      if (previous.target) state.targets.set(diagram.id,previous.target);
      else state.targets.delete(diagram.id);
      if (previous.presentation) state.presentations.set(diagram.id,previous.presentation);
      else state.presentations.delete(diagram.id);
      if (previous.revision === diagram.revision && !previous.dirty) {
        state.dirty.delete(diagram.id);
        state.draftBindings.delete(diagram.id);
      } else {
        state.dirty.add(diagram.id);
        state.draftBindings.set(diagram.id,state.bindingId);
      }
      const message = previous.action === 'arrange' ? '已恢复重新排布前的节点位置。'
        : previous.action === 'revise' ? '已恢复调整前的内容，保存后更新图稿。' : '已撤销上一步编辑。';
      updateNotice(state,message);
      stashDrafts(state);
      get('drafts').innerHTML = draftMarkup(state);
      renderCanvas();
      renderInspector();
      (get('undo').disabled ? get('canvas') : get('undo')).focus({preventScroll:true});
    }

    function edited(redrawList = false) {
      const diagram = active(current);
      if (!diagram) return;
      const newlyDirty = !current.dirty.has(diagram.id);
      current.dirty.add(diagram.id);
      if (newlyDirty) current.draftBindings.set(diagram.id,current.bindingId);
      get('inspector').querySelector('[data-v-action="undo"]')?.remove();
      stashDrafts(current);
      if (redrawList || newlyDirty) get('drafts').innerHTML = draftMarkup(current);
      scheduleCanvas();
      refreshControls();
    }

    function updateField(key,value,input) {
      const choice = target(current);
      const item = currentElement(current);
      if (!item) return;
      const layout = active(current).document.layout;
      if (key === 'type' && layout === 'periods' && value === 'event' && item.end_date) {
        updateNotice(current,'请先清空结束日期，再改为日期节点。',true);
        return;
      }
      const cell = key.startsWith('cell-') ? Number(key.slice(5)) : null;
      const defaultEmphasis = layout === 'network' && choice.kind === 'node';
      const currentValue = key === 'emphasis_style' ? (item.emphasis ? item.emphasis_style || 'both' :
        defaultEmphasis && !item.emphasis_override ? 'default' : 'off')
        : cell === null ? item[key] ?? '' : item.cells[cell];
      if (currentValue === value) return;
      if (choice.kind === 'edge' && (key === 'from' && value === item.to || key === 'to' && value === item.from)) {
        updateNotice(current,'连线的起点和终点应为不同节点。',true);
        return;
      }
      const sameArrow = key === 'direction' && ['network','flow'].includes(layout) &&
        (item.direction || 'forward') === (value || 'forward');
      recordUndo('edit',input);
      if (key === 'emphasis_style') {
        item.emphasis = value !== 'off' && value !== 'default';
        if (defaultEmphasis && value !== 'default') item.emphasis_override = true;
        else if (defaultEmphasis) delete item.emphasis_override;
        if (item.emphasis) item.emphasis_style = value;
        else delete item.emphasis_style;
      } else if (cell !== null) item.cells[cell] = value;
      else item[key] = value;
      if (!sameArrow && ['row','node','edge'].includes(choice.kind) && !['emphasis_style','status','kind','type','color','shape','text_align'].includes(key)) {
        item.status = 'manual';
        delete item.reported_status;
        const status = get('inspector').querySelector('[aria-label="事实标注"]');
        if (status) status.firstChild.textContent = statuses.manual;
      }
      if (key === 'status') delete item.reported_status;
      const orderName = get('order')?.querySelector('[aria-current="true"] span');
      if (orderName) orderName.title = orderName.textContent = orderLabel(active(current).document, choice.kind, item);
      updateNotice(current,'');
      edited(key === 'title');
    }

    function chooseTarget(choice,focus = false) {
      current.multi.delete(current.active);
      current.groups.delete(current.active);
      current.targets.set(current.active,choice);
      if (view) window.StellaCaseVisualizationRenderer.setSelected?.(view.svg,canvasTarget(choice));
      renderInspector();
      if (focus) get('inspector').querySelector('input,textarea')?.focus();
    }

    function markSelection(svg, entries) {
      if (!entries.length) return;
      const keys = new Set(entries.map(item => `${item.kind}:${item.id}`));
      svg.querySelectorAll('[data-diagram-kind]').forEach(item => {
        const group = item.dataset.diagramEdgeGroup ? JSON.parse(item.dataset.diagramEdgeGroup) : [];
        const match = keys.has(`${item.dataset.diagramKind}:${item.dataset.diagramId}`) || group.some(id => keys.has(`edge:${id}`));
        item.setAttribute('aria-pressed',String(match));
        item.querySelector('[data-diagram-outline]')?.setAttribute('visibility',match ? 'visible' : 'hidden');
      });
    }

    function selectMany(entries) {
      current.groups.delete(current.active);
      current.multi.set(current.active,entries);
      current.targets.delete(current.active);
      window.StellaCaseVisualizationRenderer.setSelected(view.svg,null);
      markSelection(view.svg,entries);
      renderInspector();
    }

    function chooseGroup(element, focus = false) {
      let ids;
      try { ids = JSON.parse(element.dataset.diagramEdgeGroup); } catch (_) { return false; }
      const edges = active(current).document.edges || [];
      if (!Array.isArray(ids) || ids.length < 2 || ids.some(id => !edges.some(edge => edge.id === id))) return false;
      current.multi.delete(current.active);
      current.groups.set(current.active,ids);
      current.targets.delete(current.active);
      window.StellaCaseVisualizationRenderer.setSelected(view.svg,{kind:'edge',id:ids[0]});
      renderInspector();
      if (focus) get('inspector').querySelector('[data-v-action="group-edge"]')?.focus();
      return true;
    }

    function addElement(kind) {
      const document = active(current).document;
      if ((document[fields[kind]]?.length || 0) >= limits[kind]) return;
      recordUndo('edit');
      const list = document[fields[kind]] ||= [];
      const id = kind + '_' + crypto.getRandomValues(new Uint32Array(2)).join('');
      const nodeIds = document.nodes?.map(node => node.id) || [];
      if (kind === 'node') {
        const label = document.layout === 'timeline' ? '新事件' : document.layout === 'periods' ? '新期间' : '新节点';
        list.push({id,label,status:'manual'});
      }
      if (kind === 'edge') list.push({id,from:nodeIds[0],to:nodeIds[1],label:'',status:'manual'});
      if (kind === 'row') list.push({id,cells:document.columns.map(() => ''),status:'manual'});
      if (kind === 'column') {
        list.push({id,label:'新列'});
        (document.rows || []).forEach(row => row.cells.push(''));
      }
      chooseTarget({kind,id},true);
      edited(true);
    }

    function moveElement({currentTarget, detail: {from, to, row}}) {
      if (current.busy) return;
      const document = active(current).document;
      const choice = target(current);
      const list = document[fields[choice.kind]];
      const move = values => values.splice(to, 0, values.splice(from, 1)[0]);
      recordUndo('edit');
      move(list);
      if (choice.kind === 'column') document.rows.forEach(entry => move(entry.cells));
      const destination = currentTarget.children[to];
      if (from < to) destination.after(row);
      else destination.before(row);
      row.querySelector('.apex-reorder-grip').focus({preventScroll:true});
      row.scrollIntoView({block:'nearest'});
      edited(true);
    }

    function removeElement() {
      const document = active(current).document;
      const choice = target(current);
      const list = document[fields[choice.kind]];
      const index = list.findIndex(item => item.id === choice.id);
      if (index < 0) return;
      const hasEdges = choice.kind === 'node' && document.edges?.some(edge => edge.from === choice.id || edge.to === choice.id);
      const remove = () => {
        recordUndo('edit');
        list.splice(index,1);
        if (hasEdges) document.edges = document.edges.filter(edge => edge.from !== choice.id && edge.to !== choice.id);
        if (choice.kind === 'column') (document.rows || []).forEach(row => row.cells.splice(index,1));
        chooseTarget(diagramTarget);
        edited(true);
      };
      if (hasEdges) confirmAction('删除节点','与该节点相连的线也会一并删除。',remove);
      else remove();
    }

    async function openReview(opener) {
      const state = current;
      let diagram = active(state);
      if (!diagram || !state.bindingId || !state.hasFolder || state.conflicts.has(diagram.id) || get('review')) return;
      if (state.dirty.has(diagram.id)) return updateNotice(state,'请先保存修改，再复核此版图稿。',true);
      const diagramId = diagram.id;
      const binding = state.bindingId;
      const endpoint = base(state) + '/' + encodeURIComponent(diagramId) + '/review';
      const readController = new AbortController();
      const readReview = async () => { await window.StellaCaseTaskResults?.commit(diagram); return request(endpoint,'POST',{revision:diagram.revision,binding_id:binding},readController.signal); };
      const dialog = document.createElement('dialog');
      dialog.className = 'cv-dialog cv-preview cv-review';
      dialog.dataset.vPart = 'review';
      dialog.setAttribute('aria-label','图稿复核');
      dialog.innerHTML = `<header><div><h3>图稿复核</h3><p class="cv-meta">${esc(diagram.document.title)}</p></div>
        <button type="button" class="button small" data-v-review-close autofocus>关闭复核</button></header>
        <p class="cv-meta" data-v-review-notice role="status" aria-live="polite" tabindex="-1">正在检查图稿与原件版本…</p>
        <div class="cv-review-body" data-v-review-body hidden>
          <nav class="cv-review-nav" aria-label="复核项目">
            <div class="cv-actions" role="group" aria-label="筛选复核状态">
              <button type="button" class="button small cv-option" data-v-review-filter="all">全部</button>
              <button type="button" class="button small cv-option" data-v-review-filter="pending">待核对</button>
              <button type="button" class="button small cv-option" data-v-review-filter="confirmed">已对照</button>
            </div>
            <div data-v-review-list class="cv-review-list"></div>
          </nav>
          <section class="cv-review-detail" data-v-review-detail aria-label="当前复核项目"></section>
        </div>
        <footer class="cv-actions">
          <button type="button" class="button small" data-v-review-confirm-all disabled>一键确认已核对</button>
          <button type="button" class="button small" data-v-review-export disabled>带出处导出</button>
        </footer>`;
      root.append(dialog);
      const getReview = name => dialog.querySelector(`[data-v-review-${name}]`);
      const list = getReview('list');
      const detail = getReview('detail');
      const status = getReview('notice');
      let items = [], sources = [], index = -1, filter = 'all', versionToken;
      let expandedRow = null;
      let heading = '', refs = new Set();
      let saving = false, checkingSource = false, changed = false, blocked = false, exportRequested = false, editRequested;
      const visibleReview = () => visible(state) && dialog.open && dialog.isConnected && active(state)?.id === diagramId && state.bindingId === binding;
      const notify = (message, error = false) => {
        status.textContent = message;
        status.classList.toggle('cv-error',error);
      };
      const pendingEdits = () => items[index]?.editable_sources &&
        (heading !== (items[index].heading_type || '') ||
          refs.size !== items[index].source_ids.length || !items[index].source_ids.every(id => refs.has(id)));
      function canLeave() {
        if (saving) return false;
        if (blocked || !pendingEdits()) return true;
        notify('请先保存或还原当前复核设置。',true);
        return false;
      }
      const matches = item => filter === 'all' || (item.state === 'confirmed') === (filter === 'confirmed');
      const reviewRowId = item => ['row','cell'].includes(item?.target.kind) ? item.target.id : null;
      function select(indexToSelect) {
        if (index !== indexToSelect) detail.scrollTop = 0;
        index = indexToSelect;
        expandedRow = reviewRowId(items[index]);
        heading = items[index]?.heading_type || '';
        refs = new Set(items[index]?.source_ids || []);
      }
      function selectVisibleItem() {
        const currentItem = items[index];
        if (currentItem && matches(currentItem)) {
          select(index);
          return;
        }
        const rowId = reviewRowId(currentItem);
        const related = rowId ? items.findIndex(item => reviewRowId(item) === rowId && matches(item)) : -1;
        select(related >= 0 ? related : items.findIndex(matches));
      }
      function reviewTopicIndex(document, row) {
        const renderer = window.StellaCaseVisualizationRenderer;
        const isTopic = (column, position) => (column.label.trim() === '依据' || !renderer.isSourceColumn(column.label)) &&
          renderer.sourceCellText(document,row,position) === null;
        if (document.cell_descriptor_id === null) return -1;
        const descriptor = document.columns.findIndex(column => column.id === document.cell_descriptor_id);
        return descriptor >= 0 && isTopic(document.columns[descriptor],descriptor) ? descriptor :
          document.columns.findIndex(isTopic);
      }
      const sourceIssue = source => [reviewSourceVersions[source.version_state],
        source.ocr || source.vision ? '识读引句，请核对原件' : ''].filter(Boolean).join(' · ');
      function reviewReading(item) {
        const {kind,id,column_id} = item.target;
        const document = diagram.document;
        const rowIndex = kind === 'row' || kind === 'cell' ? document.rows.findIndex(row => row.id === id) : -1;
        const fact = item.fact_status ? `${kind === 'cell' ? '本行事实标注' : '事实标注'} · ${statuses[item.fact_status]}` : '';
        let label = item.label;
        let content = `<p>${esc(item.text)}</p>`;
        if (rowIndex >= 0) {
          const row = document.rows[rowIndex];
          const renderer = window.StellaCaseVisualizationRenderer;
          const fields = document.columns.map((column, index) => ({...column, value:row.cells[index] ?? '', index}))
            .filter(field => field.id === column_id || renderer.sourceCellText(document,row,field.index) === null);
          const topicIndex = reviewTopicIndex(document,row);
          const topic = fields.find(field => field.index === topicIndex);
          const reviewedFields = kind === 'cell' ? fields.filter(field => field.id === column_id) :
            fields.filter(field => field !== topic);
          const pair = field => `<dt>${esc(field.label)}</dt><dd>${field.value.trim() ? esc(field.value) :
            '<span class="cv-meta">未填写</span>'}</dd>`;
          label = `第 ${rowIndex + 1} 行${kind === 'cell' ? ' · 单元格复核' : ''}`;
          content = `${topic && topic.id !== column_id ? `<dl class="cv-review-topic">${pair(topic)}</dl>` : ''}
            ${reviewedFields.length ? `<dl class="cv-review-fields">${reviewedFields.map(field =>
              `<div class="cv-review-field${kind === 'row' && reviewPartyColumn.test(field.label.trim()) ? ' cv-review-party' : ''}">
                ${pair(field)}</div>`).join('')}</dl>` : ''}`;
        }
        return `<div class="cv-review-reading"><div><h4>${esc(label)}</h4><div class="cv-review-state cv-meta">
          <span>${esc(reviewStates[item.state])}</span>${fact ? `<span>${esc(fact)}</span>` : ''}</div></div>${content}</div>`;
      }
      function refreshReviewControls() {
        const item = items[index];
        const title = item?.target.kind === 'title';
        const busy = saving || checkingSource;
        const selectedSources = sources.filter(source => refs.has(source.id));
        const hasUnavailable = selectedSources.some(source => ['changed','missing'].includes(source.version_state));
        const needsVersionCheck = selectedSources.some(source => source.version_recorded === false && source.version_state === 'unchecked');
        const requireSource = !title || heading === 'fact';
        const canConfirm = item && (!title || heading) && (!requireSource || refs.size) && !hasUnavailable && !needsVersionCheck;
        if (getReview('check-help')) getReview('check-help').hidden = !needsVersionCheck;
        if (getReview('save')) getReview('save').disabled = busy || blocked || !pendingEdits();
        if (getReview('restore')) getReview('restore').disabled = busy || blocked || !pendingEdits();
        if (getReview('confirm')) getReview('confirm').disabled = busy || blocked || !canConfirm;
        if (getReview('unconfirm')) getReview('unconfirm').disabled = busy || blocked;
        const eligible = items.filter(item => item.batch_eligible).length;
        const confirmAll = getReview('confirm-all');
        confirmAll.textContent = eligible ? `一键确认已核对（${eligible} 项）` : '一键确认已核对';
        confirmAll.disabled = busy || blocked || !eligible;
        getReview('export').disabled = busy || blocked || !items.length;
        getReview('close').disabled = saving;
        list.inert = busy || blocked;
        for (const choice of dialog.querySelectorAll('[data-v-review-filter],[data-v-review-heading],[data-v-review-ref],[data-v-review-edit],[data-v-review-source]')) {
          choice.disabled = busy || blocked;
        }
      }
      function renderReviewList(focusSelector) {
        const scroll = list.scrollTop;
        for (const button of dialog.querySelectorAll('[data-v-review-filter]')) {
          button.setAttribute('aria-pressed',String(button.dataset.vReviewFilter === filter));
        }
        const doc = diagram.document;
        const columns = new Map(doc.columns.map(column => [column.id,column.label]));
        const rows = new Map(doc.rows.map((row, position) => [row.id,{row,position,members:[]}]));
        const direct = {title:[], node:[], edge:[]};
        const entry = (number, label, child = false) => `<button type="button" class="button small cv-review-item${child ? ' cv-review-child' : ''}"
          data-v-review-item="${number}" aria-current="${number === index}"><strong title="${esc(label)}">${esc(label)}</strong>
          <span class="cv-meta">${esc(reviewStates[items[number].state])}</span></button>`;
        for (const [number,item] of items.entries()) {
          const rowId = reviewRowId(item);
          if (rowId) rows.get(rowId)?.members.push(number);
          else if (matches(item)) direct[item.target.kind]?.push(entry(number,item.label));
        }
        const rowGroups = [];
        for (const {row,position,members} of rows.values()) {
          const matchesFilter = members.filter(number => matches(items[number]));
          if (!matchesFilter.length) continue;
          const open = expandedRow === row.id;
          const ownSelection = reviewRowId(items[index]) === row.id;
          const pending = members.filter(number => items[number].state !== 'confirmed').length;
          const progress = !pending ? '全部已对照' : filter === 'confirmed' ? `${matchesFilter.length} 已对照` : `${pending} 待核`;
          const topic = row.cells[reviewTopicIndex(doc,row)]?.trim() || '';
          const groupId = `cv-review-row-${row.id}`;
          rowGroups.push(`<div class="cv-review-group${ownSelection ? ' is-current' : ''}">
            <button type="button" class="button small cv-review-group-toggle" data-v-review-group="${esc(row.id)}"
              aria-expanded="${open}" aria-controls="${esc(groupId)}">
              <span class="cv-review-group-meta"><span>第 ${position + 1} 行</span>
                <span class="cv-review-progress">${progress}</span></span>
              ${topic ? `<strong class="cv-review-group-topic" title="${esc(topic)}">${esc(topic)}</strong>` : ''}
              <span class="cv-review-chevron" aria-hidden="true"></span></button>
            <div class="cv-review-children" id="${esc(groupId)}"${open ? '' : ' hidden'}>${open ? matchesFilter.map(number => {
              const target = items[number].target;
              return entry(number,target.kind === 'row' ? '整行复核' : columns.get(target.column_id) || items[number].label,true);
            }).join('') : ''}</div></div>`);
        }
        const section = (label, entries) => entries.length ? `<div class="cv-review-section"><h5>${label}</h5>${entries.join('')}</div>` : '';
        const groupsLabel = diagram.template_id === 'issues-positions' ? '争点' : '表格各行';
        list.innerHTML = direct.title.join('') + section(groupsLabel,rowGroups) + section('节点',direct.node) + section('连线',direct.edge) ||
          '<p class="cv-meta">没有符合筛选的项目。</p>';
        list.scrollTop = scroll;
        const anchor = focusSelector ? list.querySelector(focusSelector) :
          list.querySelector('[aria-current="true"],.cv-review-group.is-current > [aria-expanded="false"]');
        if (focusSelector) anchor?.focus({preventScroll:true});
        if (anchor) {
          const view = list.getBoundingClientRect();
          const item = anchor.getBoundingClientRect();
          if (item.top < view.top) list.scrollTop += item.top - view.top;
          else if (item.bottom > view.bottom) list.scrollTop += item.bottom - view.bottom;
        }
      }
      function renderItems(focusSelector) {
        renderReviewList(focusSelector);
        const item = items[index];
        if (!item) {
          detail.innerHTML = '';
          refreshReviewControls();
          return;
        }
        const isTitle = item.target.kind === 'title';
        const sourceButton = source => `<button type="button" class="button small cv-text-action" data-v-review-source="${esc(source.id)}">查看原文</button>`;
        const selectedSources = sources.filter(source => item.source_ids.includes(source.id));
        detail.innerHTML = `${reviewReading(item)}
          ${item.warnings?.length ? `<ul class="cv-review-warnings">${item.warnings.map(warning => `<li>${esc(warning)}</li>`).join('')}</ul>` : ''}
          ${isTitle ? `<div class="cv-actions" role="group" aria-label="标题用途">${Object.entries(headingTypes).map(([value,label]) =>
            `<button type="button" class="button small cv-option" data-v-review-heading="${value}" aria-pressed="${heading === value}">${label}</button>`).join('')}</div>` : ''}
          ${selectedSources.length ? `<div class="cv-review-linked"><h5 id="cv-review-linked-label">已关联出处</h5>
            <ul class="cv-review-citations" aria-labelledby="cv-review-linked-label">${selectedSources.map(source =>
            `<li><span><strong>${esc(source.name)}</strong><small>${esc([source.locator,sourceIssue(source)].filter(Boolean).join(' · '))}</small></span>
              ${sourceButton(source)}</li>`).join('')}</ul></div>` : ''}
          ${item.editable_sources && sources.length ? `<details class="cv-review-source-chooser" ${!selectedSources.length ? 'open' : ''}>
            <summary>关联图稿中的出处</summary><ul class="cv-review-citations">${sources.map(source =>
              `<li><label class="cv-check"><input type="checkbox" data-v-review-ref value="${esc(source.id)}" ${refs.has(source.id) ? 'checked' : ''}>
              <span><strong>${esc(source.name)}</strong><small>${esc([source.locator,sourceIssue(source)].filter(Boolean).join(' · '))}</small></span></label>
              ${sourceButton(source)}</li>`).join('')}</ul></details>` : ''}
          <p class="cv-meta" data-v-review-check-help hidden>所选旧稿出处需先保存关联并核对原件，再确认此项复核。</p>
          <div class="cv-actions cv-review-actions">
            <button type="button" class="button small cv-text-action" data-v-review-edit>前往编辑</button>
            ${item.editable_sources ? `<button type="button" class="button small" data-v-review-restore>还原设置</button>
              <button type="button" class="button small" data-v-review-save>保存复核设置</button>` : ''}
            ${item.state === 'confirmed' ? '<button type="button" class="button small" data-v-review-unconfirm>撤回复核</button>' : ''}
            <button type="button" class="button small primary" data-v-review-confirm>确认已对照原文</button>
          </div>`;
        refreshReviewControls();
      }
      function showReviewError(error) {
        if (error.revisionConflict) {
          state.conflicts.add(diagramId);
          blocked = true;
        }
        if (visibleReview() && error.name !== 'AbortError') notify(error.message,true);
      }
      async function openReviewSource(id, button) {
        checkingSource = true;
        refreshReviewControls();
        try {
          const latest = await readReview();
          if (!visibleReview()) return;
          const source = latest.sources.find(item => item.id === id);
          if (source) void openSource(id,button,source);
        } catch (error) {
          showReviewError(error);
        } finally {
          checkingSource = false;
          if (visibleReview()) refreshReviewControls();
        }
      }
      async function saveReview(confirm, all = false) {
        const item = items[index];
        if ((!item && !all) || saving || blocked) return;
        const revision = diagram.revision;
        const updates = !all && item.editable_sources && confirm !== false ? {source_ids:[...refs],
          ...(item.target.kind === 'title' ? {heading_type:heading} : {})} : {};
        if (confirm === true) updates.source_checks = Object.fromEntries(sources
          .filter(source => refs.has(source.id) && source.check_token).map(source => [source.id,source.check_token]));
        saving = true;
        notify('正在保存复核…');
        refreshReviewControls();
        try {
          const mutation = all ? {confirm_all:true,version_token:versionToken} : {target:item.target,...updates,
            ...(confirm === undefined ? {} : {confirmed:confirm})};
          const result = await request(endpoint,'PUT',{revision,binding_id:binding,...mutation});
          const local = state.diagrams.find(item => item.id === diagramId);
          const unchanged = local?.revision === revision && state.bindingId === binding && !state.dirty.has(diagramId);
          if (unchanged) {
            replaceDiagram(state,result.diagram);
            state.undo.delete(diagramId);
            changed = true;
          }
          if (!visibleReview()) return;
          if (!unchanged) {
            blocked = true;
            notify('当前图稿已改变，请关闭复核后重新读取。',true);
            return;
          }
          diagram = result.diagram;
          items = result.items;
          sources = result.sources;
          versionToken = result.version_token;
          selectVisibleItem();
          if (all) {
            const remaining = items.filter(item => item.state !== 'confirmed').length;
            notify(`已记录 ${result.confirmed_count} 项为本版已对照。${remaining ? `还有 ${remaining} 项待单独核对。` : ''}`);
          } else notify(confirm === true ? '已记录本版复核。' : confirm === false ? '已撤回本版复核。' : '复核设置已保存。');
          renderItems();
          status.focus({preventScroll:true});
        } catch (error) {
          showReviewError(error);
        } finally {
          saving = false;
          if (visibleReview()) refreshReviewControls();
        }
      }
      dialog.addEventListener('click', event => {
        const button = event.target.closest('button');
        if (!button || button.disabled) return;
        const action = button.dataset;
        if ('vReviewClose' in action && canLeave()) dialog.close();
        if ('vReviewEdit' in action && canLeave()) {
          const choice = items[index].target;
          editRequested = choice.kind === 'title' ? diagramTarget : {kind:choice.kind === 'cell' ? 'row' : choice.kind,id:choice.id};
          dialog.close();
        }
        if ('vReviewExport' in action && canLeave()) {
          exportRequested = true;
          dialog.close();
        }
        if ('vReviewSource' in action) void openReviewSource(action.vReviewSource,button);
        if ('vReviewRestore' in action) { select(index); renderItems(); notify('已还原设置。'); }
        if ('vReviewSave' in action) void saveReview();
        if ('vReviewConfirm' in action) void saveReview(true);
        if ('vReviewConfirmAll' in action && canLeave()) void saveReview(undefined,true);
        if ('vReviewUnconfirm' in action) void saveReview(false);
        if ('vReviewHeading' in action) {
          heading = action.vReviewHeading;
          for (const choice of dialog.querySelectorAll('[data-v-review-heading]')) {
            choice.setAttribute('aria-pressed',String(choice === button));
          }
          refreshReviewControls();
        }
        if ('vReviewFilter' in action && filter !== action.vReviewFilter && canLeave()) {
          filter = action.vReviewFilter;
          selectVisibleItem();
          renderItems();
        }
        if ('vReviewGroup' in action) {
          const rowId = action.vReviewGroup;
          const focus = `[data-v-review-group="${CSS.escape(rowId)}"]`;
          if (expandedRow === rowId || reviewRowId(items[index]) === rowId) {
            expandedRow = expandedRow === rowId ? null : rowId;
            renderReviewList(focus);
          } else if (canLeave()) {
            select(items.findIndex(item => reviewRowId(item) === rowId && matches(item)));
            renderItems(focus);
          }
        }
        if ('vReviewItem' in action && Number(action.vReviewItem) !== index && canLeave()) {
          select(Number(action.vReviewItem));
          renderItems('[aria-current="true"]');
        }
      });
      dialog.addEventListener('change', event => {
        const input = event.target;
        if (!input.hasAttribute('data-v-review-ref')) return;
        if (input.checked && refs.size >= 8) {
          input.checked = false;
          return notify('最多可关联八条出处。',true);
        }
        if (input.checked) refs.add(input.value);
        else refs.delete(input.value);
        refreshReviewControls();
      });
      dialog.addEventListener('cancel',event => { if (!canLeave()) event.preventDefault(); });
      dialog.addEventListener('close',() => {
        readController.abort();
        dialog.remove();
        if (!visible(state) || active(state)?.id !== diagramId) return;
        if (changed || blocked) render();
        const control = opener.isConnected ? opener : root.querySelector('[data-v-action="review"]');
        if (exportRequested) void openCitationExport(state,control);
        else if (editRequested) chooseTarget(editRequested,true);
        else control?.focus({preventScroll:true});
      },{once:true});
      dialog.showModal();
      try {
        const result = await readReview();
        if (!visibleReview()) return;
        items = result.items;
        sources = result.sources;
        versionToken = result.version_token;
        const choice = target(state);
        const selected = items.findIndex(item => choice.kind === 'document' ? item.target.kind === 'title' :
          item.target.kind === choice.kind && item.target.id === choice.id);
        select(selected === -1 && items.length ? 0 : selected);
        notify('对照原文后，可以逐项确认，或一次确认当前图稿中可核对的项目。');
        getReview('body').hidden = false;
        renderItems();
      } catch (error) {
        showReviewError(error);
      }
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

    async function openSource(id,opener,reviewSource) {
      const state = current;
      const source = active(state)?.document.sources?.find(item => item.id === id);
      if (!source || source.verified===false && !source.bound) return;
      let path = reviewSource?.preview_path || source.path;
      const diagram = active(state);
      const recordedAt = Date.parse(diagram.source_times?.[id] || diagram.updated_at);
      const versionState = reviewSource?.version_state;
      if (options.openSource) return options.openSource(path,source.locator);
      const dialog = get('dialog');
      if (!dialog || dialog.open) return;
      dialog.setAttribute('aria-label','案卷原文');
      dialog.classList.add('cv-preview');
      dialog.innerHTML = `<header><div><h3>${esc(fileName(path))}</h3><p class="cv-meta">${esc(source.locator || path)}</p></div>
        <button class="button small" type="button" data-cv-cancel autofocus aria-label="关闭原文">关闭</button></header>
        ${source.quote ? `<blockquote>${esc(source.quote)}</blockquote>` : ''}
        <p class="cv-source-changed" role="status" ${versionState === 'changed' ? '' : 'hidden'}>原文件在记录引句后发生修改。上方保留当时的引句，请重新核对原文及位置。</p>
        ${!source.version ? '<p class="cv-meta">这条引句未记录文件版本。下方显示当前案卷里的原件。</p>' : ''}
        <p class="cv-meta cv-source-location" role="status"></p>
        <div class="cv-preview-body" role="status">正在读取原文…</div>`;
      const body = dialog.querySelector('.cv-preview-body');
      const locationNote = dialog.querySelector('.cv-source-location');
      const controller = new AbortController();
      let sourceImageUrl;
      const activePreview = () => visible(state) && dialog.open && body.isConnected;
      const needsReview = source.vision || source.ocr;
      const hasQuote = source.quote && source.quote.length >= 4;
      const pageMatch = String(source.locator || '').match(/(?:第\s*)?(\d+)\s*页|\bpage\s*(\d+)/i);
      const requestedPage = Number(pageMatch?.[1] || pageMatch?.[2] || 1);
      const sourceEndpoint = `/api/case-manager/cases/${state.caseId}/local-files`;
      async function locatePdf() {
        const response = await fetch(`${sourceEndpoint}/citation-page`, {
          method:'POST', headers:{'Content-Type':'application/json'}, signal:controller.signal,
          body:JSON.stringify({path,page:requestedPage,quote:source.quote}),
        });
        if (!response.ok) throw new Error('原件定位未能完成');
        const status = response.headers.get('X-Stella-Citation-Status');
        const foundPage = Number(response.headers.get('X-Stella-Citation-Page')) || requestedPage;
        const location = response.headers.get('X-Stella-Citation-Y');
        const focus = location === null ? NaN : Number(location);
        if (!['exact_text','local_ocr','partial_text','partial_ocr'].includes(status) || !Number.isFinite(focus)) {
          void response.body?.cancel().catch(() => {});
          return {status,foundPage};
        }
        return {status,foundPage,focus,blob:await response.blob()};
      }
      function displayText(blocks, truncated = false) {
        const quote = String(source.quote || '');
        const matches = [];
        if (quote) blocks.forEach((block,index) => {
          let offset = block.text.indexOf(quote);
          while (offset !== -1 && matches.length < 2) {
            matches.push({index,offset});
            offset = block.text.indexOf(quote,offset + 1);
          }
        });
        const match = matches.length === 1 ? matches[0] : null;
        const pre = document.createElement('pre');
        let highlight;
        blocks.forEach((block,index) => {
          if (index) pre.append(document.createTextNode('\n\n'));
          if (block.location) {
            const label = document.createElement('strong');
            label.textContent = `${block.location}\n`;
            pre.append(label);
          }
          if (match?.index === index) {
            pre.append(document.createTextNode(block.text.slice(0,match.offset)));
            highlight = document.createElement('mark');
            highlight.textContent = quote;
            pre.append(highlight, document.createTextNode(block.text.slice(match.offset + quote.length)));
          } else pre.append(document.createTextNode(block.text));
        });
        body.replaceChildren(pre);
        if (match) {
          const where = blocks[match.index].location;
          locationNote.textContent = (where ? `已定位到${where}。` : '已在当前文字中定位引句。') +
            (needsReview ? '引句由模型或 OCR 识读，请对照原件核对。' : '请结合上下文核对。');
          requestAnimationFrame(() => { if (activePreview()) highlight.scrollIntoView({block:'center'}); });
        } else {
          locationNote.textContent = matches.length > 1 ? '引句在当前文字中出现多次，请结合原文核对具体位置。' :
            '未能在当前文字中精确定位引句，请查找原文核对。' + (truncated ? '当前预览未包含全部内容。' : '');
        }
      }
      dialog.querySelector('[data-cv-cancel]').onclick = () => dialog.close();
      const closePreview = () => {
        if (dialog.open && body.isConnected) return;
        controller.abort();
        if (sourceImageUrl) URL.revokeObjectURL(sourceImageUrl);
        dialog.removeEventListener('close',closePreview);
        if (dialog.open || !body.isConnected) return;
        dialog.classList.remove('cv-preview');
        dialog.replaceChildren();
        opener?.focus({preventScroll:true});
      };
      dialog.addEventListener('close',closePreview);
      dialog.showModal();
      if (versionState === 'missing') {
        body.textContent = '原件缺失或不可读取。请核对上方保留的引句。';
        return;
      }
      try {
        if (Number.isFinite(recordedAt) && recordedAt > 0) {
          const currentSource = await request(sourceEndpoint + '/citation-location', 'POST',
            {path:source.path, recorded_at_ms:recordedAt}, controller.signal);
          if (!activePreview()) return;
          if (!currentSource.current_path) throw new Error('无法核对图稿引文原件的位置');
          path = currentSource.current_path;
          dialog.querySelector('h3').textContent = fileName(path);
        }
        const earlyLocation = hasQuote && /\.pdf$/i.test(path) ? locatePdf().catch(() => null) : null;
        let result;
        if (/\.docx$/i.test(path)) {
          try {
            result = await request(`/api/case-manager/cases/${state.caseId}/local-files/citation-preview`,
              'POST',{path},controller.signal);
          } catch (error) {
            if (error.name === 'AbortError' || !activePreview()) return;
          }
        }
        if (!result?.blocks) result = await request(`/api/case-manager/cases/${state.caseId}/local-files/preview`,
          'POST',{path},controller.signal);
        if (!activePreview()) return;
        if (source.version && typeof result.size === 'number' && typeof result.modified_at === 'string') {
          const version = source.version;
          const timeMatches = version.modified_ns && result.modified_ns ? version.modified_ns === result.modified_ns :
            version.modified_at === result.modified_at;
          dialog.querySelector('.cv-source-changed').hidden = versionState !== 'changed' && version.size === result.size && timeMatches;
        }
        body.removeAttribute('role');
        if (result.kind === 'docx' && Array.isArray(result.blocks)) {
          displayText(result.blocks,result.truncated);
          return;
        }
        if (/\.docx$/i.test(path)) {
          locationNote.textContent = '无法定位 Word 引句，请在下方预览或原件中核对。';
        }
        if (result.preview_kind === 'pdf' && hasQuote) {
          locationNote.textContent = '正在定位原件中的引句…';
          const showOriginal = () => {
            if (!activePreview() || body.querySelector('iframe')) return;
            const original = document.createElement('iframe');
            original.title = `预览 ${result.name}`;
            original.referrerPolicy = 'no-referrer';
            original.src = result.url + '#page=' + requestedPage;
            body.replaceChildren(original);
          };
          // Give an already located page a brief head start over loading the full PDF.
          const originalTimer = setTimeout(showOriginal, 160);
          try {
            const location = await (earlyLocation || locatePdf());
            if (!activePreview()) return;
            if (!location) throw new Error('原件定位未能完成');
            const {status,foundPage,focus,blob} = location;
            const messages = {
              exact_text:`已在第 ${foundPage} 页定位引句。`,
              local_ocr:`已通过本机识别在第 ${foundPage} 页定位，请对照原件核对。`,
              partial_text:`已在第 ${foundPage} 页定位部分引句，请对照原件核对。`,
              partial_ocr:`已通过本机识别在第 ${foundPage} 页定位部分引句，请对照原件核对。`,
              ambiguous:'找到多处相似内容，请在原件中核对。',
              not_found:'未能定位引句，请在原件中核对。',
              unavailable:'本机识别不可用，请在原件中核对。',
              scan_limit:'本次未完成跨页定位，请在原件中核对。',
            };
            if (!blob) {
              showOriginal();
              locationNote.textContent = messages[status] || '请在原件中核对引句。';
              return;
            }
            sourceImageUrl = URL.createObjectURL(blob);
            const scroller = document.createElement('div');
            scroller.className = 'cv-citation-page';
            const image = document.createElement('img');
            image.alt = `原件第 ${foundPage} 页`;
            image.src = sourceImageUrl;
            await image.decode();
            if (!activePreview()) return;
            const link = document.createElement('a');
            link.className = 'button small';
            link.href = result.url + '#page=' + foundPage;
            link.target = '_blank';
            link.rel = 'noopener';
            link.textContent = '打开完整原件';
            scroller.append(image);
            body.replaceChildren(link,scroller);
            scroller.scrollTop = Math.max(0, image.offsetHeight * focus - scroller.clientHeight / 2);
            locationNote.textContent = messages[status];
            return;
          } catch (error) {
            if (error.name === 'AbortError' || !activePreview()) return;
            showOriginal();
            locationNote.textContent = '原件自动定位暂不可用，请手动核对。';
            return;
          } finally {
            clearTimeout(originalTimer);
          }
        }
        if (['pdf','html_url','html'].includes(result.preview_kind)) {
          const frame = document.createElement('iframe');
          frame.title = `预览 ${result.name}`;
          frame.referrerPolicy = 'no-referrer';
          if (result.preview_kind === 'html') {
            frame.setAttribute('sandbox','');
            frame.srcdoc = result.content;
          } else {
            frame.src = result.url + (result.preview_kind === 'pdf' && pageMatch ? '#page=' + requestedPage : '');
            if (result.preview_kind === 'pdf') locationNote.textContent = pageMatch ?
              `已打开第 ${requestedPage} 页，请在原页核对引句${needsReview ? '（该引句来自视觉识读或 OCR）' : ''}。` :
              '未取得可确认的原件页码，请在原件中查找引句。';
            if (result.preview_kind === 'html_url') frame.setAttribute('sandbox','');
          }
          body.replaceChildren(frame);
        } else if (['image','thumbnail'].includes(result.preview_kind)) {
          locationNote.textContent = '请对照图片原件核对引句。';
          const image = document.createElement('img');
          image.alt = result.name;
          image.src = result.url || result.data_url;
          body.replaceChildren(image);
        } else if (result.preview_kind === 'text') {
          displayText([{text:result.content}],result.truncated);
        } else {
          body.innerHTML = `<p>当前环境无法内嵌预览此文件。请在案件文件中打开原件。</p>`;
        }
      } catch (error) {
        if (error.name !== 'AbortError' && activePreview()) body.textContent = error.message;
      }
    }

    async function downloadDiagram(state, diagram, format, renderOptions, allowed = () => true) {
      const renderer = window.StellaCaseVisualizationRenderer;
      const query = new URLSearchParams({format,revision:diagram.revision,binding_id:state.bindingId,
        citations:Boolean(renderOptions.citationIndex)});
      if (diagram.delivery) await window.StellaCaseTaskResults.commit(diagram);
      const urlPath = `${base(state)}/${encodeURIComponent(diagram.id)}/export?${query}`;
      const save = blob => allowed() ? request(urlPath,'POST',blob) : null;
      return save(await renderer.exportBlob(diagram.document,format,renderOptions));
    }

    async function exportDiagram(format) {
      const state = current;
      const diagram = active(state);
      if (!diagram || !view) return;
      if (state.dirty.has(diagram.id)) return updateNotice(state,'请先保存当前修改，再导出图稿。',true);
      const renderOptions = {presentation:view.presentation || presentation(state),showUncertain:state.showUncertain};
      await run(state, `正在导出 ${format.toUpperCase()}…`, async () => {
        if (diagram.delivery && !state.hasFolder) {
          const blob=await window.StellaCaseVisualizationRenderer.exportBlob(diagram.document,format,renderOptions);
          const link=document.createElement('a');
          link.href=URL.createObjectURL(blob);
          link.download=diagram.document.title+'.'+format;
          link.click();
          setTimeout(()=>URL.revokeObjectURL(link.href),60000);
          return;
        }
        const file = await downloadDiagram(state,diagram,format,renderOptions);
        updateNotice(state,exportNotice(file));
      },diagram.id);
    }

    function exportNotice(file) {
      return `已保存至案卷 · ${file.path}${file.warning ? `。${file.warning}` : ''}`;
    }

    async function openCitationExport(state, opener) {
      const diagram = active(state);
      if (!visible(state) || !diagram || !view || !state.hasFolder || !state.bindingId || state.conflicts.has(diagram.id)) return;
      if (state.dirty.has(diagram.id)) {
        updateNotice(state,'请先保存图稿，再预览带出处的版本。',true);
        return;
      }
      if (get('citation-export')) return;
      const renderOptions = {presentation:view.presentation || presentation(state),showUncertain:state.showUncertain};
      const bindingId = state.bindingId;
      const controller = new AbortController();
      if (diagram.delivery) await window.StellaCaseTaskResults.commit(diagram);
      const endpoint = base(state) + '/' + encodeURIComponent(diagram.id) + '/review';
      const fetchReview = () => request(endpoint,'POST',{revision:diagram.revision,binding_id:bindingId},controller.signal);
      const names = new Map();
      const dialog = document.createElement('dialog');
      dialog.className = 'cv-dialog cv-preview cv-citation-export';
      dialog.dataset.vPart = 'citation-export';
      dialog.setAttribute('aria-label','带出处导出');
      dialog.innerHTML = `<header><h3>带出处导出</h3>
        <button type="button" class="button small" data-cv-export-close autofocus>关闭</button></header>
        <p class="cv-meta">填写要随图导出的材料显示名或证据编号。留空的材料仅在复核区显示。</p>
        <p class="cv-meta" data-cv-export-status role="status" aria-live="polite">正在检查图稿与文件版本…</p>
        <details class="cv-export-names" open><summary>材料显示名</summary><div data-cv-export-names></div></details>
        <div class="cv-export-paper" data-cv-export-preview role="region" aria-label="带出处图稿预览" tabindex="0"></div>
        <div class="cv-actions">
          <button type="button" class="button small" data-cv-export-format="svg" disabled>导出带出处 SVG</button>
          <button type="button" class="button small primary" data-cv-export-format="png" disabled>导出带出处 PNG</button>
        </div>`;
      root.append(dialog);
      const notice = dialog.querySelector('[data-cv-export-status]');
      const list = dialog.querySelector('[data-cv-export-names]');
      const preview = dialog.querySelector('[data-cv-export-preview]');
      const controls = [...dialog.querySelectorAll('[data-cv-export-format]')];
      const isCurrent = () => visible(state) && dialog.isConnected && dialog.open && state.bindingId === bindingId &&
        active(state)?.id === diagram.id && active(state)?.revision === diagram.revision && !state.dirty.has(diagram.id) &&
        !state.conflicts.has(diagram.id);
      let result;
      let citationIndex;
      let exporting = false;
      const displayStatus = (message, error = false) => {
        notice.textContent = message;
        notice.classList.toggle('cv-error',error);
      };
      const reportError = error => {
        if (!isCurrent() || error.name === 'AbortError') return;
        if (error.revisionConflict) state.conflicts.add(diagram.id);
        displayStatus(error.message,true);
      };
      const refreshPreview = () => {
        citationIndex = citationExportIndex(result,names,diagram.document);
        const svg = window.StellaCaseVisualizationRenderer.render(diagram.document,{
          ...renderOptions, interactive:false, citationIndex,
        }).svg;
        preview.replaceChildren(svg);
        for (const control of controls) control.disabled = exporting || !citationIndex.sources.length;
      };
      const updateVersions = () => {
        const warnings = new Map();
        for (const source of result.sources) {
          const warning = sourceVersionWarnings[source.version_state];
          if (!warning) continue;
          const key = materialKey(source);
          if (!warnings.has(key)) warnings.set(key,new Set());
          warnings.get(key).add(warning);
        }
        for (const item of list.querySelectorAll('[data-cv-export-version]')) {
          item.textContent = [...(warnings.get(item.dataset.cvExportVersion) || [])].join(' · ');
        }
      };
      const updateName = input => {
        const value = input.value.trim();
        const invalid = /[\\/\u0000-\u001f]|^file:|^[a-z]:/i.test(value);
        input.setAttribute('aria-invalid',String(invalid));
        names.set(input.dataset.cvExportName,invalid ? '' : value);
        refreshPreview();
        if (invalid) displayStatus('请填写材料名称或证据编号。文件路径不随图导出。',true);
        else displayStatus(citationIndex.pending ? '图稿包含待核内容，可在预览下方检查出处索引。' : '');
      };
      dialog.querySelector('[data-cv-export-close]').onclick = () => dialog.close();
      dialog.addEventListener('close',() => {
        controller.abort();
        dialog.remove();
        if (!visible(state) || state.setup || active(state)?.id !== diagram.id) return;
        if (state.conflicts.has(diagram.id)) {
          renderInspector();
          root.querySelector('[data-v-action="reload-draft"]')?.focus({preventScroll:true});
        } else opener?.focus({preventScroll:true});
      },{once:true});
      const editName = event => {
        if (!event.isComposing && event.target.matches('[data-cv-export-name]') && !exporting && isCurrent()) updateName(event.target);
      };
      list.addEventListener('input',editName);
      list.addEventListener('compositionend',editName);
      list.addEventListener('click',event => {
        const button = event.target.closest('[data-cv-export-use-name]');
        if (!button || exporting || !isCurrent()) return;
        const input = button.parentElement.querySelector('[data-cv-export-name]');
        const source = result.sources.find(item => materialKey(item) === input.dataset.cvExportName);
        input.value = source.name.slice(0,100);
        updateName(input);
      });
      for (const control of controls) control.onclick = async () => {
        if (exporting || !isCurrent()) return;
        exporting = true;
        controls.forEach(item => { item.disabled = true; });
        list.inert = true;
        displayStatus('正在重新检查文件版本…');
        try {
          const fresh = await fetchReview();
          if (!isCurrent()) return;
          const updated = citationExportIndex(fresh,names,diagram.document);
          const versionsChanged = fresh.version_token !== result.version_token;
          result = fresh;
          updateVersions();
          if (versionsChanged || JSON.stringify(updated) !== JSON.stringify(citationIndex)) {
            refreshPreview();
            displayStatus('核对结果有变化，请查看更新后的预览，再选择导出。',true);
            return;
          }
          const file = await downloadDiagram(state,diagram,control.dataset.cvExportFormat,{...renderOptions,citationIndex},isCurrent);
          if (file && isCurrent()) displayStatus(exportNotice(file));
        } catch (error) {
          reportError(error);
        } finally {
          exporting = false;
          list.inert = false;
          if (isCurrent()) controls.forEach(item => { item.disabled = !citationIndex?.sources.length; });
        }
      };
      dialog.showModal();
      try {
        result = await fetchReview();
        if (!isCurrent()) return;
        const ids = new Set(result.items.flatMap(item => item.source_ids));
        const files = new Map(result.sources.filter(item => ids.has(item.id)).map(source => [materialKey(source),source]));
        list.innerHTML = [...files].map(([key,source]) => `
          <div class="cv-export-source">
            <label for="cv-export-name-${esc(key)}"><strong>${esc(source.name)}</strong>
              <span class="cv-meta" data-cv-export-version="${esc(key)}"></span>
            </label>
            <div><input type="text" id="cv-export-name-${esc(key)}" data-cv-export-name="${esc(key)}"
              maxlength="100" placeholder="例如 证据一">
              <button type="button" class="button small" data-cv-export-use-name>采用文件名</button></div>
          </div>`).join('') || '<p class="cv-meta">这份图稿尚未关联可带入索引的出处。</p>';
        updateVersions();
        refreshPreview();
        displayStatus(ids.size ? '请确认至少一项材料显示名，再导出。' : '');
      } catch (error) {
        reportError(error);
      }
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
      current.zoom = 'reading';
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
      if (suppressClick) { suppressClick = false; return; }
      const citation = event.target.closest('[data-diagram-source]');
      if (citation && citation.closest('[data-v-part="canvas"]') && !current.busy) {
        if (!current.hasFolder || current.conflicts.has(current.active)) return updateNotice(current,'当前案卷无法核对，请先检查文件夹或重新读取图稿。',true);
        void openSource(citation.dataset.diagramSource,citation);
        return;
      }
      const selector = event.target.closest('[data-diagram-kind]');
      if (selector && !current.busy) {
        if (selector.closest('[data-v-part="canvas"]')) {
          if (!selector.hasAttribute('data-diagram-edge-group') || !chooseGroup(selector)) {
            chooseTarget({kind:selector.dataset.diagramKind,id:selector.dataset.diagramId});
          }
        }
        return;
      }
      const control = event.target.closest('[data-v-action]');
      const action = control?.dataset.vAction;
      if (!control || control.disabled || (current.busy && !['fullscreen','zoom','presentation','uncertain'].includes(action))) return;
      const id = control.dataset.vValue;
      const state = current;
      const item = currentElement(state);
      switch (action) {
        case 'refresh':
        case 'refresh-files': void refresh(); break;
        case 'choose-files': void chooseFiles(control); break;
        case 'recommend': void recommend(); break;
        case 'generate': void generate(); break;
        case 'regenerate': void regenerate(); break;
        case 'save': void save(); break;
        case 'review': void openReview(control); break;
        case 'revise': void revise(); break;
        case 'remove-draft': removeDiagram(); break;
        case 'reload-draft':
          confirmAction('重新读取图稿','重新读取会丢弃本窗口对这份图稿的未保存修改。',() => refresh(state.active),'重新读取');
          break;
        case 'bind': void bindFolder(); break;
        case 'setup':
          if (!state.setup) exitFullscreen(false);
          state.setup = !state.setup;
          render();
          options.actions.querySelector('[data-v-action="setup"]')?.focus({preventScroll:true});
          break;
        case 'draft': draft(id); break;
        case 'select-type': {
          const document = active(state).document;
          const entries = document.nodes.filter(node => window.StellaCaseVisualizationRenderer.nodeType(node,'network') === id)
            .map(node => ({kind:'node',id:node.id}));
          control.closest('details').open = false;
          selectMany(entries);
          if (!entries.length) updateNotice(state,'该类别没有元素。');
          break;
        }
        case 'clear-selection': selectMany([]); break;
        case 'clear-group': chooseTarget(diagramTarget,true); break;
        case 'group-edge': chooseTarget({kind:'edge',id},true); break;
        case 'box-mode':
          state.boxMode = !state.boxMode;
          if (state.boxMode && view?.presentation === 'relations') {
            state.presentations.set(state.active,'connections');
            renderCanvas();
          }
          control.textContent = state.boxMode ? '退出框选' : '框选模式';
          control.setAttribute('aria-pressed',String(state.boxMode));
          get('canvas').classList.toggle('cv-box-mode',state.boxMode);
          get('stage-help').textContent = state.boxMode ? '框选模式：拖动画框选择节点和连线；再次点击按钮退出。' : '可拖动节点调整位置，也可按住鼠标右键拖动框选。';
          break;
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
        case 'uncertain':
          state.showUncertain = !state.showUncertain;
          renderCanvas();
          break;
        case 'zoom':
          state.zoom = state.zoom === 'overview' ? 'reading' : 'overview';
          if (view) {
            const canvas = get('canvas');
            applyCanvasZoom(canvas,view.svg);
            canvas.scrollTo(0,0);
          }
          break;
        case 'fullscreen': void toggleFullscreen(); break;
        case 'svg': void exportDiagram('svg'); break;
        case 'png': void exportDiagram('png'); break;
        case 'open-source': void openSource(id,control); break;
        case 'select-document': chooseTarget(diagramTarget,true); break;
        case 'add': addElement(id); break;
        case 'remove-element': removeElement(); break;
        case 'field-choice': {
          const label = control.closest('.cv-dropdown').querySelector('summary').getAttribute('aria-label');
          const key = control.dataset.vKey;
          if (key.startsWith('batch-')) {
            const field = key.slice(6);
            const items = selection(state).map(entry => active(state).document[fields[entry.kind]]?.find(item => item.id === entry.id))
              .filter((item,index) => item && (!['shape','text_align'].includes(field) || selection(state)[index].kind === 'node'));
            if (items.some(item => (item[field] || '') !== id)) {
              recordUndo('edit');
              items.forEach(item => { if (id) item[field] = id; else delete item[field]; });
              edited();
            }
          } else updateField(key,id);
          renderInspector();
          [...get('inspector').querySelectorAll('.cv-dropdown summary')].find(el => el.getAttribute('aria-label') === label)?.focus({preventScroll:true});
          break;
        }
        case 'reset-position':
          recordUndo('edit');
          delete item.x;
          delete item.y;
          edited();
          renderInspector();
          break;
        case 'arrange': {
          const diagram = active(state);
          recordUndo('arrange');
          for (const node of diagram.document.nodes) {
            delete node.x;
            delete node.y;
          }
          state.presentations.set(diagram.id,'connections');
          edited();
          renderInspector();
          updateNotice(state,'已按关系重新排布节点，可以撤回或保存。');
          get('inspector').querySelector('[data-v-action="undo"]')?.focus({preventScroll:true});
          break;
        }
        case 'undo': undoEdit(); break;
      }
    }

    function onInput(event) {
      const input = event.target;
      if (input.disabled || current.busy || input.type === 'checkbox') return;
      const state = current;
      if (input.dataset.vField) return updateField(input.dataset.vField,input.value,input);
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
          recordUndo('edit');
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

    function onFocusOut(event) {
      if (event.target === fieldEdit) fieldEdit = null;
    }

    function onKey(event) {
      if (event.defaultPrevented || event.isComposing) return;
      if (event.key === 'Escape' && root.classList.contains('cv-fullscreen') &&
          !get('dialog')?.open && !get('review')?.open && !get('citation-export')?.open) {
        event.preventDefault(); exitFullscreen(); return;
      }
      if (current.busy) return;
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
      const citation = event.target.closest('[data-diagram-source]');
      if (citation && citation.closest('[data-v-part="canvas"]')) {
        event.preventDefault();
        if (!current.hasFolder || current.conflicts.has(current.active)) return updateNotice(current,'当前案卷无法核对，请先检查文件夹或重新读取图稿。',true);
        void openSource(citation.dataset.diagramSource,citation);
        return;
      }
      const selector = event.target.closest('[data-diagram-kind]');
      if (!selector || !selector.closest('[data-v-part="canvas"]')) return;
      event.preventDefault();
      if (!selector.hasAttribute('data-diagram-edge-group') || !chooseGroup(selector,true)) {
        chooseTarget({kind:selector.dataset.diagramKind,id:selector.dataset.diagramId},true);
      }
    }

    function pointerDown(event) {
      const canvas = get('canvas');
      if (!current.busy && view?.presentation === 'connections' && active(current)?.document.layout === 'network' &&
          view.svg.contains(event.target) && (event.button === 2 || current.boxMode && event.button === 0)) {
        const matrix = view.svg.getScreenCTM();
        if (!matrix) return;
        event.preventDefault();
        const inverse = matrix.inverse();
        const start = new DOMPoint(event.clientX,event.clientY).matrixTransform(inverse);
        const rect = document.createElementNS('http://www.w3.org/2000/svg','rect');
        rect.setAttribute('class','cv-marquee');
        view.svg.append(rect);
        marquee = {pointer:event.pointerId,svg:view.svg,inverse,start,rect,x:event.clientX,y:event.clientY,moved:false};
        view.svg.setPointerCapture(event.pointerId);
        return;
      }
      if (touchDistance || current.busy || event.button !== 0 || !event.isPrimary || !view?.movable) return;
      const node = event.target.closest('[data-diagram-kind="node"]');
      if (!node || node.hasAttribute('data-diagram-note') || !view.svg.contains(node)) return;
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
      if (marquee && marquee.pointer === event.pointerId) {
        const m = marquee;
        const point = new DOMPoint(event.clientX,event.clientY).matrixTransform(m.inverse);
        m.moved ||= Math.hypot(event.clientX - m.x,event.clientY - m.y) >= 5;
        m.rect.setAttribute('x',Math.min(m.start.x,point.x));
        m.rect.setAttribute('y',Math.min(m.start.y,point.y));
        m.rect.setAttribute('width',Math.abs(point.x-m.start.x));
        m.rect.setAttribute('height',Math.abs(point.y-m.start.y));
        return;
      }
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
      if (marquee && marquee.pointer === event.pointerId) {
        const m = marquee;
        marquee = null;
        if (m.svg.hasPointerCapture(m.pointer)) m.svg.releasePointerCapture(m.pointer);
        const box = m.rect.getBoundingClientRect();
        m.rect.remove();
        if (m.moved && event.type !== 'pointercancel') {
          const seen = new Set();
          const entries = [...m.svg.querySelectorAll('[data-diagram-kind="node"],[data-diagram-kind="edge"]')]
            .filter(element => {
              // Node notes have a full-column transparent hit target; use only
              // their visible text to decide whether the node is inside a box.
              const textBounds = element.hasAttribute('data-diagram-note') ?
                [...element.querySelectorAll('text')].map(text => text.getBoundingClientRect()).filter(b => b.width && b.height) : [];
              const b = textBounds.length ? {left:Math.min(...textBounds.map(b => b.left)),
                right:Math.max(...textBounds.map(b => b.right)), top:Math.min(...textBounds.map(b => b.top)),
                bottom:Math.max(...textBounds.map(b => b.bottom)),width:1,height:1} : element.getBoundingClientRect();
              return b.width && b.height && b.left >= box.left && b.right <= box.right && b.top >= box.top && b.bottom <= box.bottom;
            }).flatMap(element => (element.dataset.diagramEdgeGroup ? JSON.parse(element.dataset.diagramEdgeGroup) : [element.dataset.diagramId])
              .map(id => ({kind:element.dataset.diagramKind,id})))
            .filter(entry => { const key = `${entry.kind}:${entry.id}`; if (seen.has(key)) return false; seen.add(key); return true; });
          selectMany(entries);
          suppressClick = true;
          setTimeout(() => { suppressClick = false; },0);
        }
        return;
      }
      if (!drag || drag.pointer !== event.pointerId) return;
      const motion = drag;
      drag = null;
      if (!motion.moved || !visible(motion.state)) return;
      if (motion.svg.hasPointerCapture(motion.pointer)) motion.svg.releasePointerCapture(motion.pointer);
      if (event.type === 'pointercancel' || current.busy) {
        renderCanvas();
        return;
      }
      const diagram = active(current);
      const item = diagram?.document.nodes?.find(node => node.id === motion.id);
      if (!item) return;
      recordUndo('edit');
      item.x = motion.left;
      item.y = motion.top;
      if (diagram.document.layout === 'network') current.presentations.set(diagram.id, 'connections');
      chooseTarget({kind:'node',id:motion.id});
      edited();
    }

    function onContextMenu(event) {
      if (event.target.closest('[data-v-part="canvas"]') && active(current)?.document.layout === 'network' && view?.presentation === 'connections') event.preventDefault();
    }
    const listeners = {click:onClick,input:onInput,change:onChange,focusout:onFocusOut,keydown:onKey,contextmenu:onContextMenu,
      pointerdown:pointerDown,pointermove:pointerMove,pointerup:pointerEnd,pointercancel:pointerEnd};
    const zoomListeners = {wheel:wheelZoom,gesturestart:gestureZoom,gesturechange:gestureZoom,gestureend:gestureZoom,
      touchstart:touchZoom,touchmove:touchZoom,touchend:touchZoom,touchcancel:touchZoom};
    const guardUnbackedEdits = event => {
      if (![...cases.values()].some(state => state.unbacked)) return;
      event.preventDefault();
      event.returnValue = '';
    };
    for (const [name,listener] of Object.entries(listeners)) root.addEventListener(name,listener);
    options.actions.addEventListener('click',onClick);
    document.addEventListener('fullscreenchange',fullscreenChanged);
    const hideFullscreen = () => { if (document.hidden) exitFullscreen(false); };
    document.addEventListener('visibilitychange',hideFullscreen);
    let pageObserver;
    try {
      const page = window.frameElement?.closest('.tab-page');
      if (page) {
        pageObserver = new MutationObserver(() => { if (!page.classList.contains('active')) exitFullscreen(false); });
        pageObserver.observe(page,{attributes:true,attributeFilter:['class']});
      }
    } catch (_) { /* Standalone or cross-origin embedding. */ }
    window.addEventListener('beforeunload',guardUnbackedEdits);
    setCase(options);
    return {
      activate,setCase,refresh,
      showDelivery(batch) {
        const diagrams=batch.diagrams.map(doc=>({...doc,delivery:batch.delivery}));
        Object.assign(current,{diagrams,active:diagrams[0]?.id,loaded:true,templates:batch.templates || current.templates});
        window.StellaCaseTaskDiagram.apply(current,batch);
        render();
      },
      canLeave:() => ![...cases.values()].some(state => state.unbacked),
      destroy() {
        exitFullscreen(false);
        disposed = true;
        loadingAnimation?.destroy();
        loadingAnimation = null;
        get('review')?.close();
        get('citation-export')?.close();
        cancelAnimationFrame(frame);
        for (const [name,listener] of Object.entries(listeners)) root.removeEventListener(name,listener);
        options.actions.removeEventListener('click',onClick);
        options.actions.replaceChildren();
        document.removeEventListener('fullscreenchange',fullscreenChanged);
        document.removeEventListener('visibilitychange',hideFullscreen);
        pageObserver?.disconnect();
        window.removeEventListener('beforeunload',guardUnbackedEdits);
        root.replaceChildren();
      },
    };
  }

  window.CaseVisualization = {mount};
})();
