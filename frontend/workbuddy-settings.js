(() => {
  const card = document.getElementById('workbuddy-card');
  const panel = document.getElementById('settings-workbuddy-panel');
  const local = ['localhost', '127.0.0.1', '[::1]'].includes(location.hostname);
  const entry = document.getElementById('workbuddy-task-btn');
  const center = window.StellaTaskCenter;
  const validAgent = id => Object.hasOwn(center.agents,id);
  // Only the originating Stella window should follow a desktop handoff. This
  // one-use timestamp survives a page reload, without saving a task ID or draft.
  const handoffKey = 'stella.workbuddy.awaitingClaim';
  let launched = 0;
  try { launched = Number(sessionStorage.getItem(handoffKey)) || 0; } catch {}
  function rememberLaunch(stamp) {
    launched = stamp || 0;
    try {
      if (launched) sessionStorage.setItem(handoffKey,String(launched));
      else sessionStorage.removeItem(handoffKey);
    } catch { /* In-memory tracking still works in a restricted browser. */ }
  }
  function takeClaim(items, forgetMissing = false) {
    if (!launched) return;
    const row = items.find(t => t.launched_at === launched);
    if (row ? row.state === 'cancelled' || row.claimed_at : forgetMissing && Date.now()/1000 - launched > 10) rememberLaunch(0);
    if (row?.claimed_at && row.state !== 'cancelled') return row;
  }
  if (local) window.StellaWorkBuddyHandoff = {rememberLaunch,takeClaim};
  if (entry && local) {
    entry.hidden = !center.display.toolbar;
    entry.addEventListener('click', () => {
      if (window.toolsMenuOpen) closeToolsMenu();
      openWorkbuddyTaskCenter();
      if (entry.hasAttribute('data-task-ready')) showTasks();
    });
    // Keep a single bounded watcher in the workspace even when its task tab closes.
    const pending = new Map();
    let next, loading = false;
    const frame = () => document.querySelector('iframe.workbuddy-frame');
    // One in-memory slot survives initial iframe loading. Never persist draft data in tab state or URLs.
    window.StellaOpenWorkBuddyDraft = draft => {
      if (draft.rewrite && !center.display.visible.includes(draft.rewrite.agentKey)) {
        throw Error('原智能体已隐藏，请在设置中恢复后再续改。');
      }
      openWorkbuddyTaskCenter();
      const el = frame();
      if (!el) return false;
      delete el.dataset.recentTasks;
      delete el.dataset.wbCompose;
      el.workBuddyDraft = draft;
      el.contentWindow.dispatchEvent(new Event('apex:workbuddy-compose'));
    };
    window.addEventListener('message', event => {
      if (event.origin !== location.origin || event.data?.type !== 'apex:workbuddy-draft' || event.data.version !== 1) return;
      const tab = tabState.tabs.find(t => t.id === tabState.activeTabId);
      if (!tab || !event.source || document.getElementById(tab.id)?.querySelector('iframe')?.contentWindow !== event.source) return;
      const {draft} = event.data;
      const allowed = {
        [TAB_TYPES.CASE_WORKFLOWS]: ['study','case_workflow'], [TAB_TYPES.CASE_FILES]: ['inventory','custom'],
        [TAB_TYPES.CASE_ARCHIVE]: ['archive','inventory'], [TAB_TYPES.AUTOMATED_FILING]: ['filing'],
        [TAB_TYPES.CASE_MANAGER]: ['create_case','find_case','add_todo','today','deadlines']
      };
      if (tab.data?.organizer || !allowed[tab.type]?.includes(draft?.kind)) return;
      if (tab.type !== TAB_TYPES.CASE_MANAGER && Number(tab.data?.caseId || 0) !== draft.caseId) return;
      if (tab.type === TAB_TYPES.CASE_FILES && draft.kind === 'custom') {
        const {caseId,caseTitle,paths} = draft;
        if (!Number.isSafeInteger(caseId) || caseId <= 0 || draft.limited !== true || !Array.isArray(paths) ||
            !paths.length || paths.length > 200 || paths.some(path => typeof path !== 'string' || path.length > 2048 ||
              path === '__CASE_ROOT__' || /[\\:\x00-\x1f]/.test(path) ||
              path.split('/').some(part => !part || /^\s|^\.|^~\$|\s$/.test(part)))) return;
        return window.StellaOpenWorkBuddyDraft({kind:'custom', limited:true, caseId,
          caseTitle:typeof caseTitle === 'string' ? caseTitle : '', paths:[...new Set(paths)]});
      }
      // An empty hub may open the blank editor. Do not import any other fields without a case.
      if (draft.kind === 'case_workflow' && draft.workflow === 'pleadings' && draft.caseId === 0) {
        return window.StellaOpenWorkBuddyDraft({kind:'case_workflow',workflow:'pleadings',paths:[]});
      }
      if (draft.kind === 'case_workflow' && (!draft.caseId || !Array.isArray(draft.paths) ||
          draft.paths.length > 200 || draft.paths.some(p => typeof p !== 'string' || !p || p === '__CASE_ROOT__'))) return;
      if (draft.workflow==='pleadings' && tab.type===TAB_TYPES.CASE_WORKFLOWS) draft.hubTab=tab.id;
      window.StellaOpenWorkBuddyDraft(draft);
    });
    window.StellaOpenPleadingCase = (caseId,title,hubTab) => {
      const source=tabState.tabs.find(t=>t.id===hubTab && t.type===TAB_TYPES.CASE_WORKFLOWS && t.data?.caseId===caseId);
      if(source) switchTab(source.id);
      else openCaseWorkflowsTab(caseId,title);
    };
    // A fresh drawer/workbench never replaces unsaved edits in another tab.
    if (typeof openTab === 'function') window.StellaOpenTaskProgress = (source, task) => {
      if (source !== frame() || !source?.closest('.tab-page.active') ||
          !['filing','create_case'].includes(task.kind) || !/^WB[a-f0-9]{16}$/.test(task.id)) return false;
      const agent = task.agent || 'workbuddy';
      if (!validAgent(agent)) return false;
      const existing = tabState.tabs.find(tab => {
        const live = document.getElementById(tab.id)?.querySelector('iframe')?.stellaTask;
        return live?.id === task.id && live.agent === agent;
      });
      if (existing) switchTab(existing.id);
      else {
        const liveTask = {agent, id:task.id, kind:task.kind};
        if (task.kind === 'filing') openTab(TAB_TYPES.AUTOMATED_FILING, '自动化立案', {liveTask});
        else openTab(TAB_TYPES.CASE_MANAGER, '案件管理', {liveTask,viewState:{initialTab:'cases'}});
      }
      return true;
    };
    // Keep the pending selection out of tab state, URLs and persistent storage.
    window.StellaBeginFiling = (source, agent, type, names, request) => {
      if (typeof openTab !== 'function' || source !== frame() || !source?.closest('.tab-page.active')) return;
      const liveTask = {agent,kind:'filing',type,names};
      liveTask.ready = request.then(task => {
        if (task.kind !== 'filing' || (task.agent || 'workbuddy') !== agent || !/^WB[a-f0-9]{16}$/.test(task.id))
          return {error:'任务信息已变更，请返回任务中心核对。'};
        liveTask.id = task.id;
        return {};
      }, error => ({error:error.message}));
      openTab(TAB_TYPES.AUTOMATED_FILING, '自动化立案', {liveTask});
      return liveTask;
    };
    window.StellaReturnToTask = ({agent,id}) => {
      openWorkbuddyTaskCenter();
      if (id) showTasks(agent,id);
    };
    window.StellaTaskResultSeen = source => {
      const ref = source?.stellaTask;
      if (ref && source.closest('.tab-page.active') && !document.hidden &&
          pending.get(ref.id)?.agent === ref.agent) pending.delete(ref.id);
    };
    window.StellaFinishFilingTask = (source,jobId) => {
      const tab = tabState.tabs.find(t => t.type === TAB_TYPES.AUTOMATED_FILING &&
        document.getElementById(t.id)?.querySelector('iframe') === source);
      if (!tab || source.stellaTask?.kind !== 'filing' || !Number.isSafeInteger(jobId) || jobId < 1) return;
      delete source.stellaTask;
      tab.data.jobId = jobId;
      saveTabsState();
    };
    function showTasks(agent = entry.dataset.taskReady || 'workbuddy', id = '') {
      entry.removeAttribute('data-task-ready');
      const el = frame();
      if (!el) return;
      el.dataset.recentTasks = agent;
      el.recentTaskId = id;
      el.contentWindow.dispatchEvent(new Event('apex:workbuddy-recent'));
    }
    window.addEventListener('apex:workbuddy-show', e => { openWorkbuddyTaskCenter(); showTasks(e.detail?.agent); });
    function schedule(delay) {
      clearTimeout(next);
      if (!document.hidden && (pending.size || launched)) next = setTimeout(poll,delay);
    }
    window.StellaTrackWorkBuddy = task => {
      if (!validAgent(task.agent || 'workbuddy')) return;
      if (pending.has(task.id)) {
        if (!['等待审批','待核对草稿','等待答复'].includes(task.phase)) pending.get(task.id).notified = false;
        return;
      }
      pending.set(task.id,{agent:task.agent || 'workbuddy', expires:Date.now() + task.remaining * 1000 + 5000});
      if (!loading) schedule(2500);
    };
    async function poll() {
      if (loading || document.hidden) return;
      for (const [id,item] of pending) if (item.expires < Date.now()) pending.delete(id);
      if (!pending.size && !launched) return;
      loading = true;
      try {
        const agents = new Set([...pending.values()].map(t => t.agent));
        if (launched) agents.add('workbuddy');
        for (const agent of agents) {
          const ids = [...pending.keys()].filter(id => pending.get(id).agent === agent);
          const expected = launched;
          const res = await fetch('/api/' + agent + '/tasks',{cache:'no-store',headers:{'X-Stella-Tasks':'1','X-Stella-Recent':'1'}});
          if (!res.ok) continue;
          const {items,past} = await res.json();
          if (agent === 'workbuddy' && expected === launched && !document.hidden) {
            const row = items.find(t=>t.launched_at === launched);
            if (row && ['waiting','reading'].includes(row.state)) window.StellaTrackWorkBuddy(row);
            const claim = takeClaim(items,true);
            if (claim && !claim.receipt?.filing_id) {
              const live = document.querySelector('.tab-page.active > iframe')?.stellaTask;
              if (live?.id !== claim.id || live.agent !== agent) window.StellaReturnToTask({agent,id:claim.id});
            }
          }
          for (const id of ids) {
            const task = items.find(t => t.id === id);
            const awaiting = ['等待审批','待核对草稿','等待答复'].includes(task?.phase);
            const item = pending.get(id);
            if (!item) continue; // The native page may have shown the result during this request.
            if (task && (agent !== 'workbuddy' ? task.running : ['reading','waiting'].includes(task.state)) && !awaiting) {
              item.notified = false;
              continue;
            }
            if (!awaiting) pending.delete(id);
            if (!task || task.state === 'cancelled' || (awaiting && item.notified)) continue;
            item.notified = awaiting;
            const title = center.agents[agent].name + ' ' +
              (task.phase === '未收到草稿' ? '立案草稿未交回' : task.phase === '已拒绝保存' ? '未保存立案草稿' :
               task.phase === '待核对草稿' ? '立案草稿待核对' : task.phase === '等待答复' ? '任务等待答复' : awaiting ? '任务等待审批' : task.phase === '等待回复' ? '任务等待回复' :
               task.state === 'review' ? '建案草稿待确认' : task.state === 'failed' ? '任务未完成' :
               task.receipt?.filing_id ? '立案材料待核对' : '任务已完成');
            const live = document.querySelector('.tab-page.active > iframe')?.stellaTask;
            if (!document.hidden && live?.id === id && live.agent === agent) continue;
            if (center.display.visible.includes(agent) && (!frame()?.closest('.tab-page.active') || frame()?.contentDocument?.body?.dataset.agent !== agent))
              entry.dataset.taskReady = agent;
            window.dispatchEvent(new CustomEvent('apex:workbuddy-notice',{detail:{title,agent}}));
            window.showToast?.(title + '，请在任务中心查看。');
          }
          if (agent === 'workbuddy') frame()?.contentWindow.dispatchEvent(new CustomEvent('apex:workbuddy-tasks',{detail:{items,past}}));
        }
      } catch { /* Resume when the local service is reachable. */ }
      finally { loading = false; schedule(launched ? 1200 : 2500); }
    }
    document.addEventListener('visibilitychange', () => schedule(0));
    window.addEventListener('focus', () => schedule(0));
    if (launched) {
      if (typeof appStartupComplete === 'undefined' || appStartupComplete) schedule(0);
      else window.addEventListener('apex:app-ready',()=>schedule(0),{once:true});
    }
  } else entry?.remove();
  if (card) {
    if (!local) card.remove();
    else {
      card.hidden = false;
      card.addEventListener('click', () => window.StellaTaskSettings.open());
      function openLinkedArticle() {
        const url = new URL(location.href);
        const articleId = Number(url.searchParams.get('open_article'));
        if (!Number.isSafeInteger(articleId) || articleId < 1) return;
        url.searchParams.delete('open_article');
        history.replaceState(null, '', url);
        openArticleInTab(articleId, '文章详情');
      }
      if (typeof appStartupComplete !== 'undefined' && appStartupComplete) openLinkedArticle();
      else window.addEventListener('apex:app-ready', openLinkedArticle, { once: true });
    }
  }
  if (!panel) return;
  if (!local) {
    panel.textContent = 'AI 任务中心仅支持在本机打开和配置。';
    return;
  }
  const switchTemplate = document.querySelector('.ai-switch');
  const switchers = Object.keys(center.agents).slice(1).map((_,i) => i ? switchTemplate.cloneNode(true) : switchTemplate);
  let agent = 'workbuddy', welcome = false;
  const direct = () => window.StellaWorkBuddy.direct(agent);
  const agentName = () => center.agents[agent].name;
  const heading = document.querySelector('.workbuddy-page-header h1');
  const title = heading.querySelector('.ai-name'), lead = heading.querySelector('.ai-marks');
  const logos = Object.fromEntries([...lead.children].map(img => [img.dataset.logo, img]));

  const agentChoice = document.createElement('div');
  agentChoice.className = 'ai-agent-choice';
  agentChoice.setAttribute('role','group');
  agentChoice.setAttribute('aria-label','选择智能体');
  heading.before(agentChoice);
  agentChoice.append(heading, ...switchers);

  function renderHeading() {
    const ids = center.display.visible;
    for (const setup of document.querySelectorAll('[data-setup]')) setup.hidden = !ids.includes(setup.dataset.setup);
    const previous = lead.firstElementChild?.dataset.logo;
    const selected = switchers.find(button => !button.hidden && button.dataset.agent === agent);
    const swap = !welcome && selected && previous && ids.includes(previous) && lead.animate && !matchMedia('(prefers-reduced-motion: reduce)').matches;
    const middle = el => { const rect = el.getBoundingClientRect(); return rect.left + rect.width / 2; };
    const from = swap && [middle(selected.querySelector('.ai-marks')), middle(lead)];
    const name = welcome ? center.name : agentName() + ' 任务中心';
    if (title.textContent !== name) title.textContent = name;
    document.title = name;
    panel.setAttribute('aria-label', name);
    agentChoice.classList.toggle('ai-connected', !welcome);
    lead.classList.toggle('ai-dual', welcome && ids.length > 1);
    lead.classList.toggle('ai-triple', welcome && ids.length >= 3);
    lead.classList.toggle('ai-four', welcome && ids.length === 4);
    for (const button of switchers) {
      button.hidden = true;
      button.querySelector('.ai-marks').replaceChildren();
      delete button.dataset.agent;
    }
    lead.hidden = false;
    lead.replaceChildren(...(welcome ? ids : [agent]).map(id => logos[id]));
    if (welcome) return;
    const others = ids.filter(id => id !== agent);
    switchers.forEach((button, i) => {
      const other = others[i];
      if (!other) return;
      button.hidden = false;
      const label = center.agents[other].name;
      button.querySelector('.ai-alternate').textContent = label;
      button.querySelector('.ai-marks').append(logos[other]);
      button.dataset.agent = other;
      button.dataset.connected = String(center[other]);
      button.setAttribute('aria-label', '切换至 ' + label + ' 任务中心');
      button.title = button.getAttribute('aria-label') + (center[other] ? '' : '（未配置）');
    });
    if (!swap) return;
    const bubble = logos[previous].parentElement;

    // Measure again after the name changes width. Keep the button hit area stationary.
    for (const el of [lead, bubble, title]) el.getAnimations().forEach(a => a.cancel());
    const timing = {duration:480, easing:'ease-in-out'};
    [lead, bubble].forEach((el, i) => {
      const dx = from[i] - middle(el);
      const arc = i ? 16 : -16;
      el.animate([
        {transform:`translateX(${dx}px) scale(${i ? 1.45 : .52})`},
        {transform:`translate(${dx * .5}px, ${arc}px) scale(.88)`, offset:.39},
        {transform:`translate(${dx * -.015}px, ${-arc * .12}px) scale(1.07)`, offset:.8},
        {transform:'none'}
      ], timing);
    });
    title.animate([{opacity:0, transform:'translateY(4px) scale(.92)'}, {opacity:0, offset:.45},
      {opacity:1, transform:'scale(1.02)', offset:.85}, {opacity:1, transform:'none'}], timing);
  }

  const base = () => '/api/' + agent;
  const permissionsDraft = {};
  const back = document.querySelector('.apex-settings-return');
  if (back && window.frameElement?.hasAttribute('data-task-entry')) back.hidden = true;
  const demo = document.getElementById('wb-demo');
  demo.addEventListener('click', () => {
    if (loaded && !busy && !direct()) showPage('wb-trust');
  });
  const connect = document.getElementById('workbuddy-connect');
  const openApp = document.getElementById('workbuddy-open-app');
  const revoke = document.getElementById('workbuddy-revoke');
  const message = document.getElementById('workbuddy-status');
  const accessState = document.getElementById('workbuddy-access-state');
  const grantAll = document.getElementById('workbuddy-grant-all');
  const extraCount = document.getElementById('workbuddy-extra-scope-count');
  const manual = document.getElementById('workbuddy-manual');
  const configuration = document.getElementById('workbuddy-config');
  const switches = Array.from(panel.querySelectorAll('[data-workbuddy-scope]'));
  const writeSwitches = Array.from(panel.querySelectorAll('.workbuddy-writes [data-workbuddy-scope]'));
  let savedPermissions = {};
  let enabled = false;
  let loaded = false;
  let busy = false;

  async function request(method, url = base() + '/settings', permissions) {
    const controller = new AbortController();
    const timeout = url === '/api/harness/install' ? 600000 : url === '/api/kimi/install' ? 240000 : url.endsWith('/test-model') ? 80000 : direct() ? 40000 : 10000;
    const timer = setTimeout(() => controller.abort(), timeout);
    const options = { method, cache: 'no-store', signal: controller.signal };
    if (permissions) {
      options.headers = { 'Content-Type': 'application/json' };
      options.body = JSON.stringify(permissions);
    }
    try {
      const response = await fetch(url, options);
      const data = await response.json().catch(() => null);
      if (response.status === 401) throw new Error('请重新登录本机 Stella，再重试。');
      if (!response.ok || !data) throw new Error(data?.detail || 'Stella 暂时无法完成操作，请重试。');
      return data;
    } catch (error) {
      if (error.name === 'AbortError') throw new Error('Stella 响应超时，请重试。');
      throw error;
    } finally {
      clearTimeout(timer);
    }
  }

  const activityList = document.getElementById('workbuddy-activity-list');
  let expiryTimer;
  function expireResults() {
    clearTimeout(expiryTimer);
    const now = Date.now();
    let next = Infinity;
    for (const live of activityList.querySelectorAll('.wb-live-result[data-expires]')) {
      const until = Number(live.dataset.expires);
      if (until > now) next = Math.min(next, until);
      else {
        live.textContent = '本次查看已到期，请重新展开记录，或到「任务与历史」查看成果。';
        delete live.dataset.expires;
      }
    }
    if (Number.isFinite(next)) expiryTimer = setTimeout(expireResults, Math.min(2147483647,next-now));
  }

  function activityText(tag, className, text) {
    const element = document.createElement(tag);
    element.className = className;
    element.textContent = text;
    return element;
  }

  window.StellaWorkBuddy.activityLink = activityLink;
  function activityLink(path, label) {
    const filing = /^\/automation-filing\?job_id=([1-9][0-9]{0,14})$/.exec(path);
    if (!filing && !/^\/(?:\?|case-manager\?|case-files\?|legal-knowledge\?)/.test(path)) return null;
    const url = new URL(path, location.origin);
    const tab = url.searchParams.get('tab');
    const cases = {todos:'待办',hearings:'开庭',appeals:'上诉',preservations:'保全',judicialMessages:'司法短信'};
    const name = filing?'立案':url.searchParams.has('open_article')?'文章':
      url.searchParams.has('open_case_archive')?'案卷':url.searchParams.has('open_case_research')?
        (url.searchParams.get('section')==='memo'?'备忘录':'台账'):
      url.pathname==='/case-files' || url.searchParams.has('open_case_files')?'文件':
      url.pathname==='/case-manager'?(Object.hasOwn(cases,tab)?cases[tab]:'案件'):
      url.pathname==='/legal-knowledge'?'知识':'打开';
    const link = activityText('a', 'workbuddy-record-link', name+' ↗');
    link.href = url.href;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.setAttribute('aria-label', '在 Stella 打开' + label);
    // Prefer the existing workspace tabs, retaining filters and position on this page.
    if (window.frameElement) {
      link.addEventListener('click', event => {
        if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
        const articleId = Number(url.searchParams.get('open_article'));
        const caseId = Number(url.searchParams.get('case_id') || url.searchParams.get('open_case_files'));
        const research = Number(url.searchParams.get('open_case_research'));
        const archive = Number(url.searchParams.get('open_case_archive'));
        const claim = Number(url.searchParams.get('claim_id'));
        if (filing && window.parent.openAutomatedFilingTab) {
          window.parent.openAutomatedFilingTab(0, Number(filing[1]));
        } else if (url.pathname === '/' && Number.isSafeInteger(articleId) && articleId > 0 && window.parent.openArticleInTab) {
          window.parent.openArticleInTab(articleId, '文章详情');
        } else if (url.pathname === '/case-manager' && Number.isSafeInteger(caseId) && caseId > 0 && window.parent.openCaseManagerTab) {
          window.parent.openCaseManagerTab({ caseId });
        } else if (['/case-files', '/'].includes(url.pathname) && Number.isSafeInteger(caseId) && caseId > 0 && window.parent.openCaseFilesTab) {
          window.parent.openCaseFilesTab(caseId);
        } else if (url.pathname==='/' && Number.isSafeInteger(research) && research>0 && window.parent.openCaseResearchForCase) {
          window.parent.openCaseResearchForCase(research,url.searchParams.get('section')==='memo'?'memo':'ledger');
        } else if (url.pathname==='/' && Number.isSafeInteger(archive) && archive>0 && window.parent.openCaseArchiveTab) {
          window.parent.openCaseArchiveTab(archive);
        } else if (url.pathname==='/legal-knowledge' && Number.isSafeInteger(claim) && claim>0 && window.parent.openLegalKnowledgeTab) {
          window.parent.openLegalKnowledgeTab(claim);
        } else if (url.pathname === '/case-manager' && Object.hasOwn(cases,tab) && window.parent.openCaseManagerTab) {
          window.parent.openCaseManagerTab({ initialTab: tab });
        } else return;
        event.preventDefault();
      });
    }
    return link;
  }

  function historyTime(stamp) {
    const date = stamp.slice(0,10);
    const now = new Date();
    const localDay = () => [now.getFullYear(),String(now.getMonth()+1).padStart(2,'0'),String(now.getDate()).padStart(2,'0')].join('-');
    const today = localDay();
    now.setDate(now.getDate()-1);
    const day = date === today ? '今天' : date === localDay() ? '昨天' :
      date.slice(0,4) === today.slice(0,4) ? date.slice(5) : date;
    const time = activityText('time','',day+' '+stamp.slice(11,16));
    time.title = stamp.replace('T',' ').slice(0,19);
    time.dateTime = stamp;
    return time;
  }
  function readActivity({query,case_id,...choices}) {
    if (query || case_id) return request('POST',base() + '/activity/search',{query,case_id,...choices});
    if (choices.category === 'all') delete choices.category;
    return request('GET',base() + '/activity?' + new URLSearchParams(choices));
  }

  const recordIcons = { analysis:'timeline', recognition:'inventory', drafting:'notes', article:'save_article', create_case:'create_case', filing:'filing', cases:'find_case',
    research:'research', schedule:'today', materials:'archive', access:'link' };
  const stepKinds = {read:'读取', write:'写入', connection:'连接'};
  const stepStates = {success:'成功', failed:'失败', running:'执行中'};
  function prefillTimes(steps) {
    const list = activityText('ol', 'wb-prefill-times', '');
    list.setAttribute('aria-label', '独立预填时间');
    for (const step of steps) {
      const time = activityText('time', '', step.created_at.slice(11,19));
      time.dateTime = step.created_at;
      const entry = document.createElement('li');
      entry.append(time);
      list.append(entry);
    }
    return list;
  }

  function locateFile(event,label,line) {
    const button=activityText('button','wb-link wb-file-target','定位文件');
    button.type='button';
    button.setAttribute('aria-label','定位文件 '+label);
    button.onclick=async ()=>{
      button.disabled=true;
      button.textContent='核对中…';
      try {
        const file=await window.StellaWorkBuddy.tasks.api('activity-file',{event,line});
        if(!button.isConnected) return;
        if(!Number.isSafeInteger(file.case_id) || file.case_id<=0 || !file.path) throw new Error('请到案件文件页核对。');
        await request('POST','/api/case-manager/cases/'+file.case_id+'/local-files/reveal',{path:file.path});
      } catch(error) {
        if(button.isConnected) window.showToast(error.message,'error');
      } finally {
        button.disabled=false;
        button.textContent='定位文件';
      }
    };
    return button;
  }

  function readLines(entry) {
    const list = activityText('div', 'wb-read-lines', '');
    for (const [i, text] of entry.lines.entries()) {
      const row=activityText('div', '', (i + 1) + '. ' + text);
      const link=activityLink(entry.line_links?.[i],text);
      if(link) row.append(link);
      const event=entry.line_file_events?.[i];
      if(event) row.append(locateFile(event,text,i));
      list.append(row);
    }
    return list;
  }

  function missingLines(entry) {
    return !entry.lines?.length && /^本次返回 [1-9]\d* 条$/.test(entry.summary);
  }

  function activitySteps(item) {
    const steps = item.steps;
    const list = activityText('ol', 'wb-record-steps', '');
    list.setAttribute('aria-label', '操作过程');
    const sameDay = steps[0].created_at.slice(0,10) === steps.at(-1).created_at.slice(0,10);
    for (const step of steps) {
      const line = activityText('li', '', '');
      line.dataset.status = step.status;
      const stamp = step.created_at.replace('T', ' ').slice(sameDay ? 11 : 0,19);
      const when = activityText('time', '', stamp);
      when.dateTime = step.created_at;
      const info = activityText('div', '', '');
      info.append(activityText('strong', '', step.label));
      // The expanded result already describes the final step above the timeline.
      if (step !== steps.at(-1) || item.category === 'materials') {
        info.append(activityText('small', '', step.summary));
      }
      if (step !== steps.at(-1)) {
        if (step.lines?.length) info.append(readLines(step));
        else if (missingLines(step)) info.append(activityText('small', '', '这条旧记录只保存了数量。'));
        else if (step.subject) info.append(activityText('small', '', step.subject));
      }
      if(step.open_in_stella && step.open_in_stella!==item.open_in_stella) {
        const link=activityLink(step.open_in_stella,step.subject || step.label);
        if(link) info.append(link);
      }
      if(step.file_event && step.file_event!==item.file_event)
        info.append(locateFile(step.file_event,step.subject || step.label));
      const meta = activityText('span', '', step.source + ' · ' + stepKinds[step.kind]);
      line.append(when, info, meta, activityText('em', '', stepStates[step.status]));
      list.append(line);
    }
    return list;
  }

  function activityRow(item,traceOnly=false) {
    const kind = stepKinds[item.kind];
    const prefills = item.grouping === 'prefills';
    const inferred = item.grouping === 'legacy';
    const success = item.status === 'success';
    const filing = item.category === 'filing' && item.kind === 'write' && success;
    const action = /^(预填|领取|交回|取消) · (.+)$/.exec(item.label);
    const phase = action && ({预填:'已请求预填',领取:'已领取',交回:'已交回',取消:'已取消'})[action[1]];
    const status = !success ? stepStates[item.status] : prefills ? '已预填' : filing ? '已回填' :
      item.label === '交回建案草稿' ? '已交回' : phase || '成功';
    const row = document.createElement('li');
    row.dataset.status = success && (phase || prefills) ? 'handoff' : item.status;
    const toggle = activityText('button', 'wb-record-toggle', '');
    toggle.dataset.id=String(item.id);
    toggle.type = 'button';
    const symbol = activityText('span', 'wb-row-symbol', '');
    symbol.dataset.icon = recordIcons[item.category] || 'notes';
    symbol.append(window.StellaWorkBuddy.icon(symbol.dataset.icon));
    const body = activityText('span', 'wb-row-body', '');
    const title = success && action ? action[2] : item.label;
    const heading = activityText('strong', '', item.subject || title);
    heading.title = heading.textContent;
    const count = item.steps?.length;
    const caption = filing ? [item.details['立案类型'],'本地表单'].filter(Boolean).join(' · ') :
      item.subject ? title : item.summary;
    const related = item.details?.['关联案件'] || item.details?.['当前案号与法院'];
    const description = prefills ? (count || 1) + ' 次独立预填 · 未自动发送' :
      [inferred && '推测关联', caption, item.subject && !success && item.summary, count && count + ' 个步骤',
        related && related!==item.subject && related].filter(Boolean).join(' · ');
    const subtitle = activityText('small', '', description);
    subtitle.title = description;
    body.append(heading, subtitle);
    const when = historyTime(item.created_at);
    toggle.append(symbol, body, activityText('span', 'wb-row-status', status), when,
      activityText('span', 'wb-row-chevron', ''));
    row.append(toggle);
    const link = activityLink(item.open_in_stella, item.label);
    if (link) {
      if (item.subject) link.title = '打开' + item.subject;
      row.append(link);
    }
    const details = activityText('dl', 'wb-record-details', '');
    details.id = (traceOnly?'wb-task-trace-':'wb-record-') + item.id;
    details.hidden = true;
    function field(label, value) {
      if (value) details.append(activityText('dt', '', label), activityText('dd', '', value));
    }
    const target = {article:'文章标题', create_case:'案件名称', filing:'立案事项', materials:'材料名称', schedule:'待办事项'};
    field((item.kind === 'write' && target[item.category]) || '操作对象', item.subject);
    if (prefills) {
      field('操作说明', '仅记录从 Stella 打开预填的时间，无法确认是否在 WorkBuddy 发送或执行。');
    } else if (!success || filing || !item.subject || item.kind !== 'write') {
      field(item.status === 'failed' ? '失败原因' : '处理结果', item.summary);
    }
    if (item.lines?.length) {
      const results = activityText('dd', '', '');
      toggle.addEventListener('click', () => results.append(readLines(item)), {once:true});
      details.append(activityText('dt', '', '返回明细'), results);
    } else if (missingLines(item)) {
      field('返回明细', '这条旧记录只保存了数量，无法还原当时的清单。');
    }
    for (const [key, value] of Object.entries(item.details || {})) field(key, value);
    if(item.file_event && !window.StellaWorkBuddy.harness.readOnly()) {
      const file=activityText('dd','','');
      file.append(locateFile(item.file_event,item.subject || item.label));
      details.append(activityText('dt','','原文件'),file);
    }
    const event=item.task_event;
    if (!traceOnly && !inferred && event && !window.StellaWorkBuddy.harness.readOnly()) {
      const live = activityText('dd', 'wb-live-result', '');
      live.setAttribute('aria-live', 'polite');
      details.append(activityText('dt', '', '任务内容'), live);
      let version = 0;
      toggle.addEventListener('click', async () => {
        const attempt = ++version;
        delete live.dataset.expires;
        live.replaceChildren();
        if (toggle.getAttribute('aria-expanded') === 'true') return;
        live.textContent = '正在读取任务…';
        try {
          const task = await request('POST', base() + '/tasks/activity', {activity_id:event});
          if (attempt !== version || !live.isConnected) return;
          live.replaceChildren();
          if (task.request) live.append(activityText('div', '', '要求　' + task.request));
          if (task.names?.length) live.append(activityText('div', '', '材料　' + task.names.join('、')));
          if (task.result) {
            const open = !task.drafting && (task.archived || task.state==='done') && window.StellaWorkBuddy.tasks?.resultLink?.(task);
            live.append(open || activityText('div', '', task.result));
          }
          if (!live.childElementCount) live.textContent = '暂无交回正文。';
          if (task.archived) live.prepend(activityText('strong','','本机保存的成果'));
          window.StellaWorkBuddy.workspace?.activityActions(live,task);
          const end = task.archived ? task.expires*1000 : Date.now()+task.remaining*1000;
          if (end) live.dataset.expires=end;
          expireResults();
        } catch (error) {
          if (attempt === version) live.textContent = error.message;
        }
      });
    }
    if (inferred) field('关联依据', '旧记录没有任务编号，根据预填、领取和后续操作的类型与时间推测。');
    if (count) {
      const trace = activityText('dd', 'wb-trace', '');
      if (count>6) trace.tabIndex=0;
      toggle.addEventListener('click', () => trace.append(prefills ? prefillTimes(item.steps) : activitySteps(item)), {once:true});
      details.append(activityText('dt', 'wb-trace-title', prefills ? '当日预填时间' : '操作过程'), trace);
    } else {
      field('操作信息', [item.label, kind, item.source, item.created_at.replace('T', ' ').slice(0, 19),
        typeof item.id === 'number' ? '记录 #' + item.id : ''].filter(Boolean).join(' · '));
    }
    toggle.setAttribute('aria-controls', details.id);
    toggle.setAttribute('aria-expanded', 'false');
    toggle.addEventListener('click', () => {
      details.hidden = !details.hidden;
      toggle.setAttribute('aria-expanded', String(!details.hidden));
    });
    row.append(details);
    return row;
  }

  const extraScopes = Array.from(panel.querySelectorAll('.workbuddy-extra-scopes [data-workbuddy-scope]'));

  const get = id => document.getElementById(id);
  const nav = panel.querySelector('.wb-nav');
  const pages = Array.from(panel.querySelectorAll('.wb-content > section'));
  const save = get('wb-save');
  const grantEverything = get('wb-grant-everything');
  const discard = get('wb-discard');
  const check = get('wb-check');
  const connection = 'wb-connect-title', access = 'workbuddy-access-title', quick = 'wb-quick-title';
  const activity = 'workbuddy-activity-title';
  const progress = panel.querySelector('.wb-progress');
  const reviewKey = 'stella.workbuddy.permissionsReviewed';
  let registered = false, state = '', shortcuts = [], currentPage = '';
  let quickCodex = false;
  const checked = el => el.getAttribute('aria-checked') === 'true';
  const saved = el => savedPermissions[el.dataset.workbuddyScope] === true;
  const changed = el => checked(el) !== saved(el);

  // Only remember a choice to use a limited set. Grants always come from Stella.
  let reviewedInSession = false;
  function reviewed(value) {
    if (direct()) return true;
    if (value !== undefined) reviewedInSession = value;
    try {
      if (value === true) localStorage.setItem(reviewKey, '1');
      if (value === false) localStorage.removeItem(reviewKey);
      return localStorage.getItem(reviewKey) === '1';
    } catch {
      return reviewedInSession;
    }
  }

  function home() {
    if (welcome) return quick;
    if (direct()) return registered && enabled ? quick : 'cx-connect-title';
    if (!registered) return connection;
    if (!enabled) return access;
    const tasks = shortcuts.filter(item => item.scopes.length);
    const ready = tasks.length ? tasks.every(item => item.scopes.every(key => savedPermissions[key])) : switches.every(saved);
    return reviewed() || ready ? quick : access;
  }

  function confirmRevoke(show) {
    get('wb-confirm').hidden = !show;
    revoke.setAttribute('aria-expanded', String(show));
    if (show) get('wb-cancel').focus();
  }

  function showPage(target, focus = true, keepSearch = false) {
    if (welcome && target !== quick) {
      welcome = false;
      get('ai-welcome').hidden = true;
      get('wb-quick').classList.remove('ai-preview');
      renderHeading();
      window.StellaWorkBuddy.leavePreview();
    }
    if (['kimi-connect-title','harness-connect-title'].includes(target)) target = 'cx-connect-title';
    if (direct() && [connection,'wb-phone-title','workbuddy-guide-title','wb-trust','wb-embedding-title'].includes(target)) target = 'cx-connect-title';
    if (!direct() && target === 'cx-connect-title') target = connection;
    if (direct() && target === quick && !registered) target = 'cx-connect-title';
    if (['kimi','harness'].includes(agent) && target === access && get('cx-access').hidden) target = 'cx-connect-title';
    const element = get(target);
    const section = element?.closest('.wb-content > section');
    if (!section) return;
    currentPage = section.getAttribute('aria-labelledby');
    for (const page of pages) page.hidden = page !== section;
    // The same journal previews one conversation on Quick and opens in full from the sidebar.
    if (currentPage === quick && !get('wb-task-home').hidden && !welcome) get(activity).closest('section').hidden = false;
    for (const link of nav.querySelectorAll('a,[data-workspace-action]')) {
      if (link.hash === '#' + (currentPage === 'cx-connect-title' ? connection : currentPage)) link.setAttribute('aria-current', 'page');
      else link.removeAttribute('aria-current');
    }
    if (currentPage === connection || currentPage === access) {
      const choosing = currentPage === access;
      if (choosing) section.querySelector('header').append(progress);
      else section.prepend(progress);
      const onboarding = registered && home() === access;
      progress.hidden = choosing ? !onboarding : registered;
      progress.querySelector('[aria-current]')?.removeAttribute('aria-current');
      progress.children[choosing ? 1 : 0].setAttribute('aria-current', 'step');
      get('wb-enable-tip').hidden = !onboarding || !enabled;
      get('wb-access-intro').hidden = !get('wb-enable-tip').hidden || !get('wb-access-block').hidden;
    }
    if (direct()) {
      progress.hidden = get('wb-enable-tip').hidden = get('wb-access-block').hidden = true;
      get('wb-access-intro').hidden = false;
    }
    confirmRevoke(false);
    message.textContent = '';
    message.classList.remove('wb-error');
    window.StellaWorkBuddy.workspace?.page(currentPage,agent,enabled,keepSearch);
    const loadedTasks = window.StellaWorkBuddy.tasks?.page(currentPage === quick);
    for (const out of panel.querySelectorAll('[data-wb-feedback]')) out.hidden = true;
    if (target === 'wb-trust') element.open = true;
    if (focus) {
      window.scrollTo(0, 0);
      (element.querySelector('summary') || element).focus({ preventScroll: true });
      if (target !== currentPage && target !== 'wb-trust') element.scrollIntoView({ block: 'center' });
    }
    if (currentPage === quick && enabled && registered) takeDraft();
    if (currentPage === quick) updateWorkspaceNav();
    return loadedTasks;
  }

  function updateWorkspaceNav() {
    if (currentPage !== quick) return;
    const id = get('wb-quick').classList.contains('wb-reading') ? get('wb-preview').dataset.kind :
      window.StellaWorkBuddy.tasks?.shortcut();
    const entries = [...get('wb-pinned').children];
    const selected = entries.find(button=>button.dataset.workspaceAction===id) || nav.querySelector('a[href="#wb-quick-title"]');
    for (const link of nav.querySelectorAll('[aria-current]')) link.removeAttribute('aria-current');
    selected.setAttribute('aria-current','page');
  }

  get('wb-pinned').addEventListener('click',event=>{
    const button=event.target.closest('[data-workspace-action]');
    const wb=window.StellaWorkBuddy;
    if (!button || !loaded || busy || wb.tasks.busy() || wb.opening()) return;
    showPage(quick);
    void wb.start(button.dataset.workspaceAction,button);
  });
  document.querySelector('.workbuddy-page').addEventListener('click', event => {
    const link = event.target.closest('a[href^="#"]');
    if (!link || event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey) return;
    event.preventDefault();
    if (!loaded || busy) return;
    if (link.hash === '#'+quick && !get('wb-quick').classList.contains('wb-reading') &&
        (get('wb-compose').classList.contains('wb-drafting') || get('wb-pinned').querySelector('[aria-current]')))
      get('wb-filing-back').click();
    showPage(link.hash.slice(1));
    if (location.hash) history.replaceState(history.state, '', location.pathname + location.search);
  });
  window.addEventListener('hashchange', event => {
    // The inline organizer owns this transition. Preserve the draft and task detail on return.
    if ([event.oldURL,event.newURL].some(url=>url && new URL(url).hash==='#organizer')) return;
    if (loaded) showPage(location.hash.slice(1) || home());
  });

  function updateSelection() {
    const count = switches.filter(checked).length;
    const writes = writeSwitches.filter(checked).length;
    const dirty = switches.some(changed);
    const extra = extraScopes.filter(checked).length;
    extraCount.textContent = `${extra}/${extraScopes.length} 项已选`;
    get('wb-selection').textContent = !count && agent === 'kimi' ? '仅处理本次提供的资料，不额外授权 Stella 数据' :
      !count && direct() ? '未授权额外的 Stella 数据 · 原生工具按任务模式启用' : !count ? '请至少选择一项权限' :
      `读取 ${count - writes} 项 · 新增 ${writes} 项` + (dirty ? ' · 尚未保存' : '');
    nav.querySelector('a[href="#workbuddy-access-title"]').classList.toggle('wb-dirty', dirty);
    discard.hidden = !dirty;
    save.textContent = !enabled ? '授权并连接' : dirty ? '保存权限' : '使用当前权限';
    const cannotSave = busy || !loaded || state === 'conflict' || state === 'unavailable';
    save.disabled = cannotSave || (!direct() && !count);
    const full = enabled && switches.every(saved);
    save.className = direct() || dirty || full ? 'btn-primary' : 'btn-secondary';
    grantEverything.className = direct() || dirty || full ? 'btn-secondary' : 'btn-primary';
    grantEverything.disabled = cannotSave || full;
    grantEverything.textContent = full ? '已全部开启' : '一键开启全部权限';
    grantAll.disabled = cannotSave || (enabled && switches.every(el => writeSwitches.includes(el) || saved(el)));
  }

  function resetSelection(draft = []) {
    for (const el of switches) el.setAttribute('aria-checked', String(saved(el)));
    for (const [el, value] of draft) el.setAttribute('aria-checked', String(value));
    updateSelection();
  }

  function render(data, preserve = []) {
    const draft = permissionsDraft[agent] || preserve.filter(changed).map(el => [el, checked(el)]);
    delete permissionsDraft[agent];
    enabled = Boolean(data.enabled);
    registered = data.registered ?? enabled;
    quickCodex = agent === 'codex' && center.codexQuickConnect === true && !enabled;
    state = data.connection_state || (registered ? 'registered' : 'missing');
    if (!enabled) reviewed(false);
    savedPermissions = data.permissions || {};
    if (Array.isArray(data.shortcuts)) shortcuts = data.shortcuts;
    document.body.dataset.agent = agent;
    window.StellaWorkBuddy.harness.configure(agent,data);
    window.StellaWorkBuddy.configure({...data,agent,welcome});
    resetSelection(draft);

    const ready = registered && enabled;
    const cx = direct();
    // Only the current agent was checked. Other grants may have changed in another window.
    const syncAgent = target => target.update({
      workbuddy:target.workbuddy, codex:target.codex, kimi:target.kimi, harness:target.harness, [agent]:ready
    });
    syncAgent(center);
    const workspace = window.frameElement && window.parent.StellaTaskCenter;
    if (workspace && workspace[agent] !== ready) syncAgent(workspace);
    renderHeading();
    for (const link of nav.querySelectorAll('a[href="#wb-phone-title"],a[href="#workbuddy-guide-title"]')) link.hidden = cx;
    get('ai-welcome').hidden = !welcome;
    if (welcome && center.codexQuickConnect) {
      const entry = get('ai-welcome').querySelector('[data-setup="codex"]');
      entry.querySelector('strong').textContent = '一键连接 Codex';
      entry.querySelector('small').textContent = '使用本机登录，默认不开放案件和知识库';
    }
    get('wb-quick').classList.toggle('ai-preview',welcome);
    get('wb-note').hidden = cx || welcome || !!(data.task_handoff && ready);
    get('ai-all-note').textContent = cx
      ? '允许检索联系人、费用、记忆等资料。查询结果可能发送至云端。建案、入库、待办和归档均需核对确认。'
      : '允许读取联系人、费用、记忆等资料，查询结果可能交由 WorkBuddy 的模型处理。允许直接建案、收录文章、新增待办和归档材料。通过任务中心交接的建案草稿仍需你确认。';
    get('ai-revoke-note').textContent = (cx ? `撤销将停止 ${agentName()} 并清除临时会话。未下载的临时文件会丢失。已保存资料、操作记录和 ${agentName()} 登录不受影响。` :
      '撤销后，本机连接器将无法读写 Stella，未完成的交接可能中断。已有资料、操作记录和独立技能的登录不受影响。') + '取消则保留现有权限。';
    get(cx ? 'cx-revoke-slot' : 'wb-revoke-slot').append(panel.querySelector('.wb-revoke'));
    const blocked = state === 'conflict', firstRun = state === 'unavailable';
    const restore = registered && !enabled;
    const repair = enabled && !registered;
    get('wb-loading').hidden = true;
    nav.hidden = document.querySelector('.wb-tools').hidden = false;
    accessState.dataset.ready = String(ready);
    accessState.textContent = ready ? '本机已配置' : restore ? '待重新授权' : repair || blocked ? '连接待修复' : '尚未连接';
    openApp.hidden = firstRun || cx;
    demo.hidden = cx;
    get('cx-start').hidden = !cx || !ready;
    get('kimi-model-test').hidden = !['kimi','harness'].includes(agent) || !ready || !!data.changed_account || data.signed_in === false;
    get('kimi-test-result').textContent = '';
    get('kimi-install').hidden = agent !== 'kimi' || data.installed !== false || !!data.changed_account;
    if (agent !== 'kimi' || data.signed_in !== false || data.installed === false || !get('kimi-device-code').textContent) clearLogin();
    get('cx-login').hidden = agent !== 'kimi' || !data.installed || enabled || !!data.changed_account;
    get('cx-usage').textContent = '';
    if (cx) {
      const kimi = agent === 'kimi';
      const name = agentName(), product = kimi ? 'Kimi Code CLI' : agent === 'codex' ? 'Codex CLI' : name;
      get('cx-steps').hidden = get('cx-intro').hidden = kimi || agent === 'harness';
      if (agent === 'codex' && center.codexQuickConnect) get('cx-steps').hidden = true;
      get('kimi-steps').hidden = get('kimi-intro').hidden = !kimi;
      get('cx-connect-title').textContent = '连接 ' + name;
      panel.querySelector('.cx-heading img').src = center.agents[agent].icon;
      get('cx-check').textContent = quickCodex ? '一键连接 Codex' : '检查 ' + name + ' 连接';
      get('cx-check').className = ready || !get('kimi-install').hidden ? 'btn-secondary' : 'btn-primary';
      get('cx-login').textContent = kimi ? (data.signed_in ? '重新登录 Kimi' : '登录 Kimi 账号') : '使用 ChatGPT 登录';
      accessState.textContent = ready ? '本机已配置' : data.changed_account ? '账号已变更' : quickCodex ? '尚未连接' :
        data.installed ? '尚未授权' : '未检测到 ' + product;
      get('cx-status').textContent = data.changed_account ? '登录已变化，请先撤销原授权，再重新连接。' :
        ready && kimi ? '本机已授权。检查连接可核对登录和模型列表，测试默认模型可验证实际调用。' :
        ready ? '本机已授权，可检查账号和可用模型。' :
        quickCodex ? '使用这台电脑上已登录的 Codex。首次连接不开放 Stella 资料，可随时在「权限设置」中选择。' :
        data.installed ? `已检测到 ${product}，检查登录后选择权限。` :
        agent === 'codex' ? 'Stella 通过本机的 Codex 命令行组件连接，无需保持桌面窗口打开。' :
        `未检测到本机 ${product}，安装后请重新检查。`;
      get('cx-access').hidden = quickCodex || !data.installed || (kimi && !ready);
      get('cx-check').hidden = false;
      get('cx-access').className = 'btn-secondary';
      if (agent === 'harness') window.StellaWorkBuddy.harness.connection(data,ready);
    }
    panel.querySelector('.wb-revoke').hidden = !enabled;
    get('wb-access-block').hidden = !(blocked || firstRun);
    get('wb-trust-note').hidden = !ready;
    get('wb-download').hidden = ready || blocked || restore;
    check.hidden = !enabled && state === 'missing';
    check.className = blocked ? 'btn-primary' : 'btn-secondary';
    get('wb-access-intro').textContent = agent === 'kimi'
      ? '以下权限仅授予 Kimi。任务内容、所选材料及授权查询结果将交由 Kimi 云端处理。修改权限将关闭当前 Kimi 临时会话。' : cx
      ? '只授权 ' + agentName() + ' 使用所选资料。任务内容和查询结果可能发送至云端。修改已保存的权限将关闭当前临时会话。' : restore
      ? '找到了这台电脑之前的连接。重新选择允许 WorkBuddy 访问的资料，保存后恢复使用。'
      : !enabled ? '选择权限后将同时连接 WorkBuddy。独立技能的登录和权限另行管理。'
      : '按需选择 WorkBuddy 可读取或新增的资料。独立技能的权限另行管理。';
    get(connection).textContent = ready ? '本机连接已配置' : blocked ? '检测到另一套 Stella'
      : firstRun ? '先打开 WorkBuddy 桌面版' : restore ? '重新授权 WorkBuddy'
      : state === 'invalid' ? '检查 WorkBuddy 的配置' : repair ? '恢复本机连接' : '连接 WorkBuddy 与 Stella';
    get('wb-connect-intro').textContent = ready ? '你可以在 WorkBuddy 中调用 Stella，或从快捷操作开始一项任务。'
      : blocked ? '请在 WorkBuddy 中解除原有的 stella-local 连接，再回到这里重新检查。'
      : firstRun ? '在这台电脑上安装并登录 WorkBuddy。完成后回到这里，点「重新检查」。'
      : restore ? '这台电脑曾连接过 Stella。请重新选择允许 WorkBuddy 使用的权限。'
      : state === 'invalid' && !enabled ? 'Stella 无法读取现有配置。点击连接后可复制配置，在 WorkBuddy 中手动添加。'
      : repair ? data.message || '请重新写入本机连接配置。'
      : '登录电脑上的 WorkBuddy，再点下方按钮。Stella 会自动添加连接器。';
    connect.hidden = blocked;
    connect.textContent = ready ? '前往快捷操作' : restore ? '重新选择权限' : firstRun ? '打开 WorkBuddy'
      : repair ? '重新连接' : '连接 WorkBuddy';
    get('wb-connect-note').textContent = ready || firstRun || restore || blocked ? ''
      : repair ? '重新连接会保留已保存的权限。'
      : '连接时仅允许检索知识库。查询结果可能交由 WorkBuddy 的模型处理。';
    manual.hidden = !data.configuration || blocked || firstRun;
    configuration.value = manual.hidden ? '' : JSON.stringify(data.configuration, null, 2);
    manual.open = !manual.hidden && state === 'invalid';
    if (!cx) window.StellaWorkBuddyGuide?.update(data);
  }

  let composerPending=false;
  async function run(pending, operation) {
    if (busy) return;
    busy = true;
    message.textContent = pending;
    message.classList.remove('wb-error');
    const controls = [...switchers, ...document.querySelectorAll('[data-setup], .cx-connect button:not(#harness-cancel), #harness-key'), connect, check, openApp, revoke, get('wb-revoke-confirm'), discard, ...switches];
    for (const el of controls) el.disabled = true;
    updateSelection();
    try {
      await operation();
    } catch (error) {
      if (window.frameElement?.dataset.configureAgent) {
        delete window.frameElement.dataset.configureAgent;
        delete window.frameElement.connectCodex;
      }
      if (!loaded) {
        get('wb-loading').hidden = connect.hidden = true;
        get(connection).textContent = '无法读取连接状态';
        check.hidden = false;
        check.textContent = '重新检查';
        get('wb-download').hidden = true;
        showPage(connection);
      }
      message.classList.add('wb-error');
      message.textContent = error.message || '暂时无法完成操作，请重试。';
      message.scrollIntoView({ block: 'nearest' });
    } finally {
      busy = false;
      get('wb-quick').inert = false;
      for (const el of controls) el.disabled = !loaded && el !== check && !el.dataset.agent;
      if (!loaded) renderHeading();
      updateSelection();
      if (loaded && window.frameElement?.dataset.configureAgent) showConfiguration();
      if(composerPending) {
        composerPending=false;
        openComposer();
      }
    }
  }

  let directCase = new URLSearchParams(location.search).get('compose') === 'create_case';
  let previewAction;
  if (!window.frameElement && window.opener) {
    window.addEventListener('message',event=>{
      if (event.origin!==location.origin || event.source!==window.opener || event.data?.type!=='apex:pleading-compose') return;
      const value=event.data.draft;
      if(value?.kind!=='case_workflow'||value.workflow!=='pleadings'||!Number.isSafeInteger(value.caseId)||!Array.isArray(value.paths)) return;
      previewAction=value;
      openComposer();
    });
    window.opener.postMessage({type:'apex:pleading-ready'},location.origin);
  }
  get('ai-welcome').addEventListener('apex:choose-agent', event => {
    if (!directCase && !window.frameElement?.workBuddyDraft) previewAction = event.detail.workflow
      ? {kind:'case_workflow', workflow:event.detail.id, paths:[]} : {kind:event.detail.id};
    get('ai-welcome').querySelector('h2').textContent = '选择智能体 · ' + event.detail.title;
    get('ai-welcome').querySelector('button:not([hidden])')?.focus();
    get('ai-welcome').scrollIntoView({block:'center'});
  });
  function pendingDraft() {
    const frame = window.frameElement;
    return frame?.workBuddyDraft || previewAction || ((directCase || frame?.dataset.wbCompose === 'create_case') && {kind:'create_case'});
  }
  function takeDraft() {
    const draft = pendingDraft();
    if (!draft || (draft.rewrite && draft.rewrite.agentKey !== agent)) return;
    const frame = window.frameElement;
    directCase = false;
    previewAction = null;
    if (frame) {
      delete frame.workBuddyDraft;
      delete frame.dataset.wbCompose;
    }
    window.StellaWorkBuddy.tasks?.prefill(draft);
  }
  function openComposer() {
    if (!loaded || !pendingDraft()) return;
    const original = pendingDraft().rewrite?.agentKey;
    if (original && original !== agent) {
      if (busy) { composerPending=true; return; }
      return switchAgent(original);
    }
    if (!center.display.visible.includes(agent)) {
      message.textContent = '当前智能体已隐藏，请先切换至可见的智能体再继续。';
      return;
    }
    if (welcome && pendingDraft().workflow==='pleadings') get('ai-welcome').querySelector('h2').textContent='选择智能体 · 起草文书';
    showPage(welcome ? quick : !registered ? connection : enabled ? quick : access);
  }
  window.addEventListener('apex:workbuddy-compose', openComposer);
  function recentTasks() {
    const recent = window.frameElement?.dataset.recentTasks;
    if (!loaded || !recent) return;
    if (recent !== agent && !busy) return switchAgent(recent);
    if (!enabled || !registered || recent !== agent) return;
    delete window.frameElement.dataset.recentTasks;
    const id = window.frameElement.recentTaskId;
    delete window.frameElement.recentTaskId;
    if (id) return window.StellaWorkBuddy.tasks.jump(id);
    window.StellaWorkBuddy.workspace.showAllTasks();
  }
  window.addEventListener('apex:workbuddy-recent', recentTasks);
  function load() {
    return run('正在检查本机配置…', async () => {
      if (!loaded) {
        await center.refresh();
        const linked = window.frameElement?.dataset.configureAgent || pendingDraft()?.rewrite?.agentKey || window.frameElement?.dataset.recentTasks;
        agent = validAgent(linked) ? linked : location.hash ? 'workbuddy' : center.preferred();
        if (location.hash === '#cx-connect-title') agent = 'codex';
        if (location.hash === '#kimi-connect-title') agent = 'kimi';
        if (location.hash === '#harness-connect-title') agent = 'harness';
        if (!center.display.visible.includes(agent) && !linked) agent = center.preferred();
      }
      const data = await request('GET');
      const target = !loaded && (['#kimi-connect-title','#harness-connect-title'].includes(location.hash) || get(location.hash.slice(1))?.closest('.wb-content > section'));
      welcome = !loaded && !target && !direct() && !data.enabled && !data.registered && data.task_handoff && !center.connected.length && center.display.visible.length > 1 && !center.display.start;
      render(data, loaded && enabled && data.enabled ? switches : []);
      const focus = loaded || !!target;
      loaded = true;
      if (window.frameElement?.dataset.configureAgent) return;
      if (pendingDraft()) openComposer();
      else showPage(target ? location.hash.slice(1) : home(), focus);
      recentTasks();
    });
  }
  function showConfiguration() {
    const frame=window.frameElement;
    const id=frame?.dataset.configureAgent;
    if (!id || !loaded || busy) return;
    if (id!==agent) return switchAgent(id);
    delete frame.dataset.configureAgent;
    const connect = frame.connectCodex;
    delete frame.connectCodex;
    showPage(enabled && registered ? access : connection);
    if (connect && quickCodex) return run('正在连接本机 Codex…', connectCodex);
  }
  window.addEventListener('apex:configure-agent',showConfiguration);
  const switchDialog=get('wb-confirm-switch');
  async function switchAgent(next, historySearch = false, connectFromWelcome = false) {
    if (busy || switchDialog.open || !validAgent(next) ||
        window.StellaWorkBuddy.opening() || window.StellaWorkBuddy.tasks?.busy()) return;
    if (next === agent && loaded && !welcome) return showPage(home());
    const wb=window.StellaWorkBuddy;
    if (next!==agent && (wb.workspace.hasReply() || wb.tasks.hasReplyDraft())) {
      get('wb-switch-title').textContent='切换到 '+wb.agentName(next)+'？';
      switchDialog.returnValue='cancel';
      const decision=new Promise(resolve=>switchDialog.addEventListener('close',resolve,{once:true}));
      switchDialog.showModal();
      await decision;
      if (switchDialog.returnValue!=='switch') {
        const frame=window.frameElement;
        if (frame?.dataset.recentTasks===next) {
          delete frame.dataset.recentTasks;
          delete frame.recentTaskId;
        }
        if (frame?.dataset.configureAgent===next) {
          delete frame.dataset.configureAgent;
          delete frame.connectCodex;
        }
        return;
      }
    }
    if(historySearch && !center.connected.includes(next)) return;
    return run('', async () => {
      get('wb-quick').inert = true;
      const journal=get(activity).closest('section');
      journal.inert = get('wb-recent').inert = true;
      let data;
      try { data = await request('GET','/api/' + next + '/settings'); }
      finally { journal.inert = get('wb-recent').inert = false; }
      get('wb-quick').inert = false;
      if (next !== agent && loaded) permissionsDraft[agent] = switches.filter(changed).map(el => [el,checked(el)]);
      welcome = false;
      agent = next;
      loaded = true;
      if (data.enabled && data.registered) center.choose(agent);
      render(data);
      if (window.frameElement?.dataset.configureAgent) return;
      if (pendingDraft()) openComposer();
      else if (historySearch && enabled && registered) showPage(activity,true,true);
      else showPage(currentPage===activity && enabled ? activity : home());
      if (connectFromWelcome && quickCodex) await connectCodex();
      recentTasks();
    });
  }
  for (const button of [...switchers, ...document.querySelectorAll('[data-setup]')]) {
    button.addEventListener('click', () => switchAgent(button.dataset.agent || button.dataset.setup, false,
      welcome && button.dataset.setup === 'codex'));
  }
  Object.assign(window.StellaWorkBuddy, {switchAgent, showPage, updateWorkspaceNav, readActivity, activityRow, historyTime, expireResults});
  function updated() {
    center.choose(agent);
    try { localStorage.setItem('stella.taskState',String(Date.now())); } catch {}
    if (window.frameElement) void window.parent.StellaTaskCenter?.refresh();
  }
  function clearLogin() {
    get('cx-auth').hidden = get('kimi-device').hidden = true;
    get('cx-auth').removeAttribute('href');
    get('kimi-device-code').textContent = '';
  }
  window.StellaWorkBuddy.harness.setup({run,request,showPage,activity,message,
    apply:data=>render(data), updated});
  get('kimi-install').onclick = () => {
    if (agent !== 'kimi' || get('kimi-install').hidden) return;
    run('正在准备 Kimi 组件，下载可能需要几分钟…', async () => {
      const data = await request('POST', '/api/kimi/install', {authorize_connection:true});
      render(data, switches);
      message.textContent = data.registered ? 'Kimi 组件已就绪。' : '组件已就绪。请登录 Kimi 账号，完成后检查连接并选择资料权限。';
      get(data.registered ? 'cx-check' : 'cx-login').focus();
    });
  };
  async function connectCodex() {
    message.textContent = '正在连接本机 Codex…';
    const data = await request('PUT', '/api/codex/settings?connect=1', {});
    render(data, switches);
    if (data.signed_in === false) {
      message.textContent = '';
      get('cx-status').textContent = '暂未读到 Codex 登录状态。请在桌面版完成登录后重试，或使用下方登录入口。';
      get('cx-login').hidden = false;
      return;
    }
    if (!enabled || !registered) throw new Error('连接尚未完成，请重新打开 Codex 后再试。');
    updated();
    showPage(quick);
    message.textContent = '已连接 Codex。';
  }
  get('cx-check').onclick = () => run('正在检查 ' + agentName() + '…', async () => {
    if (quickCodex) return connectCodex();
    if (agent === 'kimi' && !enabled) get('cx-access').hidden = true;
    const data = await request('POST',base() + '/check');
    render(data,switches);
    if (agent === 'harness') {
      window.StellaWorkBuddy.tasks.models(data.changed_account ? [] : data.model_options || []);
      message.textContent = data.signed_in && !data.changed_account ? '连接检查通过。本次未调用模型。' : '';
      return;
    }
    if (agent !== 'kimi') get('cx-login').hidden = data.signed_in || data.changed_account || data.installed === false;
    get('cx-access').hidden = !data.signed_in || data.changed_account;
    get('cx-start').hidden = !data.signed_in || data.changed_account || !registered || !enabled;
    get('cx-status').textContent = data.changed_account ? '当前账号与授权账号不同，请先撤销旧授权。' :
      data.installed === false ? '未找到命令行工具，请安装后重新检查。' :
      data.signed_in && agent === 'kimi' ? 'Kimi Code 本机已登录。本次检查未调用模型。' + (enabled ? '换账号前请先撤销授权。' : '授权后可测试默认模型。') :
      data.signed_in ? '已通过 ' + data.method + ' 登录' :
      agent === 'kimi' ? '请登录 Kimi 账号，完成官网授权后重新检查。' : 'Codex CLI 尚未登录。若桌面版已登录，请使用下方登录入口。';
    get('cx-usage').textContent = (data.usage || []).map(w =>
      (w.minutes ? w.minutes / 60 + ' 小时' : '本周期') + '已用 ' + w.percent + '%').join(' · ');
    window.StellaWorkBuddy.tasks.models(data.changed_account ? [] : data.model_options || []);
    message.textContent = '';
  });
  get('kimi-test-model').onclick = () => {
    if (!['kimi','harness'].includes(agent) || get('kimi-model-test').hidden) return;
    run('', async () => {
      const result = get('kimi-test-result');
      get('cx-status').textContent = '本机已授权。更换账号前请先撤销授权。';
      result.classList.remove('wb-error');
      result.textContent = '正在测试 ' + agentName() + ' 默认模型…';
      try {
        const data = await request('POST', base() + '/test-model', {test_model:true});
        if (!data.ok) throw new Error('未收到模型回复，请稍后重试。');
        result.textContent = agentName() + ' 默认模型已回复，测试通过。';
      } catch (error) {
        result.classList.add('wb-error');
        result.textContent = '测试未通过。' + error.message;
      }
    });
  };
  get('cx-login').onclick = () => run('正在准备官方登录…', async () => {
    if (agent === 'kimi') {
      if (enabled) throw new Error('请先撤销 Kimi 授权，再重新登录。');
      get('cx-access').hidden = true;
      get('cx-status').textContent = '请在官网完成登录后重新检查 Kimi 连接。';
    }
    clearLogin();
    const {url,code} = await request('POST',base() + '/login');
    if (agent === 'kimi' && code) {
      get('kimi-device-code').textContent = code;
      get('kimi-device').hidden = false;
    }
    get('cx-auth').href = url;
    get('cx-auth').textContent = agent === 'kimi' ? '未自动打开？前往 Kimi 官网登录 ↗' : '前往官方登录，完成后请重新检查 ↗';
    get('cx-auth').hidden = false;
    get('cx-auth').focus();
    message.textContent = agent === 'kimi' ? '在 Kimi 官网输入设备码，完成授权后回到这里，点击「检查 Kimi 连接」。' : '';
  });
  get('cx-access').onclick = () => showPage(access);
  get('cx-start').onclick = () => showPage(quick);

  async function launch() {
    await request('POST', '/api/workbuddy/open');
    message.textContent = state === 'unavailable' ? '登录 WorkBuddy 后，回到这里重新检查。' : '已请求打开 WorkBuddy。';
  }

  for (const element of switches) {
    element.addEventListener('click', () => {
      element.setAttribute('aria-checked', String(!checked(element)));
      message.textContent = '';
      updateSelection();
    });
  }
  discard.addEventListener('click', () => {
    message.textContent = '';
    resetSelection();
    save.focus();
  });

  function savePermissions(mode) {
    if (state === 'conflict' || state === 'unavailable') return showPage(connection);
    const first = !enabled;
    const permissions = {};
    for (const el of switches) {
      const key = el.dataset.workbuddyScope;
      // Only the explicit read + write action may enable a write the user hasn't selected.
      if (mode === 'all') permissions[key] = true;
      else if (mode === 'reads') permissions[key] = !writeSwitches.includes(el) || saved(el);
      else if (mode === 'connect') permissions[key] = enabled ? saved(el) : key === 'knowledge';
      else permissions[key] = checked(el);
    }
    return run(mode === 'connect' ? '正在连接 WorkBuddy…' : '正在保存权限…', async () => {
      const data = await request('PUT', base() + '/settings', permissions);
      welcome = false;
      render(data, mode === 'reads' ? writeSwitches : mode === 'connect' ? switches : []);
      updated();
      if (direct()) {
        showPage(mode === 'reads' ? access : quick);
        message.textContent = '已保存 ' + agentName() + ' 权限。';
        return;
      }
      if (!registered) {
        showPage(connection);
        message.textContent = 'Stella 已保存权限，还需完成 WorkBuddy 配置。';
        return;
      }
      const chosen = mode === 'all' || mode === 'custom';
      if (chosen) reviewed(true);
      showPage(chosen ? quick : (mode === 'reads' || first) ? access : home());
      if (first) {
        await launch();
        if (mode === 'connect') message.textContent = '';
      }
      if (mode === 'reads') {
        message.textContent = '已授权全部读取。' + (writeSwitches.some(changed) ? '新增权限的更改尚未保存。' : '');
      } else if (mode !== 'connect') {
        message.textContent = first
          ? '已保存权限。首次使用，请在 WorkBuddy 的「自定义连接器」中信任并启用 stella-local。'
          : '已保存权限。如看不到新工具，请重新打开 WorkBuddy。';
      }
    });
  }

  check.addEventListener('click', load);
  connect.addEventListener('click', () => {
    if (registered) showPage(enabled ? quick : access);
    else if (state === 'unavailable') void run('正在打开 WorkBuddy…', launch);
    else savePermissions('connect');
  });
  save.addEventListener('click', () => {
    if (!enabled || !registered || switches.some(changed)) return savePermissions('custom');
    reviewed(true);
    showPage(quick);
  });
  grantAll.addEventListener('click', () => savePermissions('reads'));
  grantEverything.addEventListener('click', () => savePermissions('all'));
  openApp.addEventListener('click', () => run('正在打开 WorkBuddy…', launch));
  revoke.addEventListener('click', () => confirmRevoke(get('wb-confirm').hidden));
  get('wb-cancel').addEventListener('click', () => { confirmRevoke(false); revoke.focus(); });
  get('wb-revoke-confirm').addEventListener('click', () => run('正在撤销授权…', async () => {
    const data = await request('DELETE');
    render(direct() ? data : {enabled:false, registered, connection_state:state, permissions:{knowledge:true}});
    updated();
    if (direct()) {
      get('cx-usage').textContent = '';
      window.StellaWorkBuddy.tasks.models([]);
    }
    showPage(connection);
    message.textContent = '已撤销本机授权。';
  }));
  document.getElementById('workbuddy-copy').addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(configuration.value);
      message.textContent = '已复制 Stella 配置。';
    } catch {
      configuration.select();
      message.textContent = '请使用复制快捷键复制已选中的配置。';
    }
  });

  const exampleStatus = document.getElementById('workbuddy-guide-copy-status');
  panel.querySelectorAll('[data-workbuddy-copy]').forEach(button => {
    button.addEventListener('click', async () => {
      const example = document.getElementById(button.dataset.workbuddyCopy);
      button.parentElement.after(exampleStatus);
      try {
        await navigator.clipboard.writeText(example.textContent.trim());
        exampleStatus.textContent = '已复制。请在 WorkBuddy 新建任务中粘贴并发送。';
      } catch {
        const selection = window.getSelection();
        if (selection) {
          const range = document.createRange();
          range.selectNodeContents(example);
          selection.removeAllRanges();
          selection.addRange(range);
        }
        exampleStatus.textContent = '请按复制快捷键复制选中的示例。';
      }
    });
  });

  panel.addEventListener('apex:workbuddy-activity', () => {
    // Selecting a shortcut creates an activity receipt, not a new conversation.
    if (!get(activity).closest('section').hidden && !get('wb-receipts').hidden) window.StellaWorkBuddy.workspace.refreshHistory();
  });
  panel.addEventListener('apex:workbuddy-access', event => {
    if (busy) return;
    const { data, scope } = event.detail;
    if (data?.agent && data.agent !== agent) return;
    welcome = false;
    if (data) render(data, enabled && data.enabled ? switches : []);
    showPage(registered ? access : connection);
    if (currentPage !== access) return;
    const field = switches.find(el => el.dataset.workbuddyScope === scope);
    if (!field) return;
    const extra = field.closest('details');
    if (extra) extra.open = true;
    field.focus({preventScroll:true});
    field.scrollIntoView({block:'center'});
  });
  // A hidden agent must never take over a new request. Leave an already edited draft
  // with its recipient until the user explicitly switches, just like an open reply.
  window.addEventListener('apex:task-display', () => {
    if (!loaded) return;
    renderHeading();
    const wb = window.StellaWorkBuddy;
    if (!center.display.visible.includes(agent) || welcome && center.display.visible.length === 1) {
      if (busy || wb.opening() || wb.tasks.busy() || wb.tasks.hasDraft()) {
        message.textContent = '此入口已隐藏。当前任务保留在原智能体，切换后生效。';
        return;
      }
      void switchAgent(center.preferred());
    }
  });
  void load();
})();
