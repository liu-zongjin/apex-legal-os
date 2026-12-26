(() => {
  'use strict';

  function create({ $, icon, esc, api, send, base, toast, busy, workspace,
    sourceLocation, previewReference, resultNames, reviewNames, openWorkspaceJob, refresh, schedule }) {
    let plan = null;
    let entries = [];
    let activeEntry = 0;
    let pageCounts = Object.create(null);
    let dirty = false;
    let evidenceView = 'source';
    let evidenceMaterial = 0;
    let evidenceGapCount = 0;
    let evidencePageTotal = 0;
    let evidenceLoad;

    function hide() {
      $('planPanel').hidden = true;
      document.body.classList.remove('reviewing-plan');
    }

    function reset() {
      evidenceLoad?.abort();
      $('inlinePreview').removeAttribute('srcdoc');
      evidenceLoad = null;
      plan = null;
      entries = [];
      activeEntry = 0;
      pageCounts = Object.create(null);
      dirty = false;
      $('entries').replaceChildren();
      $('bookConfirmed').checked = false;
    }

    function setBusy(value) {
      for (const id of ['savePlan', 'restorePlan', 'bookConfirmed', 'gapsAcknowledged']) {
        $(id).disabled = value;
      }
      $('evidenceRail').querySelectorAll('button').forEach(button => { button.disabled = value; });
      $('entries').querySelectorAll('input, textarea, button').forEach(element => {
        if (value) {
          element.dataset.busyDisabled = String(element.disabled);
          element.disabled = true;
        } else if (element.dataset.busyDisabled !== undefined) {
          element.disabled = element.dataset.busyDisabled === 'true';
          delete element.dataset.busyDisabled;
        }
      });
      if (value) $('compileBook').disabled = true;
      else updateLayout();
    }

    function captureEntries() {
      if (!plan) return;
      $('entries').querySelectorAll('[data-entry]').forEach(el=>{const entry=entries[Number(el.dataset.entry)];if(!entry)return;
        el.querySelectorAll('[data-field]').forEach(input=>entry[input.dataset.field]=input.value);
        el.querySelectorAll('[data-material]').forEach(part=>{entry.materials[Number(part.dataset.material)].pages=part.querySelector('[data-pages]').value;});
      });
    }

    function loadPlan(job) {
      evidenceLoad?.abort();
      evidenceLoad = new AbortController();
      $('entries').replaceChildren();
      $('evidenceRail').replaceChildren();
      $('inlinePreview').removeAttribute('src');
      $('inlinePreview').removeAttribute('srcdoc');
      $('addEvidence').open = false;
      $('bookConfirmed').checked = false;
      $('gapsAcknowledged').checked = false;
      activeEntry = plan?.id === job.id ? Math.min(activeEntry, Math.max(0, (job.plan_entries || []).length - 1)) : 0;
      plan = job;
      dirty = false;
      entries = structuredClone(job.plan_entries || []);
      pageCounts = Object.create(null);
      $('planPanel').hidden = false;
      document.body.classList.add('reviewing-plan');
      evidenceMaterial = 0;
      showEvidenceView('source');
      renderPlan();
      readEvidencePageCounts(workspace.caseId, job, evidenceLoad.signal);
    }

    function refreshOpenEvidencePlan(job) {
      if (plan?.id !== job.id) {
        openWorkspaceJob(job);
      } else if (plan.revision === job.revision) {
        workspace.job = job;
      } else if (!dirty && !workspace.busy) {
        if ($('bookCompileDialog').open) {
          $('bookCompileDialog').close();
          toast('其他窗口已更新证据目录，请核对新版后再生成证据册。');
        }
        openWorkspaceJob(job);
      }
    }

    async function readEvidencePageCounts(caseId, job, signal) {
      // Read selected and currently used files first, with bounded conversions.
      const used = entries.flatMap(entry => entry.materials.map(row => row.path));
      const paths = [...new Set([...used, ...job.sources.map(row => row.path)])];
      const current = () => !signal.aborted && workspace.caseId === caseId && plan?.id === job.id &&
        workspace.job?.id === job.id && workspace.isRecord;
      for (let start = 0; start < paths.length && current(); start += 3) {
        await Promise.all(paths.slice(start, start + 3).map(async path => {
          let info;
          try {
            if (job.generated_by && !job.sources.some(item=>item.path===path)) {
              throw Error('尚未关联原件，请核对材料名称和版本。');
            }
            info = job.delivery ? await window.StellaCaseTaskResults.materialInfo(job.delivery,path,signal) :
              await api(`${base(caseId)}/${job.id}/material-info?path=${encodeURIComponent(path)}`, {signal});
          } catch (error) {
            info = {error:error.message};
          }
          if (current()) pageCounts[path] = info;
        }));
        if (current()) { updateLayout(); showMaterial(); }
      }
    }

    function evidencePageRanges(selection, total) {
      const value = selection.trim();
      if (!value || value === '全部') return [[1, total]];
      let previous = 0;
      return value.replaceAll('，', ',').split(',').map(part => {
        const match = part.match(/^\s*(\d+)(?:\s*-\s*(\d+))?\s*$/);
        if (!match) throw Error('选页格式应为 1-3,5');
        const first = Number(match[1]), last = Number(match[2] || match[1]);
        if (first < 1 || last < first || last > total) throw Error(`选页超出原件范围（共 ${total} 页）`);
        if (first <= previous) throw Error('选页不得重复，须按升序填写');
        previous = last;
        return [first, last];
      });
    }

    function evidenceLabel(path) { return path.split('/').pop(); }

    function showEvidenceView(view, scroll = false) {
      evidenceView = view;
      $('planPanel').querySelectorAll('[data-book-view]').forEach(button => {
        button.setAttribute('aria-pressed', String(button.dataset.bookView === view));
      });
      $('planPanel').querySelectorAll('[data-book-pane]').forEach(pane => { pane.hidden = pane.dataset.bookPane !== view; });
      if (view === 'source') showMaterial();
      if (scroll && matchMedia('(max-width: 900px)').matches) {
        $('planPanel').querySelector('.evidence-reference').scrollIntoView({block:'nearest'});
      }
    }

    function showMaterial() {
      if (evidenceView !== 'source' || !plan) return;
      const material = entries[activeEntry]?.materials[evidenceMaterial];
      const info = material && pageCounts[material.path];
      const frame = $('inlinePreview');
      const empty = $('evidencePreviewEmpty');
      const title = $('inlinePreviewTitle');
      title.textContent = material ? evidenceLabel(material.path) : '材料原件';
      title.title = material?.path || '';
      $('inlinePreviewPages').textContent = info?.pages ? `${info.page_basis} · 共 ${info.pages} 页` : '';
      if (!info || info.error) {
        frame.hidden = true;
        frame.removeAttribute('src');
        frame.removeAttribute('srcdoc');
        empty.hidden = false;
        empty.textContent = !material ? '从目录选择一项证据，即可查看原件。' : info?.error || '正在读取原件页数…';
        return;
      }
      let page = 1;
      try { page = evidencePageRanges(material.pages, info.pages)[0][0]; }
      catch { /* An invalid selection remains editable while page one is available. */ }
      empty.hidden = true;
      frame.hidden = false;
      if (plan.delivery) return window.StellaCaseTaskResults.showMaterial(frame,plan.delivery,material.path,info,page);
      frame.removeAttribute('srcdoc');
      const url = `${base()}/${plan.id}/material-preview?path=${encodeURIComponent(material.path)}&page=${page}`;
      if (frame.getAttribute('src') !== url) frame.src = url;
    }

    function markPlanDirty() {
      dirty = true;
      $('bookConfirmed').checked = false;
      $('gapsAcknowledged').checked = false;
    }

    function planClaim(row, control = '', note = '') {
      return `<article class="evidence-basis"><div class="note">${esc(row.document_locator || `事项 ${row.id}`)} · ${esc({fact:'事实',legal:'法律观点',request:'请求',opinion:'推测'}[row.statement_type] || '事实')}</div>
        <p>${esc(row.claim)}</p>${note ? `<p class="note">${esc(note)}</p>` : ''}${control}</article>`;
    }

    function renderPlan() {
      $('evidenceDraftText').textContent = plan.draft || '';
      $('viewEvidenceDraft').hidden = !plan.draft;
      renderEntries();
      updateLayout();
      showMaterial();
    }

    function evidenceCandidateButtons(paths, attribute) {
      return paths.map(path => `<button class="button small" type="button" ${attribute}="${esc(path)}" title="${esc(path)}">${icon('document')}${esc(evidenceLabel(path))}</button>`).join('');
    }

    function renderEntries() {
      const index = activeEntry;
      const row = entries[index];
      $('evidenceIndexCount').textContent = `${entries.length} 项`;
      $('evidenceRail').innerHTML = entries.map((entry, i) => `<div class="evidence-order-row">
        ${entries.length > 1 ? `<button type="button" class="apex-reorder-grip" aria-label="拖动排序 · 证据 ${i + 1}" aria-describedby="evidence-name-${i}"></button>` : ''}
        <button class="evidence-order-item" type="button" data-entry-select="${i}" aria-pressed="${i === index}">
          <strong><span class="evidence-order-number">${String(i + 1).padStart(2, '0')} · </span><span id="evidence-name-${i}" data-rail-title title="${esc(entry.title)}">${esc(entry.title || '未命名证据')}</span></strong>
          <small data-rail-range>${entry.materials.length} 份材料</small>
        </button>
      </div>`).join('');
      const used = new Set(entries.flatMap(entry => entry.materials.map(material => material.path)));
      const unused = plan.sources.map(source => source.path).filter(path => !used.has(path));
      $('addEvidence').hidden = !unused.length || entries.length >= 80;
      $('addEvidenceChoices').innerHTML = evidenceCandidateButtons(unused, 'data-new-evidence');
      if (!row) {
        $('entries').innerHTML = '<p class="evidence-empty note">目录还没有证据。可从「添加证据」选入本次候选材料。</p>';
        $('basisItems').replaceChildren();
        return;
      }
      const otherFiles = plan.sources.map(source => source.path).filter(path => !row.materials.some(material => material.path === path));
      $('entries').innerHTML = `<article class="evidence-entry" data-entry="${index}">
        <header class="evidence-entry-header">
          <div><h3>证据 ${index + 1}</h3><span class="note" data-page-range></span></div>
          <div class="evidence-order-actions">
            <details class="evidence-picker evidence-more">
              <summary class="button small" aria-label="更多证据操作">${icon('more')}</summary>
              <div class="evidence-picker-list">
                <button class="button small" type="button" data-entry-action="merge" data-index="${index}" ${index === entries.length - 1 ? 'disabled' : ''}>合并下一项</button>
                <button class="button small" type="button" data-entry-action="duplicate" data-index="${index}" ${entries.length >= 80 ? 'disabled' : ''}>复制为分项</button>
                <button class="button small" type="button" data-entry-action="split" data-index="${index}" ${row.materials.length < 2 ? 'disabled' : ''}>按材料拆分</button>
                <button class="button small danger" type="button" data-entry-action="remove" data-index="${index}">移出目录</button>
              </div>
            </details>
          </div>
        </header>
        <div class="evidence-fields">
          <label>证据名称<input data-field="title" type="text" maxlength="200" value="${esc(row.title)}"></label>
          <label>证明内容<textarea data-field="purpose" rows="2" maxlength="2000" placeholder="这项证据用来证明的具体事实">${esc(row.purpose)}</textarea></label>
        </div>
        <section class="evidence-entry-section">
          <header><h4>关联文书事项 <span id="entryLinksCount" class="note"></span></h4><button class="button small" type="button" data-edit-book-claims>查看并关联</button></header>
          <div id="entryLinkedClaims"></div>
        </section>
        <section class="evidence-entry-section">
          <header><h4>原件与选页</h4>${otherFiles.length && row.materials.length < 40 ? `<details class="evidence-picker">
            <summary class="button small">加入原件</summary><div class="evidence-picker-list">${evidenceCandidateButtons(otherFiles, 'data-add-book-material')}</div>
          </details>` : ''}</header>
          ${row.materials.map((material, mi) => `<div class="evidence-material" data-material="${mi}">
            <button class="button evidence-open-material" type="button" data-preview-material="${mi}" aria-pressed="${mi === evidenceMaterial}" title="${esc(material.path)}">${icon('document')}<span>${esc(evidenceLabel(material.path))}</span>${icon('chevron')}</button>
            <label class="evidence-pages"><span>选页</span><input data-pages type="text" maxlength="2000" value="${esc(material.pages)}" placeholder="全部，或 1-3,5" aria-describedby="evidence-page-hint-${mi}"></label>
            ${row.materials.length > 1 ? `<button class="button small text-button danger" type="button" data-remove-book-material="${mi}">移出</button>` : ''}
            <p class="note evidence-page-hint" id="evidence-page-hint-${mi}"></p>
          </div>`).join('')}
        </section>
        <div class="evidence-entry-section evidence-fields">
          <label>证据摘要<textarea data-field="summary" rows="2" maxlength="3000" placeholder="概括原件内容">${esc(row.summary)}</textarea></label>
        </div>
        <details class="evidence-entry-options"><summary>证据来源与分组</summary><div class="evidence-entry-meta">
          <label>证据来源<input data-field="origin" type="text" maxlength="600" value="${esc(row.origin)}" placeholder="如：当事人提供"></label>
          <label>分组<input data-field="group" type="text" maxlength="200" value="${esc(row.group)}" placeholder="如：合同履行"></label>
        </div></details>
        ${row.warning ? `<p class="warning note">${esc(row.warning)}</p>` : ''}
        ${(row.summary_refs || []).length ? `<details class="evidence-entry-options"><summary>摘要参考原文</summary>
          ${row.summary_refs.map(ref => `<blockquote class="quote">${esc(ref.path)} · ${esc(sourceLocation(ref))}<br>${esc(ref.quote)}</blockquote>`).join('')}
        </details>` : ''}
      </article>`;
      $('basisItems').innerHTML = plan.results.map(claim => planClaim(claim, `<label class="evidence-link-control">
        <input type="checkbox" data-book-claim="${esc(claim.id)}" ${row.claim_ids.includes(claim.id) ? 'checked' : ''}>关联至证据 ${index + 1}</label>`)).join('') ||
        '<p class="note">这份文书暂无可关联事项。</p>';
      renderEntryLinks();
    }

    function renderEntryLinks() {
      const entry = entries[activeEntry];
      if (!entry) return;
      const linked = plan.results.filter(row => entry.claim_ids.includes(row.id));
      $('entryLinksCount').textContent = `${linked.length} 项`;
      $('entryLinkedClaims').innerHTML = linked.length ? `<ul>${linked.map(row => `<li title="${esc(row.claim)}">${esc(row.document_locator || `事项 ${row.id}`)} · ${esc(row.claim)}</li>`).join('')}</ul>` : '<p class="note">暂无关联事项</p>';
    }

    function evidenceGaps(pageRanges) {
      return plan.results.flatMap(row => {
        if (['legal', 'request'].includes(row.statement_type)) return [];
        const linked = entries.filter(entry => entry.claim_ids.includes(row.id));
        if (!linked.length) return [{row, issue:'尚未关联编册证据'}];
        if (row.status !== 'supported' || ['rejected', 'amended'].includes(row.review_status)) {
        const status = ['rejected', 'amended'].includes(row.review_status) ? reviewNames[row.review_status] : resultNames[row.status];
        return [{row, issue:[status, row.review_note || row.reason].filter(Boolean).join(' · ')}];
        }
        const covered = row.evidence.length && row.evidence.every(ref => linked.some(entry => entry.materials.some(material => {
          if (material.path !== ref.path) return false;
          if (!material.pages.trim() || material.pages.trim() === '全部') return true;
          const page = Number(ref.locator?.match(/第\s*(\d+)\s*页/)?.[1]);
          return pageRanges.get(material)?.some(([first, last]) => page >= first && page <= last);
        })));
        return covered ? [] : [{row, issue:'所关联的原件或选页未覆盖全部引用'}];
      });
    }

    function updateLayout() {
      if (!plan || $('planPanel').hidden) return;
      captureEntries();
      let total = 0, pageIssue = '', missingFields = 0;
      const pageRanges = new Map();
      const rail = $('evidenceRail').querySelectorAll('[data-entry-select]');
      const active = $('entries').querySelector('[data-page-range]');
      entries.forEach((entry, index) => {
        let count = 0, issue = '';
        const incomplete = !entry.title.trim() || !entry.purpose.trim();
        if (incomplete) missingFields++;
        entry.materials.forEach((material, mi) => {
          const info = pageCounts[material.path];
          let hint = info ? info.page_basis : '正在读取原件页数…';
          let invalid = false;
          try {
            if (!info || info.error) throw Error(info?.error || hint);
            const ranges = evidencePageRanges(material.pages, info.pages);
            pageRanges.set(material, ranges);
            const selected = ranges.reduce((sum, [first, last]) => sum + last - first + 1, 0);
            count += selected;
            hint = `已选 ${selected} / ${info.pages} 页 · ${info.page_basis}`;
          } catch (error) {
            issue ||= error.message;
            hint = error.message;
            invalid = Boolean(info);
          }
          if (index === activeEntry) {
            const error = $(`evidence-page-hint-${mi}`);
            error.textContent = hint;
            error.classList.toggle('warning', invalid);
            error.closest('.evidence-material').querySelector('[data-pages]').setAttribute('aria-invalid', String(invalid));
          }
        });
        const label = issue ? '页码待确认' : pageIssue ? `${count} 页 · 位置待确认` :
          count === 1 ? `第 ${total + 1} 页` : `第 ${total + 1}–${total + count} 页`;
        pageIssue ||= issue;
        total += count;
        if (rail[index]) {
          const heading = rail[index].querySelector('[data-rail-title]');
          heading.textContent = entry.title || '未命名证据';
          heading.title = entry.title || '未命名证据';
          rail[index].querySelector('[data-rail-range]').textContent = label + (incomplete ? ' · 待补写' : '');
        }
        if (active && index === activeEntry) active.textContent = label;
      });
      const gaps = evidenceGaps(pageRanges);
      evidenceGapCount = gaps.length;
      evidencePageTotal = total;
      $('evidenceGapCount').textContent = gaps.length || '';
      const gapMarkup = gaps.map(({row, issue}) => planClaim(row, row.evidence.map((ref, i) =>
        `<button class="button small text-button evidence-gap-ref" type="button" data-gap-claim="${esc(row.id)}" data-gap-ref="${i}" title="${esc(ref.path)}">${icon('document')}${esc(evidenceLabel(ref.path))} · ${esc(sourceLocation(ref))}</button>`).join(''), issue)).join('') ||
        '<p class="note">当前没有待核查事项。</p>';
      if ($('planGaps').innerHTML !== gapMarkup) $('planGaps').innerHTML = gapMarkup;
      $('gapConsent').hidden = !gaps.length;
      const status = [
        `${entries.length} 项证据`,
        pageIssue ? '页码待确认' : `预计 ${total} 页`,
        missingFields ? `${missingFields} 项缺少名称或证明内容` : '',
        total > 1500 ? '超过 1500 页，请分册编排' : '',
        dirty ? '有未保存修改' : `草稿第 ${plan.revision} 版`,
      ].filter(Boolean).join(' · ');
      if ($('pageTotal').textContent !== status) $('pageTotal').textContent = status;
      $('reviewBook').disabled = workspace.busy || Boolean(pageIssue || missingFields) || !total || total > 1500;
      $('savePlan').disabled = workspace.busy || !dirty || !entries.length;
      $('restorePlan').hidden = !dirty;
      $('restorePlan').disabled = workspace.busy;
      updateCompileButton();
    }

    function updateCompileButton() {
      $('compileBook').disabled = $('reviewBook').disabled || workspace.busy || !$('bookConfirmed').checked ||
        (evidenceGapCount > 0 && !$('gapsAcknowledged').checked);
    }

    function selectEvidenceEntry(index) {
      captureEntries();
      activeEntry = index;
      evidenceMaterial = 0;
      renderEntries();
      updateLayout();
      showMaterial();
    }

    $('evidenceRail').setAttribute('data-reorder-list', '');
    $('evidenceRail').addEventListener('apex:reorder', ({detail: {from, to}}) => {
      if (workspace.busy || !entries[from] || !entries[to]) return;
      captureEntries();
      const selected = entries[activeEntry];
      entries.splice(to, 0, entries.splice(from, 1)[0]);
      activeEntry = entries.indexOf(selected);
      refreshEvidenceEditor(`#evidenceRail > :nth-child(${to + 1}) .apex-reorder-grip`);
      $('evidenceRail').children[to].scrollIntoView({block:'nearest'});
    });
    $('evidenceRail').onclick = event => {
      const button = event.target.closest('[data-entry-select]');
      if (!button || workspace.busy) return;
      const index = Number(button.dataset.entrySelect);
      selectEvidenceEntry(index);
      $('evidenceRail').querySelector(`[data-entry-select="${index}"]`).focus({preventScroll:true});
    };
    $('entries').addEventListener('input', () => { markPlanDirty(); updateLayout(); });
    $('entries').addEventListener('change', event => { if (event.target.matches('[data-pages]')) showMaterial(); });
    $('planPanel').addEventListener('change', event => {
      const checkbox = event.target.closest('[data-book-claim]');
      if (!checkbox || workspace.busy) return;
      const ids = entries[activeEntry].claim_ids;
      const id = checkbox.dataset.bookClaim;
      entries[activeEntry].claim_ids = checkbox.checked ? [...new Set([...ids, id])] : ids.filter(value => value !== id);
      markPlanDirty();
      renderEntryLinks();
      updateLayout();
    });

    function applyEvidenceAction(action, index) {
      const entry = entries[index], next = entries[index + 1];
      if (action === 'remove') entries.splice(index, 1);
      else if (action === 'merge') {
        if (!next) return false;
        if (entry.materials.some(material => next.materials.some(row => row.path === material.path))) {
          return toast('两项含同一原件。请在一项中合并选页范围，再移出重复项。');
        }
        const summary = [entry.summary, next.summary].filter(Boolean).join('；');
        const purpose = [entry.purpose, next.purpose].filter(Boolean).join('；');
        const origin = [...new Set([entry.origin, next.origin].filter(Boolean))].join('；');
        if (summary.length > 3000 || purpose.length > 2000 || origin.length > 600) return toast('合并后文字超过字段上限，请精简后重试');
        if (entry.materials.length + next.materials.length > 40) return toast('每项证据最多包含 40 份原件');
        Object.assign(entry, {summary, purpose, origin});
        entry.materials.push(...next.materials);
        entry.claim_ids = [...new Set([...entry.claim_ids, ...next.claim_ids])];
        entry.summary_refs = [...(entry.summary_refs || []), ...(next.summary_refs || [])];
        entries.splice(index + 1, 1);
      } else if (action === 'duplicate') {
        if (entries.length >= 80) return toast('目录最多 80 项');
        const copy = structuredClone(entry);
        Object.assign(copy, {purpose:'', summary:'', claim_ids:[], warning:'请调整选页、补写证明内容并核对文书关联。'});
        entries.splice(index + 1, 0, copy);
        activeEntry = index + 1;
      } else if (action === 'split') {
        if (entries.length + entry.materials.length - 1 > 80) return toast('目录最多 80 项，请分册整理');
        const materials = entry.materials.splice(1), refs = entry.summary_refs || [];
        Object.assign(entry, {summary:'', purpose:'', claim_ids:[], origin:'', warning:'原件已拆分，请重新核对摘要、证明内容和文书关联。'});
        entry.summary_refs = refs.filter(ref => ref.path === entry.materials[0].path);
        entries.splice(index + 1, 0, ...materials.map(material => ({...structuredClone(entry),
          title:evidenceLabel(material.path).replace(/\.[^.]+$/, ''), materials:[material],
          summary_refs:refs.filter(ref => ref.path === material.path)})));
      }
      return true;
    }

    function refreshEvidenceEditor(focusSelector) {
      markPlanDirty();
      activeEntry = Math.min(activeEntry, Math.max(0, entries.length - 1));
      evidenceMaterial = Math.min(evidenceMaterial, Math.max(0, (entries[activeEntry]?.materials.length || 0) - 1));
      renderEntries();
      updateLayout();
      showMaterial();
      const panel = $('planPanel');
      (panel.querySelector(focusSelector) || panel.querySelector('[data-entry-select][aria-pressed="true"]') ||
        panel.querySelector('#addEvidence:not([hidden]) summary'))?.focus({preventScroll:true});
    }

    $('planPanel').addEventListener('click', event => {
      const button = event.target.closest('button');
      if (!button || workspace.busy) return;
      if (button.dataset.bookView) { showEvidenceView(button.dataset.bookView); return; }
      if (button.hasAttribute('data-gap-ref')) {
        const ref = plan.results.find(row => row.id === button.dataset.gapClaim)?.evidence[Number(button.dataset.gapRef)];
        if (ref) previewReference(ref, button);
        return;
      }
      if (button.hasAttribute('data-edit-book-claims')) {
        showEvidenceView('draft', true);
        $('basisItems').querySelector('input:checked, input')?.focus({preventScroll:true});
        return;
      }
      if (button.hasAttribute('data-preview-material')) {
        evidenceMaterial = Number(button.dataset.previewMaterial);
        $('entries').querySelectorAll('[data-preview-material]').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
        showEvidenceView('source', true);
        if (matchMedia('(max-width: 900px)').matches) $('inlinePreview').focus({preventScroll:true});
        return;
      }
      captureEntries();
      if (button.hasAttribute('data-new-evidence')) {
        const path = button.dataset.newEvidence;
        entries.push({title:evidenceLabel(path).replace(/\.[^.]+$/, '').slice(0, 200), summary:'', purpose:'', origin:'', group:'', claim_ids:[], materials:[{path, pages:''}]});
        activeEntry = entries.length - 1;
        evidenceMaterial = 0;
        $('addEvidence').open = false;
        refreshEvidenceEditor('[data-field="title"]');
      } else if (button.hasAttribute('data-add-book-material')) {
        const materials = entries[activeEntry].materials;
        materials.push({path:button.dataset.addBookMaterial, pages:''});
        evidenceMaterial = materials.length - 1;
        refreshEvidenceEditor(`[data-preview-material="${evidenceMaterial}"]`);
        showEvidenceView('source', true);
      } else if (button.hasAttribute('data-remove-book-material')) {
        const index = Number(button.dataset.removeBookMaterial);
        entries[activeEntry].materials.splice(index, 1);
        if (index < evidenceMaterial) evidenceMaterial--;
        refreshEvidenceEditor('.evidence-open-material');
      } else if (button.hasAttribute('data-entry-action')) {
        if (applyEvidenceAction(button.dataset.entryAction, Number(button.dataset.index))) {
          refreshEvidenceEditor(`[data-entry-action="${button.dataset.entryAction}"]:not(:disabled)`);
        }
      }
    });

    $('inlinePreview').addEventListener('load', () => {
      const frame = $('inlinePreview');
      const doc = frame.contentDocument;
      if (frame.hidden || !frame.hasAttribute('src') || !doc || doc.URL === 'about:blank' || doc.querySelector('#pageViewer,#textViewer')) return;
      frame.hidden = true;
      $('evidencePreviewEmpty').hidden = false;
      $('evidencePreviewEmpty').textContent = '原件预览读取失败，请检查文件后重新打开草稿。';
    });
    $('viewEvidenceDraft').onclick = () => $('evidenceDraftDialog').showModal();
    $('closeEvidenceDraft').onclick = () => $('evidenceDraftDialog').close();

    $('restorePlan').onclick = async () => {
      if (workspace.busy || !plan) return;
      busy(true);
      try {
        const job = plan.delivery ? await window.StellaCaseTaskResults.read({...plan,revision:null}) : await api(`${base()}/${plan.id}`);
        openWorkspaceJob(job);
        $('evidenceTitle').focus({preventScroll:true});
        toast('已载入最后保存的编排草稿');
      } catch (error) { toast(error.message); }
      finally { busy(false); }
    };
    $('savePlan').onclick = async () => {
      if (workspace.busy || !plan) return;
      captureEntries();
      busy(true);
      try {
        const job = await saveEvidencePlan();
        workspace.job = job;
        entries = structuredClone(job.plan_entries);
        loadPlan(job);
        toast('编排草稿已保存');
        await refresh();
      } catch (error) { toast(error.message); }
      finally { busy(false); }
    };
    async function saveEvidencePlan() {
      const job = await send(`${base()}/${plan.id}/plan`, 'PUT', {revision:plan.revision, entries:entries});
      plan = job;
      dirty = false;
      return job;
    }

    $('reviewBook').onclick = () => {
      $('bookConfirmed').checked = false;
      $('gapsAcknowledged').checked = false;
      $('bookCompileSummary').textContent = `${entries.length} 项证据，预计 ${evidencePageTotal} 页。${evidenceGapCount ? `还有 ${evidenceGapCount} 项待核查。` : ''}`;
      updateCompileButton();
      $('bookCompileDialog').showModal();
    };
    $('closeBookCompile').onclick = () => $('bookCompileDialog').close();
    $('reviewBookGaps').onclick = () => {
      $('bookCompileDialog').close();
      showEvidenceView('gaps', true);
      $('planPanel').querySelector('[data-book-view="gaps"]').focus({preventScroll:true});
    };
    $('bookConfirmed').onchange = updateCompileButton;
    $('gapsAcknowledged').onchange = updateCompileButton;
    $('compileBook').onclick = async () => {
      if (workspace.busy || !plan || $('compileBook').disabled) return;
      captureEntries();
      busy(true);
      let needsRefresh = false;
      try {
        if (dirty) await saveEvidencePlan();
        const job = await send(base(), 'POST', {kind:'evidence_book', plan_id:plan.id, plan_revision:plan.revision,
          paths:plan.sources.map(row => row.path), entries:entries, confirmed:true,
          gaps_acknowledged:$('gapsAcknowledged').checked});
        $('bookCompileDialog').close();
        openWorkspaceJob(job);
        await refresh();
        schedule();
      } catch (error) {
        $('bookCompileDialog').close();
        toast(error.message);
        needsRefresh = error.status === 409 && !dirty;
      } finally { busy(false); }
      if (needsRefresh) await refresh();
    };

    function renderEvidenceDelivery(job) {
      const rows = job.mapping || [];
      const filenames = ['证据册.pdf', '证据目录.docx', '证据目录.xlsx'];
      const links = filenames.map(name => {
        const index = job.artifacts.findIndex(item => item.name === name);
        if (index < 0) return '';
        return `<a class="button workflow-tool ${name === filenames[0] ? 'primary' : ''}" href="${base()}/${job.id}/artifacts/${index}?revision=${job.revision}" download data-save-work-product>${icon('download')}${esc(name.replace(/\.(\w+)$/, (_, ext) => ` ${ext.toUpperCase()}`))}</a>`;
      }).join('');
      const extra = job.artifacts.map((item, index) => !filenames.includes(item.name) ?
        `<a href="${base()}/${job.id}/artifacts/${index}?revision=${job.revision}" download>${esc(item.name)}</a>` : '').join('');
      return `<section class="evidence-delivery" aria-labelledby="evidenceDeliveryTitle">
        <header class="evidence-delivery-heading">
          <div><h2 id="evidenceDeliveryTitle">证据册已生成</h2><p class="note">${rows.length} 项证据 · ${rows.at(-1)?.end || 0} 页${job.plan_revision ? ` · 编排草稿第 ${job.plan_revision} 版` : ''}</p></div>
          ${job.plan_id ? `<button type="button" class="button" data-open-evidence-plan="${esc(job.plan_id)}">返回编排草稿</button>` : ''}
        </header>
        <div class="evidence-delivery-links">${links}</div>
        ${rows.length ? `<table class="evidence-delivery-table"><thead><tr><th scope="col">证据目录</th><th scope="col">编入页码</th></tr></thead><tbody>
          ${rows.map(row => `<tr><td><details><summary><span class="evidence-order-number">${String(row.number).padStart(2, '0')}</span><span>${esc(row.title)}${row.group ? `<small class="note">${esc(row.group)}</small>` : ''}</span></summary>
            ${row.purpose ? `<p>${esc(row.purpose)}</p>` : ''}
            ${row.source_mappings?.length ? `<ul class="note">${row.source_mappings.map(item => `<li title="${esc(item.path)}">${esc(evidenceLabel(item.path))} · 原件 ${esc(evidenceSourcePages(item.selected_pages))} → 册内第 ${item.start}${item.start !== item.end ? `–${item.end}` : ''} 页</li>`).join('')}</ul>` : ''}
          </details></td><td>${row.start}${row.start !== row.end ? `–${row.end}` : ''}</td></tr>`).join('')}
          </tbody></table>` : ''}
        ${extra ? `<details class="evidence-entry-options"><summary>内部核对文件</summary><div class="downloads">${extra}</div></details>` : ''}
      </section>`;
    }

    function evidenceSourcePages(pages = []) {
      const ranges = [];
      for (const page of pages) {
        const last = ranges.at(-1);
        if (last && page === last[1] + 1) last[1] = page;
        else ranges.push([page, page]);
      }
      return ranges.map(([first, last]) => first === last ? String(first) : `${first}–${last}`).join('、') + ' 页';
    }
    $('detail').addEventListener('click', async event => {
      const button = event.target.closest('[data-open-evidence-plan]');
      if (!button || workspace.busy) return;
      let plan = workspace.tasks.find(job => job.id === button.dataset.openEvidencePlan);
      if (!plan) {
        const caseId = workspace.caseId, active = workspace.job?.id;
        try { plan = await api(`${base(caseId)}/${button.dataset.openEvidencePlan}`); }
        catch (error) { if (workspace.caseId === caseId) toast(error.message); return; }
        if (workspace.caseId !== caseId || workspace.job?.id !== active) return;
      }
      openWorkspaceJob(plan);
      $('evidenceTitle').focus({preventScroll:true});
    });

    return {
      hide,
      reset,
      setBusy,
      captureEntries,
      hasUnsavedChanges: () => dirty,
      load: loadPlan,
      refresh: refreshOpenEvidencePlan,
      updateLayout,
      renderDelivery: renderEvidenceDelivery,
    };
  }

  window.StellaWorkflowEvidence = {create};
})();
