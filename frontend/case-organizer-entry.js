/* The workspace opens a normal file-management tab. An independently opened
   tool can also navigate here and back without throwing away its unsent work. */
(() => {
  'use strict';
  const standalone = document.getElementById('organizerPage');
  const shell = window.frameElement && typeof parent.openCaseOrganizerTab === 'function';
  let dispose, previous, request;
  function taskCenter() {
    if (!standalone || !shell) return window;
    return parent.document.querySelector('iframe.workbuddy-frame')?.contentWindow;
  }
  function back() {
    if (!standalone) return history.back();
    if (shell) return parent.returnFromCaseOrganizer(window);
    const id=Number(new URLSearchParams(location.search).get('case_id'));
    if (id>0) location.assign('/case-files?case_id='+id);
    else location.assign('/');
  }
  function openView(caseId, view, target, {automatic=false,title=''}={}) {
    if (shell && typeof parent.openCaseOrganizerView === 'function') {
      return parent.openCaseOrganizerView(window, view, target, {caseId:Number(caseId),title,automatic});
    }
    if (!standalone && window.StellaFileViews && dispose) {
      addEventListener('popstate', () => StellaFileViews.openResult({caseId,view,target,automatic}), {once:true});
      return history.back();
    }
    const query = new URLSearchParams({case_id:caseId,view,target});
    if (title) query.set('title',title);
    if (shell) throw new Error('当前工作区仍是旧版，请保存工作后重新载入 Stella。');
    if (automatic && standalone) return location.replace('/case-files?' + query);
    if (automatic && dispose) {
      // Independent workbench. Keep its unsent work mounted, even if the
      // browser would block a new window opened by the completion poll.
      const page = document.getElementById('organizerPage');
      dispose();
      const frame = document.createElement('iframe');
      frame.title = '多维文件管理';
      frame.src = '/case-files?' + query;
      const close = document.createElement('button');
      close.className = 'button';
      close.textContent = '返回来源页面';
      close.onclick = back;
      page.classList.add('org-manager');
      page.replaceChildren(close,frame);
      dispose = () => frame.remove();
      return;
    }
    window.open('/case-files?' + query, '_blank', 'noopener');
  }
  function route() {
    const active = history.state?.stellaOrganizer && request && location.hash==='#organizer';
    if (active && !dispose) {
      const main = document.createElement('main');
      main.id='organizerPage';
      previous={title:document.title,focus:document.activeElement,top:scrollY};
      document.title='整理案件文件夹';
      document.body.classList.add('organizer-route');
      document.body.append(main);
      window.dispatchEvent(new Event('apex:organizer-route'));
      dispose = window.StellaOrganizer.mount({...request,onBack:back});
    } else if (!active && dispose) {
      dispose();
      dispose=null;
      document.getElementById('organizerPage')?.remove();
      document.body.classList.remove('organizer-route');
      document.title=previous.title;
      window.dispatchEvent(new Event('apex:organizer-route'));
      previous.focus?.focus?.({preventScroll:true});
      scrollTo(0,previous.top);
    }
  }
  function open({caseId,title,agent='native',draftId='',audit=false}) {
    caseId=Number(caseId);
    if (!Number.isSafeInteger(caseId) || caseId<=0) return;
    const options = {caseId,title,agent,draftId,audit};
    if (shell) return parent.openCaseOrganizerTab(window,options);
    if (standalone || dispose) return;
    request=options;
    history.pushState({stellaOrganizer:true},'','#organizer');
    route();
  }
  window.StellaOrganizerEntry={open,taskCenter,openView};
  if (!standalone) {
    addEventListener('popstate',route);
    return;
  }
  const query = new URLSearchParams(location.search);
  const caseId=Number(query.get('case_id'));
  if (!Number.isSafeInteger(caseId) || caseId<=0 || !window.StellaOrganizer) {
    standalone.textContent='请从案件文件页重新打开整理页面。';
    return;
  }
  window.StellaOrganizer.mount({
    caseId,agent:query.get('agent')||'native',draftId:query.get('draft_id')||'',audit:query.get('audit')==='1',onBack:back
  });
})();
