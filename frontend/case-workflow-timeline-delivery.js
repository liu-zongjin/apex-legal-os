(() => {
  'use strict';

  function create({ $, esc, icon, base, send, toast, busy, renderDetail, scrollBehavior, getJob, getFilters, isReviewDirty }) {
    const defaultFormats = ['pdf', 'svg', 'docx', 'xlsx', 'md'];
    let draft = null;
    let exportRecord = null;
    let formatsSelected = defaultFormats;
    let orientation = 'landscape';
    let previewPage = 1;
    let previewUrl = null;
    const pendingPreviews = new WeakSet();
    let deliveryOpen = false;
    let previewOpen = true;
    let versionsOpen = false;

    function beforeRender(newTimeline) {
      const previous = $('timelineDelivery');
      if (newTimeline) {
        deliveryOpen = false;
        previewOpen = true;
        versionsOpen = false;
        draft = null;
      } else if (previous) {
        deliveryOpen = previous.open;
        previewOpen = previous.querySelector('.export-preview').open;
        versionsOpen = previous.querySelector('.timeline-versions')?.open;
      }
    }

    function resetPage() { previewPage = 1; }

    function resetDraft() {
      resetPage();
      draft = null;
    }

    function clearExportRecord() { exportRecord = null; }

    function releasePreview() {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = null;
    }

    function open() {
      const panel = $('timelineDelivery');
      if (!panel) return;
      panel.open = true;
      loadExportPreview();
      panel.querySelector('summary').focus({preventScroll:true});
      panel.scrollIntoView({behavior:scrollBehavior(),block:'start'});
    }

    const timelineExportStyles = {
      axis: ['纵向时间轴', '按日期顺序阅读'],
      table: ['精简对照表', '逐项比较和打印'],
      cards: ['纪事卡片', '逐条呈现事件'],
      dual: ['双侧时间轴', '我方与其他来源分侧 · 仅 PDF']
    };
    function renderTimelineExport(job, visibleCount) {
      const {filter, party, category} = getFilters();
      const settings = draft || job.export_options || {style:'axis',include_evidence:true};
      const preview = `${base()}/${job.id}/timeline-preview?revision=${job.revision}&style=${settings.style}&include_evidence=${settings.include_evidence}&orientation=${orientation}&page=${previewPage}&filter=${encodeURIComponent(filter)}&party=${encodeURIComponent(party)}&category=${encodeURIComponent(category)}`;
      const record = exportRecord;
      const delivered = record?.jobId === job.id ? `<div class="timeline-export-done" role="status">${icon('check')}<span>已导出：${esc(record.name)}</span>${record.id ? '<button id="timelineExportFolder" class="button small" type="button">查看所在文件夹</button><button id="timelineDownloadCenter" class="button small" type="button">下载中心</button>' : ''}</div>` : '';
      const dual = settings.style === 'dual';
      const sketch = style => `<span class="style-sketch sketch-${style}" aria-hidden="true"><span class="sketch-paper"><i></i><i></i><i></i></span></span>`;
      return `
        ${delivered}
        <section class="timeline-export">
          <div class="timeline-export-settings">
            <h3>选择文件样式</h3>
            <div class="export-styles" role="group" aria-label="时间轴导出样式">
              ${Object.entries(timelineExportStyles).map(([key,[label,description]])=>`
                <button class="export-style" type="button" data-export-style="${key}" aria-pressed="${settings.style===key}">
                  ${sketch(key)}<span class="export-style-label"><strong>${label}</strong><span class="export-style-check">${icon('check')}</span></span><small>${description}</small>
                </button>`).join('')}
            </div>
            ${dual ? `<div class="timeline-format-controls" role="group" aria-label="页面方向"><strong>页面方向</strong>${[['landscape','横版'],['portrait','竖版']].map(([value,label])=>`<button type="button" class="button small" data-timeline-orientation="${value}" aria-pressed="${orientation===value}">${label}</button>`).join('')}</div><p class="note">双侧时间轴提供 PDF 格式。</p>` : `<div class="timeline-format-controls" role="group" aria-label="选择文件格式"><strong>选择文件格式</strong><button type="button" class="button small" id="timelineSelectAllFormats">全选格式</button>${[['pdf','PDF'],['svg','SVG'],['docx','Word'],['xlsx','Excel'],['md','Markdown']].map(([value,label])=>`<label><input type="checkbox" data-timeline-format="${value}" ${formatsSelected.includes(value)?'checked':''}> ${label}</label>`).join('')}</div>`}
            <label class="timeline-export-option"><input id="timelineEvidence" type="checkbox" ${settings.include_evidence?'checked':''}><span><strong>附上原文依据</strong><small>随文件保留出处与引句，Word 使用尾注。</small></span></label>
            <div class="timeline-export-submit"><p class="note">${job.delivery?.case_id===0?'未关联案件，生成后直接下载。':'生成文件自动保存到办案成果文件夹内的“时间轴成果”。'}<br>${dual ? `按当前筛选导出 ${visibleCount} 项已保存事件。` : '涵盖已保存且纳入时间轴的全部事件。'}</p><button id="saveTimeline" class="button primary" type="button">生成文件</button></div>
          </div>
          <details class="export-preview" ${previewOpen?'open':''}>
            <summary><span>${icon('document')}实际预览</span><span class="note">${dual ? 'PDF 分页预览' : '最多 8 项'} ${icon('chevron')}</span></summary>
            <div class="export-paper" tabindex="0" aria-label="滚动查看样式预览"><img data-preview-src="${esc(preview)}" data-dual="${dual}" alt="已保存事件的导出排版预览" hidden><p class="note preview-loading">正在加载预览…</p><p class="note preview-error" hidden>当前预览不可用，请确认材料和版本后重试。</p></div>${dual?`<div class="timeline-preview-pages"><button type="button" class="button small" id="timelinePreviewPrevious" disabled>上一页</button><span class="note" id="timelinePreviewPage">加载页数…</span><button type="button" class="button small" id="timelinePreviewNext" disabled>下一页</button></div>`:''}
          </details>
        </section>`;
    }
    function loadExportPreview() {
      const panel = $('timelineDelivery');
      const preview = panel?.querySelector('.export-preview');
      if (!panel?.open || !preview?.open) return;
      const image = preview.querySelector('img');
      if (image.hasAttribute('src') || pendingPreviews.has(image)) return;
      const loading = preview.querySelector('.preview-loading');
      const unavailable = preview.querySelector('.preview-error');
      loading.hidden = false;
      unavailable.hidden = true;
      const showFailure = () => { image.hidden = true; loading.hidden = true; unavailable.hidden = false; };
      image.onload = () => { image.hidden = false; loading.hidden = true; };
      image.onerror = showFailure;
      const job = getJob();
      if (!job?.delivery && image.dataset.dual !== 'true') {
        releasePreview();
        image.src = image.dataset.previewSrc;
        return;
      }
      pendingPreviews.add(image);
      const request = job.delivery ? window.StellaCaseTaskResults.generate(job.delivery,'preview',{
        ...getFilters(),...(draft || {style:'axis',include_evidence:true}),orientation,page:previewPage
      }) : fetch(image.dataset.previewSrc, {cache:'no-store'});
      request.then(response => {
        if (!response.ok) throw Error('预览不可用');
        const pages = Number(response.headers.get('X-Timeline-Pages')) || 1;
        return response.blob().then(blob => ({blob,pages}));
      }).then(({blob,pages}) => {
        if (!image.isConnected) return;
        releasePreview();
        previewUrl = URL.createObjectURL(blob);
        image.src = previewUrl;
        if (image.dataset.dual !== 'true') return;
        $('timelinePreviewPage').textContent = `第 ${previewPage} / ${pages} 页`;
        $('timelinePreviewPrevious').disabled = previewPage <= 1;
        $('timelinePreviewNext').disabled = previewPage >= pages;
      }).catch(() => {
        if (image.isConnected) showFailure();
      }).finally(() => pendingPreviews.delete(image));
    }
    function renderTimelineDelivery(job, visibleCount) {
      const links = (items, revision) => items.map((row,index)=>({row,index})).filter(({row})=>!row.name.endsWith('.json')).map(({row,index})=>`
        <a href="${base()}/${job.id}/artifacts/${index}?revision=${revision}" download="${esc(row.name)}" title="${esc(row.name)}" data-save-work-product>
          <span class="file-format" data-format="${esc(row.name.split('.').pop().toUpperCase())}" aria-hidden="true"></span><span>${esc(row.name)}</span>${icon('download')}
        </a>`).join('');
      const history = (job.versions || []).filter(version => version.revision !== job.revision);
      return `<details id="timelineDelivery" class="timeline-delivery" ${deliveryOpen?'open':''}>
        <summary>${icon('download')}<span>导出时间轴</span>${icon('chevron')}</summary>
        ${renderTimelineExport(job, visibleCount)}
        <div class="timeline-delivery-heading"><h3>时间轴历史成果</h3><span class="note">当前成果版本：${job.revision} · ${timelineExportStyles[job.export_options?.style || 'axis'][0]}</span></div>
        <div class="downloads">${links(job.artifacts,job.revision)}</div>
        ${history.length?`<details class="timeline-versions" ${versionsOpen?'open':''}><summary>${icon('chevron')}历史成果版本</summary>${history.map(version=>`<p class="note">第 ${version.revision} 版</p><div class="downloads">${links(version.artifacts,version.revision)}</div>`).join('')}</details>`: ''}
      </details>`;
    }

    function findAction(target) {
      return target.closest('#timelineDownloadCenter,#timelineExportFolder,#saveTimeline,[data-export-style],' +
        '[data-timeline-orientation],#timelineSelectAllFormats,#timelinePreviewPrevious,#timelinePreviewNext');
    }

    async function handleClick(button) {
      if (button.id === 'timelineDownloadCenter') {
        window.ApexDownloads?.openCenter();
        return true;
      }
      if (button.id === 'timelineExportFolder') {
        if (exportRecord) {
          try { await send(`/api/download-center/records/${encodeURIComponent(exportRecord.id)}/open`, 'POST', {}); }
          catch (error) { toast(error.message); }
        }
        return true;
      }
      if (button.id === 'timelinePreviewPrevious' || button.id === 'timelinePreviewNext') {
        previewPage += button.id === 'timelinePreviewNext' ? 1 : -1;
        renderDetail();
        return true;
      }
      if (button.id === 'timelineSelectAllFormats') {
        formatsSelected = defaultFormats;
        renderDetail();
        $('timelineSelectAllFormats')?.focus({preventScroll:true});
        return true;
      }
      if (button.dataset.timelineOrientation) {
        orientation = button.dataset.timelineOrientation;
        resetPage();
        renderDetail();
        $('detail').querySelector(`[data-timeline-orientation="${orientation}"]`)?.focus({preventScroll:true});
        return true;
      }
      if (button.dataset.exportStyle) {
        resetPage();
        draft = {...(draft || getJob().export_options || {include_evidence:true}), style:button.dataset.exportStyle};
        renderDetail();
        $('detail').querySelector(`[data-export-style="${button.dataset.exportStyle}"]`)?.focus({preventScroll:true});
        return true;
      }
      if (isReviewDirty()) {
        toast('请先保存或撤销事件修改，再生成文件');
        return true;
      }
      const job = getJob();
      const {filter, party, category} = getFilters();
      const settings = draft || job.export_options || {style:'axis',include_evidence:true};
      const formats = settings.style === 'dual' ? ['pdf'] : formatsSelected;
      if (!formats.length) { toast('请至少选择一种文件格式'); return true; }
      busy(true);
      try {
        if (job.delivery?.case_id===0) {
          for (const fmt of formats) {
            const name=settings.style==='dual'?'双侧时间轴.pdf':job.artifacts.find(item=>item.name.endsWith('.'+fmt)).name;
            await window.StellaCaseTaskResults.download(job,name,{...settings,orientation,filter,party,category});
          }
          return true;
        }
        const result = await send(`${base()}/${job.id}/timeline-export-files`, 'POST', {
          revision: job.revision, style: settings.style, include_evidence: settings.include_evidence,
          orientation, formats, filter, party, category,
        });
        if (getJob()?.id !== job.id) return true;
        const records = result.records || [];
        const folder = records[0]?.path?.split('/').slice(0,-1).join('/') || '时间轴成果';
        exportRecord = {jobId:job.id,id:records.find(row=>row.id)?.id,name:records.map(row=>row.name).join('、')};
        renderDetail();
        toast(`已保存 ${records.length} 个文件到 ${folder}${records.some(row=>row.warning) ? '。部分下载中心记录暂未登记' : ''}`);
      } catch(error) { toast(error.message); } finally { busy(false); }
      return true;
    }

    function handleInput(event) {
      if (event.target.matches('[data-timeline-format]')) {
        const format = event.target.dataset.timelineFormat;
        const selected = new Set(formatsSelected);
        if (event.target.checked) selected.add(format);
        else selected.delete(format);
        formatsSelected = [...selected];
        return true;
      }
      if (event.target.id === 'timelineEvidence') {
        resetPage();
        draft = {...(draft || getJob().export_options || {style:'axis'}), include_evidence:event.target.checked};
        renderDetail();
        $('timelineEvidence')?.focus({preventScroll:true});
        return true;
      }
      return false;
    }

    return {
      beforeRender, resetPage, resetDraft, clearExportRecord, releasePreview, open,
      render: renderTimelineDelivery, loadPreview: loadExportPreview, findAction, handleClick, handleInput,
    };
  }

  window.StellaTimelineDelivery = {create};
})();
