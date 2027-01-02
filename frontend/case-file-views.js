/* The directory owns disk paths, clipboard and AI selection. These views only
   own organizer IDs, scoped to one completed result and its revision. */
(() => {
  'use strict';
  if (archivePicker || !caseId) return;
  const base = `/api/case-manager/cases/${caseId}/organizer/views`;
  const groupGlyph = CaseDirectory.glyph;
  const fields = {stages:'阶段', parties:'当事人', kinds:'材料性质', specials:'专项程序'};
  const nav = $('cfvNav'), fileList = $('cfvFiles'), groupList = $('cfvGroups');
  const fileFilter = $('cfvFindFile'), filePrompt = fileFilter.placeholder;
  const selected = new Set(), groupSearch = new Map();
  const maxEdit = 2000;
  let view = 'disk', listedView, group = null, reviewing = false;
  let catalog, target, groups = new Map(), items = new Map(), visible = [], current;
  let loading, saving = false, dirty = false, drag, preview, previewRequest;
  let diskPath = '', diskQuery = '', incomingPath = '', beforeReview;
  const fold = value => value.trim().normalize('NFC').toLowerCase();
  const post = body => ({method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  const isCopy = () => !!target?.copy;
  const source = () => isCopy() ? '副本' : '原件';
  const label = value => value === null ? (view === 'specials' && groups.get(null)?.length !== items.size ? '全部专项材料' : '全部文件')
    : view === 'events' && value === '?' ? '未见明确日期' : value ||
      ({events:'日期待核',parties:'未关联当事人',specials:'无专项标记'}[view] || '未分类');
  const eventLine = e => [e.date || '日期待核', e.estimated && '推定', e.label].filter(Boolean).join(' · ');
  function dateCounts(events) {
    const markers = events.filter(e => e.marker).length;
    return [events.length > markers && `${events.length-markers} 次事件`, markers && `${markers} 条日期线索`].filter(Boolean).join(' · ');
  }
  const preferenceKey = StellaOrganizer.preferenceKey(caseId);
  function remember() {
    if (!catalog?.batch || catalog.error) return;
    try { localStorage.setItem(preferenceKey, JSON.stringify({batch:catalog.batch,view})); } catch {}
  }
  const unique = labels => [...new Set(labels.filter(Boolean))];
  const active = () => view !== 'disk';
  const searchTerms = new WeakMap();
  const groupScroll = StellaFileScroll.attach(groupList, {
    height:42, pinFirst:true, row:groupRow, key:key => key, focus:'button'
  });
  const fileScroll = StellaFileScroll.attach(fileList, {
    height:58, row:fileRow, key:item => item.id, focus:'.apf-open, .apf-check',
    after:row => { row.draggable = !!fields[view]; }
  });

  // With a short or narrow viewport the inspector covers both lists.
  // Do not allow hidden checkboxes underneath it to receive keyboard input.
  const panes = $('cfvPanes');
  const overlay = matchMedia('(max-width:560px), (max-width:890px) and (max-height:640px)');
  function syncInspector(focus = false) {
    const covered = !!current && overlay.matches && panes.classList.contains('inspecting');
    const under = document.activeElement?.closest('.cfv-pane');
    for (const pane of panes.querySelectorAll('.cfv-pane')) pane.inert = covered;
    if (covered && active() && (focus || under)) $('cfvCollapse').focus({preventScroll:true});
  }
  overlay.addEventListener('change', () => syncInspector());

  function clearPreview() {
    panes.classList.remove('inspecting','has-file');
    syncInspector();
    previewRequest?.abort();
    previewRequest = preview = current = null;
    $('cfvPreview').replaceChildren();
  }

  // Reviewing the checkmarks starts with the complete cross-group set.
  // Searching that set must not overwrite the original list's search.
  function reviewSelection(on) {
    if (on === reviewing) return;
    if (on) beforeReview = {query:fileFilter.value, top:fileList.scrollTop, group, view};
    fileFilter.value = on ? '' : beforeReview.query;
    fileFilter.placeholder = on ? '在已选文件中搜索' : filePrompt;
    fileFilter.setAttribute('aria-label',fileFilter.placeholder);
    reviewing = on;
    if (!on) {
      const prior = beforeReview;
      beforeReview = null;
      if (prior.view === view && prior.group === group) return prior.top;
    }
  }

  function clearResult() {
    clearPreview();
    catalog = target = null;
    selected.clear();
    groups.clear();
    items.clear();
    visible = [];
    reviewSelection(false);
    group = null;
    listedView = null;
    endDrag();
    groupScroll.clear();
    fileScroll.clear();
    for (const id of ['cfvName', 'cfvInfo', 'cfvTotal', 'cfvTarget', 'cfvHint']) $(id).replaceChildren();
  }

  function showView() {
    document.documentElement.classList.toggle('cfv-active', active());
    document.querySelectorAll('.cfv-only').forEach(el => el.hidden = !active());
    nav.querySelectorAll('[data-view]').forEach(button =>
      button.setAttribute('aria-pressed', String(button.dataset.view === view)));
    $('cfvFindGroup').value = groupSearch.get(view) || '';
  }

  let requested = window.frameElement?.stellaOrganizerView ||
    (params.has('view') && {caseId,view:params.get('view'),target:params.get('target') || '',explicit:!params.has('target')});
  if (window.frameElement) delete window.frameElement.stellaOrganizerView;
  function openResult(request) {
    if (request?.caseId !== caseId || !(request.view === 'events' || Object.hasOwn(fields,request.view)) ||
        request.target !== '' && !/^(original|copy-[a-f0-9]{24})$/.test(request.target)) return;
    if (nav.hidden || !ApexLifecycle.active) { requested = request; return; }
    requested = null;
    if (saving || state.busy || state.rename || $('dialogMask').classList.contains('show') ||
        $('previewMask').classList.contains('show')) return notify('请先完成当前操作，再切换文件视图');
    endDrag();
    clearPreview();
    reviewSelection(false);
    group = null;
    groupSearch.delete(request.view);
    fileFilter.value = incomingPath = '';
    view = request.view;
    showView();
    startEvents();
    nav.querySelector('[aria-pressed=true]').focus({preventScroll:true});
    load(request.target, true, false, request);
    if (request.automatic) notify('已打开多维文件管理，可在「整理记录」核对目录或撤销');
  }
  let initialCheck;
  async function openLatest() {
    if (initialCheck || !ApexLifecycle.active || nav.hidden || active() || requested) return;
    const check = initialCheck = new AbortController();
    try {
      const {last_view:last} = await api(base.replace(/views$/, 'home?brief=true'), {cache:'no-store',signal:check.signal});
      if (!last || check !== initialCheck || check.signal.aborted || active() || requested || state.active ||
          state.selected.size || state.busy || state.rename || $('fileSearch').value || state.columns.length !== 1 ||
          document.body.classList.contains('organizer-route') || !ApexLifecycle.active) return;
      const choice = StellaOrganizer.preferredView(caseId,last.id,true);
      if (choice !== 'disk') openResult({caseId,view:choice,target:last.target});
    } catch (error) {
      if (!check.signal.aborted) console.warn('无法读取上次文件视图，保留实际目录', error.message);
    }
  }
  function ready() {
    if (!state.binding?.bound || !state.columns.length) return;
    nav.hidden = $('cfvOrganize').hidden = $('cfvHistory').hidden = false;
    if (requested) openResult(requested);
    else openLatest();
  }
  function reset() {
    initialCheck?.abort();
    initialCheck = null;
    loading?.abort();
    loading = null;
    clearResult();
    view = 'disk';
    dirty = false;
    groupSearch.clear();
    incomingPath = diskPath = diskQuery = fileFilter.value = '';
    nav.hidden = $('cfvOrganize').hidden = $('cfvHistory').hidden = true;
    showView();
  }
  window.StellaFileViews = {reset, ready, openResult};

  function switchView(next, location) {
    initialCheck?.abort();
    if (view === next || saving || state.busy || state.rename || $('dialogMask').classList.contains('show')) return;
    const fromDisk = !active();
    view = next;
    remember();
    endDrag();
    document.querySelector('.menu')?.remove();
    showView();
    if (!active()) {
      loading?.abort();
      loading = null;
      if (location) displayOriginal(location);
      else refreshColumns();
      startEvents();
      return;
    }
    if (fromDisk) {
      startEvents();
      const path = state.active && !state.active.is_directory ? state.active.path : '';
      if (path !== diskPath || $('fileSearch').value !== diskQuery) reviewSelection(false);
      if (path !== diskPath) incomingPath = path;
      diskPath = path;
      if ($('fileSearch').value !== diskQuery) {
        diskQuery = $('fileSearch').value;
        fileFilter.value = diskQuery;
      }
      return load();
    }
    if (target && !catalog.error) buildGroups(true);
  }

  function showStatus(message) {
    $('cfvPanes').hidden = !!message;
    $('cfvEmpty').hidden = !message;
    $('cfvEmpty').textContent = message;
    if (message && !target && !loading) {
      const box = document.createElement('div');
      box.className = 'cfv-guide';
      box.innerHTML = groupGlyph('disk')+'<strong>'+esc(message)+'</strong>';
      if (message.includes('完成案件文件夹整理')) {
        const go = document.createElement('button');
        go.className = 'btn';
        go.textContent = '先看看整理方案';
        go.onclick = () => $('cfvOrganize').click();
        box.append(go);
      }
      $('cfvEmpty').replaceChildren(box);
    }
    $('cfvTarget').hidden = !target;
    $('cfvRefresh').disabled = !!loading || saving;
    $('cfvTarget').disabled = !!loading || saving;
    updateSelection();
  }

  async function load(id = target?.id, forcePreview = false, reconcile = false, opening = null) {
    if (!active() || saving || !ApexLifecycle.active || $('dialogMask').classList.contains('show')) {
      dirty = true;
      return;
    }
    dirty = false;
    loading?.abort();
    const request = loading = new AbortController();
    const switching = id !== target?.id;
    if (switching) clearResult();
    showStatus(target && !catalog.error ? '' : '正在读取整理结果…');
    let data;
    try {
      data = reconcile && id === 'original' && catalog && !catalog.error
        ? await api(base + '/refresh', {...post({target:id,revision:catalog.revision}),signal:request.signal})
        : await api(base + (id ? '?' + new URLSearchParams({target:id}) : ''),
          {signal:request.signal, cache:'no-store'});
    } catch (error) {
      if (request !== loading) return;
      loading = null;
      clearResult();
      showStatus(error.message + '，请刷新重试。');
      return;
    }
    if (request !== loading) return;
    loading = null;
    if (opening?.target && data.target !== id) {
      clearResult();
      return showStatus('这份整理结果已不可用，请核对整理记录。');
    }
    if (id && !data.target && data.targets.length) return load('',true);
    // Only the hub opens the default view with an empty target. Wait for its
    // actual batch before restoring a preference. Explicit shortcuts win.
    if (opening?.target === '' && !opening.explicit && opening.view === 'kinds' && view === opening.view) {
      view = StellaOrganizer.preferredView(caseId,data.batch);
      groupSearch.delete(view);
      showView();
    }
    acceptResult(data, forcePreview);
  }

  function acceptResult(data, forcePreview = false) {
    const next = data.targets.find(entry => entry.id === data.target);
    if (!next) {
      clearResult();
      showStatus('完成案件文件夹整理后，即可按时间、阶段等查看文件。');
      return;
    }
    if (next.id !== target?.id || data.error) clearResult();
    target = next;
    catalog = data;
    remember();
    items = new Map(data.items.map(item => [item.id, item.links
      ? {...item,submitters:item.parties,parties:item.links} : item]));
    for (const id of selected) if (!items.has(id)) selected.delete(id);
    if (!selected.size) reviewSelection(false);
    const prior = current, chosen = incomingPath && !isCopy()
      ? [...items.values()].find(item => item.path === incomingPath) : items.get(prior?.id);
    incomingPath = '';
    if (forcePreview || chosen?.id !== prior?.id || prior?.path !== chosen?.path ||
        prior?.size !== chosen?.size || prior?.available !== chosen?.available) clearPreview();
    if (chosen && current !== chosen && chosen.id !== prior?.id) panes.classList.add('inspecting');
    current = chosen;
    $('cfvTarget').innerHTML = data.targets.map(result =>
      `<option value="${esc(result.id)}">${esc(result.label)}</option>`).join('');
    $('cfvTarget').value = target.id;
    $('cfvTarget').title = $('cfvTarget').selectedOptions[0].textContent;
    const count = dateCounts([...items.values()].flatMap(item => item.events));
    $('cfvTotal').textContent = `${isCopy() ? '副本' : '全案'} ${items.size} 份` + (count ? ' · ' + count : '');
    $('cfvTotal').title = '文件按身份去重。文件名和系统归档日期单列，不计入收件或提交次数。';
    if (data.error) {
      clearPreview();
      return showStatus(data.error + '。可切换整理结果，或恢复目录后刷新。');
    }
    showStatus(items.size ? '' : '本次整理暂无可浏览文件。');
    buildGroups(listedView !== view, prior?.id !== current?.id);
  }

  // A date can contain several events for one file. Each group lists that file once.
  function keysOf(item) {
    const keys = view === 'events' ? [...new Set(item.events.map(e => e.date || ''))] : unique(item[view]);
    return keys.length ? keys : [view === 'events' ? '?' : ''];
  }

  function buildGroups(changedView, changedFile = false) {
    listedView = view;
    endDrag();
    const ordered = [...items.values()];
    if (view === 'events') {
      const firstDate = item => item.events.find(event => event.date)?.date || '9999-99-99';
      ordered.sort((a,b) => firstDate(a).localeCompare(firstDate(b)));
    }
    const special = view === 'specials' ? ordered.filter(item => item.specials.length) : [];
    if (changedView && special.length && !reviewing && current && !current.specials.length) clearPreview();
    groups = new Map([[null, special.length ? special : ordered]]);
    for (const item of ordered) {
      for (const key of keysOf(item)) {
        if (!groups.has(key)) groups.set(key, []);
        groups.get(key).push(item);
      }
    }
    const regroup = changedView || !groups.has(group) || (!reviewing && current && !groups.get(group).includes(current));
    if (regroup) {
      group = current ? keysOf(current)[0] : null;
    }
    renderGroups(regroup || changedFile, changedView);
    renderFiles(regroup || changedFile, changedView);
    inspect(current);
  }

  function groupRow(key) {
    const count = groups.get(key).length;
    return `<button ${key === null ? '' : `data-key="${esc(key)}"`} aria-pressed="${!reviewing && key === group}"
      title="${esc(label(key))} · ${count} 份">${groupGlyph(key === null ? 'all' : view)}<span>${esc(label(key))}</span><small>${count}</small></button>`;
  }

  function renderGroups(follow = false, reset = false) {
    if (!groups.size) return;
    const query = fold($('cfvFindGroup').value);
    const keys = [...groups.keys()].filter(key => key !== null && fold(label(key)).includes(query));
    if (view === 'events') keys.sort((a,b) => (a || '~') < (b || '~') ? -1 : 1);
    if (['kinds','specials','parties'].includes(view)) keys.sort((a,b) =>
      Number(!a) - Number(!b) || groups.get(b).length - groups.get(a).length || a.localeCompare(b,'zh-CN',{numeric:true}));
    if (view === 'stages') keys.sort(StellaOrganizer.compareStages);
    const title = `${fields[view] || '日期'} · ${keys.filter(k => k && k !== '?').length} 组`;
    $('cfvGroupTitle').textContent = title;
    $('cfvGroupTitle').title = title;
    groupScroll.render([null,...keys], {reset, follow:follow ? keys.indexOf(group)+1 : undefined});
    if (!keys.length && query) groupList.insertAdjacentHTML('beforeend','<div class="empty">未找到分组</div>');
  }

  function details(item) {
    if (!item.available) return '位置待核 · ' + item.path;
    if (view === 'events') {
      return item.events.filter(event => group === null || reviewing || (event.date || '') === group)
        .map(eventLine).join(' / ') || '未见明确日期 · ' + (parentPath(item.path) || '案件根目录');
    }
    if (view === 'parties' && item.link_reason) return item.link_reason + ' · ' + (parentPath(item.path) || '案件根目录');
    return parentPath(item.path) || '案件根目录';
  }

  function fileRow(item) {
    const detail = details(item);
    return ApexFilePicker.row(item, {
      column:true, openable:true, checked:selected.has(item.id), detail,
      openLabel:'查看 ' + item.name, title:item.path + '\n' + detail,
      data:{id:item.id, unavailable:!item.available, selected:current === item}
    });
  }

  function renderFiles(follow = false, reset = false, top) {
    if (!groups.size) return;
    const query = fold(fileFilter.value);
    const pool = reviewing ? [...selected].map(id => items.get(id)) : groups.get(group);
    visible = query ? pool.filter(item => {
      if (!searchTerms.has(item)) {
        const terms = [item.path, item.name, ...Object.keys(fields).flatMap(field => item[field]),
          item.link_reason, ...item.events.map(eventLine)];
        searchTerms.set(item,fold(terms.join('\n')));
      }
      return searchTerms.get(item).includes(query);
    }) : pool;
    const dates = view === 'events' && dateCounts(visible.flatMap(item =>
      item.events.filter(e => reviewing || group === null || (e.date || '') === group)));
    const events = dates ? ' / ' + dates : '';
    const shown = reviewing && query ? `匹配 ${visible.length} / ${selected.size}` : visible.length;
    const count = `${reviewing ? '已选文件' : label(group)} · ${shown} 份${events}`;
    $('cfvCount').textContent = count;
    $('cfvCount').title = count;
    fileScroll.render(visible, {reset, top, follow:follow ? visible.indexOf(current) : undefined,
      empty:'<div class="empty">没有匹配的文件</div>'});
    if (current && !visible.includes(current)) inspect(null);
    else updateSelection();
  }

  function updateSelection() {
    const busy = saving || !!loading || !!catalog?.error;
    const n = selected.size;
    $('cfvBatch').hidden = !n;
    $('cfvTask').hidden = isCopy();
    $('cfvInFolder').hidden = target?.id !== 'original' || isCopy();
    $('cfvInFolder').disabled = busy || !current?.available;
    $('cfvOpenSelected').disabled = $('cfvTask').disabled = $('cfvExport').disabled = !n || busy;
    $('cfvSelected').textContent = reviewing ? '返回分组' : `已选 ${n} 份`;
    $('cfvSelected').title = reviewing ? '返回原来的文件列表和搜索结果' : `查看跨组勾选的 ${n} 份文件`;
    $('cfvSelected').setAttribute('aria-pressed',String(reviewing));
    $('cfvSelected').disabled = $('cfvClear').disabled = !n || busy;
    $('cfvEdit').disabled = busy || (!n && !current);
    $('cfvEdit').textContent = n ? `编辑 ${n} 份分类` : '编辑分类';
    $('cfvUndo').disabled = busy || !catalog?.can_undo;
    $('cfvSelectAll').disabled = busy || !visible.length;
    $('cfvSelectAll').textContent = visible.length && visible.every(item => selected.has(item.id))
      ? reviewing && selected.size > visible.length ? '取消匹配项' : '取消全选' : '全选';
    $('cfvSelectAll').title = `包括滚动后可见的文件，共 ${visible.length} 份`;
    $('cfvHint').textContent = !target || catalog.error ? '' : n ? '可跨组勾选，点击已选数量核对范围'
      : view === 'parties' ? '关联依据见文件详情，关联当事人不代表由其提交'
      : view === 'specials' ? '只按明确的专项线索分组，普通材料可在「材料性质」中查看'
      : fields[view] ? '拖到分组可增加分类，已有分类保留' : '文件名、归档与实际事件分列，推定年份需核实';
  }

  function syncChecks() {
    if (reviewing) {
      const top = selected.size ? undefined : reviewSelection(false);
      renderGroups();
      renderFiles(false,false,top);
    } else {
      for (const box of fileList.querySelectorAll('.apf-check')) box.checked = selected.has(box.closest('.apf-row').dataset.id);
      updateSelection();
    }
  }

  function toggleSelection(rows, checked) {
    const ids = rows.map(item => item.id);
    const count = ids.reduce((n,id) => n + Number(!selected.has(id)), selected.size);
    if (checked && count > maxEdit) notify(`一次最多编辑 ${maxEdit} 份，请缩小筛选范围`);
    else for (const id of ids) checked ? selected.add(id) : selected.delete(id);
    syncChecks();
  }

  function inspect(item, opened = false) {
    const same = current === item;
    if (current !== item) clearPreview();
    current = item;
    panes.classList.toggle('has-file',!!item);
    if (!same || opened || !item) panes.classList.toggle('inspecting',!!item);
    syncInspector(opened);
    for (const row of fileList.querySelectorAll('[data-id]')) row.dataset.selected = String(row.dataset.id === item?.id);
    const title = item ? `${source()} · ${item.name}` : '快速查看';
    $('cfvName').textContent = $('cfvName').title = title;
    $('cfvOpen').textContent = '打开' + source();
    $('cfvReveal').textContent = '定位' + source();
    $('cfvOpen').disabled = $('cfvReveal').disabled = !item?.available;
    $('cfvExpand').disabled = !preview || preview.preview_kind === 'unsupported';
    updateSelection();
    if (!item) {
      $('cfvInfo').replaceChildren();
      $('cfvPreview').innerHTML = '<div class="cfv-guide">'+groupGlyph('eye')+'<strong>点文件名预览</strong>勾选多份文件，可一起编辑分类</div>';
      return;
    }
    const lines = [['实际位置', item.path], ['大小', formatSize(item.size)],
      ...Object.entries(fields).map(([key,caption]) => [caption,item[key].join('、')]),
      ['关联依据',item.link_reason], ['来源标注', item.submitters?.filter(s=>s!=='来源待核').join('、')],
      ...item.events.map(event => [event.marker ? '日期线索' : '事件',eventLine(event)])];
    $('cfvInfo').innerHTML = '<dl>' + lines.filter(([,value]) => value).map(([caption,value]) =>
      `<dt>${esc(caption)}</dt><dd>${esc(value)}</dd>`).join('') + '</dl>';
    if (!item.available) $('cfvPreview').textContent = '文件位置待核，请刷新或检查实际目录。';
    else if (!preview && !previewRequest) loadPreview(item);
  }

  async function loadPreview(item) {
    const request = previewRequest = new AbortController();
    $('cfvPreview').textContent = '正在生成预览…';
    try {
      const query = new URLSearchParams({target:target.id, id:item.id});
      const result = await api(base + '/preview?' + query, {signal:request.signal, cache:'no-store'});
      if (request !== previewRequest) return;
      preview = result;
      renderFilePreview($('cfvPreview'),result,item);
      $('cfvExpand').disabled = result.preview_kind === 'unsupported';
    } catch (error) {
      if (request === previewRequest) $('cfvPreview').textContent = error.message;
    } finally {
      if (request === previewRequest) previewRequest = null;
    }
  }

  function expandPreview() {
    if (!preview || !current) return;
    $('previewTitle').textContent = source() + ' · ' + current.name;
    $('previewMask').classList.add('show');
    $('previewMask').setAttribute('aria-hidden','false');
    renderFilePreview($('previewBody'), preview,current);
    $('previewClose').focus();
  }

  async function openFile(action) {
    if (!current?.available || loading || saving) return;
    try {
      await api(base + '/' + action, post({target:target.id, id:current.id}));
    } catch (error) {
      notify(error.message);
    }
  }

  async function findOriginal() {
    if (loading || saving || !current?.available || target?.id !== 'original' || isCopy()) return;
    const item = current, snapshot = catalog, request = loading = new AbortController();
    const selection = {target:target.id, revision:snapshot.revision, ids:[item.id]};
    const stale = () => request !== loading || current !== item || catalog !== snapshot || !active();
    const changed = '文件位置或版本已变化，请刷新后重新核对';
    async function verify() {
      const result = await api(base + '/selection', {...post(selection),signal:request.signal});
      const file = result.files?.[0];
      if (result.files?.length !== 1 || file.id !== item.id || file.path !== item.path) throw new Error(changed);
    }
    showStatus('');
    try {
      await verify();
      const parts = item.path.split('/');
      if (parts.some(part => !part || part === '.' || part === '..')) throw new Error(changed);
      const columns = [];
      let directory = '', file;
      for (const part of parts) {
        if (stale()) return;
        const data = await readColumn(directory,request.signal);
        const path = directory ? directory + '/' + part : part;
        file = data.items.find(row => row.path === path);
        if (data.path !== directory || !file || file.is_symlink ||
            file.is_directory !== (path !== item.path)) throw new Error(changed);
        columns.push({path:directory,folderFinderTags:data.folder_finder_tags || [],items:data.items});
        directory = path;
      }
      // Reading a deep directory can take time. Recheck the exact version before
      // committing the new columns, without ever selecting the parent folders.
      if (stale()) return;
      if (file.size !== item.size) throw new Error(changed);
      await verify();
      if (!stale()) switchView('disk',{columns,file});
    } catch (error) {
      if (!stale()) notify(error.message);
    } finally {
      if (request === loading) {
        loading = null;
        showStatus('');
      }
    }
  }

  function displayOriginal({columns,file}) {
    clearTimeout(scheduleSearch.timer);
    state.searchQuery = $('fileSearch').value = diskQuery = '';
    state.searchResults = [];
    state.searchTruncated = false;
    state.columns = columns;
    $('appIcon').innerHTML = finderFolderIcon(columns[0].folderFinderTags);
    state.active = file;
    state.selected.clear();
    state.selected.set(file.path,file);
    diskPath = file.path;
    state.selectionAnchor = {scope:'column:' + parentPath(file.path),path:file.path};
    renderColumns();
    CaseDirectory.reveal(file.path);
    requestAnimationFrame(() => {
      if (active() || state.active !== file) return;
      const row = $('columns')?.querySelector('.file-row.active');
      if (row?.dataset.path !== file.path) return;
      row.tabIndex = -1;
      row.focus({preventScroll:true});
      row.scrollIntoView({block:'nearest',inline:'nearest'});
    });
  }

  async function exportSelection(selection) {
    const name = `案件${source()}（${selection.ids.length}份）.zip`;
    const response = await ApexDownloads.fetch(base + '/export', post(selection),
      {case_id:caseId, source:'案件文件', category:'case', name});
    if (!response.ok) {
      const error = await response.json().catch(() => ({}));
      throw new Error(error.detail?.message || error.detail || '导出失败，请刷新后重试');
    }
    const url = ApexDownloads.objectURL(await response.blob());
    ApexDownloads.downloadURL(url,name);
  }

  async function taskDraft(selection, rows) {
    const result = await api(base + '/selection',post(selection));
    const paths = rows.map(row => row.path);
    const invalid = paths.some(path => path.length > 2048 || path === '__CASE_ROOT__' ||
      /[\\:\x00-\x1f]/.test(path) || path.split('/').some(part => !part || /^\s|^\.|^~\$|\s$/.test(part)));
    if (invalid || new Set(paths).size !== rows.length || result.files.length !== rows.length ||
        result.files.some(row => !row.ai_supported || !selection.ids.includes(row.id) || row.path !== items.get(row.id)?.path) ||
        new Set(result.files.map(row => row.id)).size !== rows.length) {
      throw new Error('文件位置、身份或格式不符合任务要求，请核对已选原件。');
    }
    if (!ApexLifecycle.active || parent === window) throw new Error('请在 Stella 的案件文件页发起 AI 任务');
    const draft = {kind:'custom', limited:true, caseId, caseTitle:suppliedTitle, paths};
    parent.postMessage({type:'apex:workbuddy-draft',version:1,draft},location.origin);
  }

  function batchDialog(button, action) {
    const ids = [...selected];
    if (!ids.length || loading || saving) return;
    const rows = ids.map(id => items.get(id));
    if (rows.some(row => !row.available)) return notify('所选文件中有位置待核的材料，请先检查');
    if (action === 'task') {
      if (isCopy()) return;
      if (ids.length > 200) return notify('AI 任务一次最多加入 200 份原件，请缩小选择范围');
      if (rows.some(row => !row.ai_supported)) return notify('部分文件格式不支持 AI 任务，请核对已选文件');
    }
    const selection = {ids, target:target.id, revision:catalog.revision};
    const text = {
      open:'将依次使用系统默认应用打开以下文件。',
      export:'仅将以下文件打包为 ZIP，保存到本机下载中心。压缩包最大 500 MB。',
      task:'仅将以下原件预填到 AI 任务中心。发送前仍需确认授权范围。'
    };
    showDialog({
      title:`${button.textContent} · ${ids.length} 份${source()}`, text:text[action],
      body:`<div id="cfvBatchList" class="ocr-list" data-trigger="${button.id}">${esc(rows.map(row => row.path).join('\n'))}</div>`,
      confirm:action === 'task' ? '预填任务' : button.textContent
    });
    const list = $('cfvBatchList');
    $('dialogConfirm').onclick = async () => {
      $('dialogConfirm').disabled = true;
      if (action === 'open') $('dialogCancel').textContent = '停止打开';
      else $('dialogCancel').disabled = true;
      let opened = 0;
      try {
        if (action === 'export') await exportSelection(selection);
        else if (action === 'task') await taskDraft(selection,rows);
        else for (const id of ids) {
          if (!list.isConnected) break;
          $('dialogConfirm').textContent = `打开 ${opened + 1} / ${ids.length}`;
          await api(base + '/open', post({target:selection.target,id}));
          opened++;
        }
      } catch (error) {
        notify((opened ? `已打开 ${opened} 份。` : '') + error.message);
      } finally {
        if (list.isConnected) {
          $('dialogCancel').disabled = false;
          closeDialog();
        }
      }
    };
    $('dialogCancel').focus();
  }

  // The dialog snapshots exactly which documents and revision the user saw.
  // A replace/remove only touches members of the named former classification.
  function editDialog() {
    if (saving || loading || !target) return;
    const rows = selected.size ? [...selected].map(id => items.get(id)) : current ? [current] : [];
    if (!rows.length) return;
    const revision = catalog.revision;
    const outside = selected.size - visible.filter(item => selected.has(item.id)).length;
    showDialog({
      title: `编辑 ${rows.length} 份${source()}的分类`,
      text: (rows.length === 1 ? rows[0].name + '。' : '') +
        (outside ? `其中 ${outside} 份在当前列表之外。` : '') +
        '只改所选分类，其余分类和磁盘文件保持不变。',
      body: `<div id="cfvEditFields" class="settings-menus" data-settings-choices>
        <label>分类维度<select id="cfvField">${Object.entries(fields).map(([key,name]) =>
          `<option value="${key}">${name}</option>`).join('')}</select></label>
        <label>操作<select id="cfvAction">
          <option value="add">增加分类</option><option value="replace">更正分类</option><option value="remove">移除分类</option>
        </select></label>
        <label id="cfvPreviousLabel">现有分类<select id="cfvPrevious"></select></label>
        <label id="cfvValueLabel">新分类<input id="cfvValue" autocomplete="off" maxlength="80" placeholder="填写名称或选择已有分类"></label>
        <div id="cfvSuggestions"></div>
      </div>`,
      confirm:'保存分类',
      onConfirm: async () => {
        const field = $('cfvField').value, action = $('cfvAction').value;
        const previous = $('cfvPrevious').value;
        const value = action === 'remove' ? previous : $('cfvValue').value.trim();
        if (!value) throw new Error('请填写分类名称');
        if (action === 'replace' && value === previous) throw new Error('请选用不同的分类名称');
        const ids = rows.filter(item => action === 'add' ? !item[field].includes(value) :
          item[field].includes(previous)).map(item => item.id);
        if (!ids.length) throw new Error('没有需要更改的分类');
        await edit({ids,field,action,value,previous:action === 'replace' ? previous : undefined}, revision);
      }
    });
    $('cfvField').value = fields[view] ? view : 'stages';
    function suggest() {
      const field = $('cfvField').value, query = fold($('cfvValue').value);
      const matches = new Set();
      for (const item of items.values()) {
        for (const name of item[field]) if (fold(name).includes(query)) matches.add(name);
        if (matches.size >= 12) break;
      }
      $('cfvSuggestions').innerHTML = [...matches].slice(0,12)
        .map(name => `<button type="button">${esc(name)}</button>`).join('');
    }
    function configure() {
      const field = $('cfvField').value, action = $('cfvAction').value;
      const counts = new Map();
      for (const item of rows) for (const name of unique(item[field])) counts.set(name, (counts.get(name) || 0) + 1);
      $('cfvPrevious').innerHTML = [...counts].map(([name,n]) =>
        `<option value="${esc(name)}">${esc(name)} · ${n} 份</option>`).join('') || '<option value="">没有现有分类</option>';
      if (field === view && counts.has(group)) $('cfvPrevious').value = group;
      $('cfvPreviousLabel').hidden = action === 'add';
      $('cfvSuggestions').hidden = $('cfvValueLabel').hidden = action === 'remove';
      $('dialogConfirm').disabled = action !== 'add' && !counts.size;
      $('dialogConfirm').textContent = {remove:'移除分类',add:'增加分类',replace:'更正分类'}[action];
      $('cfvValue').value = '';
      suggest();
    }
    $('cfvField').onchange = $('cfvAction').onchange = configure;
    $('cfvValue').oninput = suggest;
    $('cfvSuggestions').onclick = event => {
      const choice = event.target.closest('button');
      if (choice) {
        $('cfvValue').value = choice.textContent;
        $('cfvValue').focus();
      }
    };
    configure();
    $('cfvValue').focus();
  }

  async function edit(change, revision = catalog.revision) {
    if (saving || loading) throw new Error('正在更新分类，请稍候');
    saving = true;
    $('cfvRefresh').disabled = $('cfvTarget').disabled = $('dialogConfirm').disabled = $('dialogCancel').disabled = true;
    updateSelection();
    try {
      if (change.field === 'parties' && catalog.items[0]?.links) change = {...change,field:'links'};
      const data = await api(base + '/edit',post({target:target.id,revision,...change}));
      if (target?.id !== data.target) return;
      acceptResult(data);
      notify(change.action === 'undo' ? '已撤销上次归类' : `已更新 ${change.ids.length} 份文件的分类，磁盘文件未变`);
    } catch (error) {
      if ([404,409].includes(error.status)) {
        dirty = true;
        if ($('cfvEditFields')) {
          $('dialogCancel').disabled = false;
          closeDialog();
        }
      }
      throw error;
    } finally {
      saving = false;
      $('cfvRefresh').disabled = $('cfvTarget').disabled = $('dialogConfirm').disabled = $('dialogCancel').disabled = false;
      updateSelection();
      if (dirty) load();
    }
  }

  function editorClosed() {
    const batch = $('cfvBatchList');
    if (!$('cfvEditFields') && !batch) return;
    $('dialogBody').replaceChildren();
    $('dialogConfirm').disabled = false;
    $('dialogCancel').textContent = '取消';
    $(batch?.dataset.trigger || 'cfvEdit').focus();
    if (dirty && !saving) load();
  }
  window.StellaFileViews.editorClosed = editorClosed;

  nav.onclick = event => {
    const button = event.target.closest('[data-view]');
    if (button) switchView(button.dataset.view);
  };
  $('cfvOrganize').onclick = () => {
    initialCheck?.abort();
    if (!window.StellaOrganizerEntry) return notify('整理工具加载失败，请重新打开案件文件页');
    window.StellaOrganizerEntry.open({caseId, title:suppliedTitle});
  };
  $('cfvHistory').onclick = () => {
    initialCheck?.abort();
    window.StellaOrganizerEntry.open({caseId,title:suppliedTitle,draftId:catalog?.batch || '',audit:true});
  };
  $('cfvTarget').onchange = event => load(event.target.value,true);
  $('cfvRefresh').onclick = () => load(target?.id, true, true);
  $('cfvUndo').onclick = () => edit({action:'undo'}).catch(error => notify(error.message));
  $('cfvEdit').onclick = editDialog;
  $('cfvOpenSelected').onclick = event => batchDialog(event.currentTarget,'open');
  $('cfvExport').onclick = event => batchDialog(event.currentTarget,'export');
  $('cfvTask').onclick = event => batchDialog(event.currentTarget,'task');
  $('cfvSelected').onclick = () => {
    const top = reviewSelection(!reviewing);
    if (matchMedia('(max-width:890px)').matches) { panes.classList.remove('inspecting'); syncInspector(); }
    renderGroups();
    renderFiles(true,true,top);
  };
  $('cfvClear').onclick = () => {
    selected.clear();
    syncChecks();
  };
  $('cfvSelectAll').onclick = () => toggleSelection(visible, !visible.every(item => selected.has(item.id)));
  $('cfvFindGroup').oninput = event => {
    groupSearch.set(view, event.target.value);
    renderGroups(false,true);
  };
  fileFilter.oninput = () => {
    renderFiles(false,true);
  };
  groupList.onclick = event => {
    const button = event.target.closest('button');
    if (!button) return;
    group = button.dataset.key ?? null;
    reviewSelection(false);
    for (const entry of groupList.querySelectorAll('button')) entry.setAttribute('aria-pressed', String(entry === button));
    renderFiles(false,true);
  };
  ApexFilePicker.attach(fileList, {
    change(path, checked, event, row) {
      toggleSelection([items.get(row.dataset.id)],checked);
    },
    open(path,event,row) {
      inspect(items.get(row.dataset.id),true);
    },
    preview(path,event,row) {
      if (current?.id === row.dataset.id) expandPreview();
    }
  });
  $('cfvOpen').onclick = () => openFile('open');
  $('cfvReveal').onclick = () => openFile('reveal');
  $('cfvInFolder').onclick = findOriginal;
  $('cfvExpand').onclick = expandPreview;
  $('cfvCollapse').onclick = () => {
    panes.classList.remove('inspecting');
    syncInspector();
    fileScroll.reveal(visible.indexOf(current));
    fileList.querySelector('[data-selected=true] .apf-open')?.focus({preventScroll:true});
  };

  // Only this page's in-memory drag is accepted. No files, paths or system
  // clipboard types are transferred, even if dropped on the actual directory.
  fileList.ondragstart = event => {
    const row = event.target.closest('.apf-row'), id = row?.dataset.id;
    if (!fields[view] || !id || loading || saving) return event.preventDefault();
    endDrag();
    drag = {row, ids:selected.has(id) ? [...selected] : [id], revision:catalog.revision};
    event.dataTransfer.setData('application/x-stella-classification','add');
    event.dataTransfer.effectAllowed = 'link';
  };
  const edge = StellaFileScroll.dragEdge(groupList, element => {
    if (!drag) return;
    const button = element?.closest('[data-key]');
    const next = button?.dataset.key ? button : null;
    if (drag.over === next) return;
    drag.over?.classList.remove('cfv-drop');
    drag.over = next;
    next?.classList.add('cfv-drop');
  });
  function endDrag() {
    if (!drag) return;
    edge.stop();
    drag = null;
  }
  document.addEventListener('dragend',endDrag);
  window.addEventListener('blur',endDrag);
  // WebKit can send only dragenter when the pointer crosses several short
  // rows and then rests at the edge without another mouse movement.
  groupList.ondragenter = groupList.ondragover = event => {
    event.preventDefault();
    if (!drag) return;
    edge.update(event);
    event.dataTransfer.dropEffect = drag.over ? 'link' : 'none';
  };
  groupList.ondragleave = event => {
    if (!groupList.contains(event.relatedTarget)) edge.stop();
  };
  groupList.ondrop = event => {
    event.preventDefault();
    const operation = drag;
    // The initial event target can have scrolled away. Only accept the
    // still-connected, highlighted row, including fractional zoom levels.
    const value = operation?.over?.isConnected && operation.over.dataset.key;
    endDrag();
    if (!operation?.row.isConnected || !value || !fields[view] || !groups.has(value) ||
        event.dataTransfer.getData('application/x-stella-classification') !== 'add') return;
    const ids = operation.ids.filter(id => items.has(id) && !items.get(id)[view].includes(value));
    if (!ids.length) return notify('所选文件已在该分类中');
    edit({action:'add',field:view,ids,value},operation.revision).catch(error => notify(error.message));
  };

  document.addEventListener('keydown', event => {
    if (!active() || document.body.classList.contains('organizer-route') || event.isComposing || event.defaultPrevented ||
        event.target.closest('dialog[open], .settings-choices, [aria-modal=true]:not(.dialog,.preview-panel)')) return;
    const {key} = event;
    if ($('previewMask').classList.contains('show')) {
      if (key==='Tab') { event.preventDefault(); $('previewClose').focus(); }
      if (key === 'Escape' || key === ' ') {
        event.preventDefault();
        closePreview();
        $('cfvExpand').focus();
      }
      return;
    }
    if ($('dialogMask').classList.contains('show')) {
      if (key === 'Escape' && !saving) closeDialog();
      else if (key === 'Enter' && event.target === $('cfvValue')) $('dialogConfirm').click();
      else if (key === 'Tab') {
        const controls = [...$('dialogMask').querySelectorAll('input,select,button')].filter(el => !el.disabled && el.offsetWidth);
        if (event.shiftKey && event.target === controls[0]) {
          event.preventDefault();
          controls.at(-1).focus();
        } else if (!event.shiftKey && event.target === controls.at(-1)) {
          event.preventDefault();
          controls[0].focus();
        }
      }
      return;
    }
    if (key === 'Escape' && current && innerWidth <= 890 && panes.classList.contains('inspecting') && !drag) {
      event.preventDefault();
      $('cfvCollapse').click();
      return;
    }
    if (isEditableTarget(event.target) && !event.target.matches('.apf-check')) return;
    if (overlay.matches && panes.classList.contains('inspecting')) return;
    const command = event.metaKey || event.ctrlKey;
    if (key === 'Backspace' || (command && ['o','x','v'].includes(key.toLowerCase()))) {
      event.preventDefault();
    } else if (command && key.toLowerCase() === 'z' && !event.shiftKey) {
      event.preventDefault();
      if (!event.repeat) $('cfvUndo').click();
    } else if (command && key.toLowerCase() === 'a' && target && !catalog.error) {
      event.preventDefault();
      toggleSelection(visible,true);
    } else if (key === ' ' && current && !event.target.closest('button,input')) {
      event.preventDefault();
      expandPreview();
    } else if (key === 'Escape' && drag) endDrag();
  });

  function updated(detail) {
    if (Number(detail?.caseId) !== caseId) return;
    if (active()) load(undefined,true);
    else refreshColumns();
  }
  window.addEventListener('apex:organizer-updated', event => updated(event.detail));
  window.addEventListener('message', event => {
    if (event.origin === location.origin && event.source === parent &&
        event.data?.type === 'apex:organizer-updated' && event.data.version === 1) updated(event.data);
  });
  ApexLifecycle.onChange(visible => {
    if (visible && requested) openResult(requested);
    else if (visible && active()) load();
    else if (visible) openLatest();
    if (!visible) endDrag();
  });
  ready();
})();
