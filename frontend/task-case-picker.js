// Only the current composer owns this selection. Never persist paths in templates.
window.StellaTaskCasePicker = function(host, {node,button,icon,api,localData,check,commit}) {
  const root='__CASE_ROOT__';
  const byName=new Intl.Collator('zh-CN',{numeric:true});
  let panel, timer;
  function dismiss() {
    clearTimeout(timer);
    panel?.close();
    panel?.remove();
    panel=null;
  }
  async function bindingFor(case_id) {
    const result=await api('case-scope',{case_id});
    if (result.access!=='agent_read_v1' || !result.binding) throw new Error('服务尚未更新，请稍后重新打开任务中心。');
    return result;
  }
  function render(target,materialAccess) {
    dismiss();
    host.replaceChildren();
    host.hidden=!target;
    if(!target) return;
    const current=target.scope;
    const paths=current?.paths || [];
    const whole=paths[0]===root;
    const folders=paths.filter(p=>p.endsWith('/')).length;
    const label=whole ? '整个案件文件夹' : folders===paths.length ? folders+' 个文件夹' :
      paths.length+(folders?' 项本案材料':' 个文件');
    const trigger=button(current ? label+' · 调整' : materialAccess ? '选取本案材料' : '开启材料权限',openPanel);
    trigger.prepend(icon('folder'));
    trigger.id='wb-scope-trigger';
    trigger.title=whole?'含子文件夹，排除办案成果':current?paths.join('\n'):'从关联案件的文件夹中选择本次可调阅的原件';
    trigger.setAttribute('aria-haspopup','dialog');
    host.append(trigger);
    function close() {
      dismiss();
      trigger.focus({preventScroll:true});
    }
    async function openPanel() {
      if(panel || (!current && !check(trigger))) return;
      const view=panel=node('dialog','','wb-scope-panel apf-picker');
      view.setAttribute('aria-labelledby','wb-scope-heading');
      const header=node('header'), title=node('div'), heading=node('h2','选取本案材料');
      heading.id='wb-scope-heading';
      title.append(heading,node('p',target.title));
      const exit=button('',close,'wb-scope-close');
      exit.setAttribute('aria-label','关闭选材');
      exit.append(node('i','','apex-close-icon'));
      header.append(title,exit);
      const tools=node('div','','wb-scope-tools');
      const info=node('small','正在核对案件目录…');
      info.setAttribute('role','status');
      const list=node('div');
      list.id='wb-scope-tree';
      const footer=node('footer'), actions=node('div','','wb-scope-actions');
      if(current) actions.append(button('移除本案材料',()=>{dismiss();commit(null);},'wb-link'));
      actions.append(button('取消',close,'btn-secondary'));
      footer.append(info,actions);
      view.append(header,footer);
      host.append(view);
      view.oncancel=e=>{e.preventDefault();close();};
      view.onkeydown=e=>{if(e.key==='Escape') e.stopPropagation();};
      view.showModal();
      if(!materialAccess) {
        info.textContent='请开启「材料与归档」权限，或移除本案材料。';
        actions.append(button('开启材料权限',()=>{close();check(trigger);},'btn-primary'));
        return;
      }
      let binding, access;
      try {
        ({binding,access}=await bindingFor(target.case_id));
      }
      catch(error) {
        if(panel===view) {
          info.textContent=error.message+' 请在案件详情中检查文件夹绑定。';
          actions.append(button('重试',()=>{dismiss();openPanel();},'btn-primary'));
        }
        return;
      }
      if(panel!==view) return;
      const changed=current?.binding && current.binding!==binding;
      const chosen=new Set(whole || changed ? [] : paths);
      let useAll=whole && !changed;
      const tree=new Map(), items=new Map(), expanded=new Set(), loading=new Set();
      const apply=button('',()=>{
        const paths=useAll?[root]:[...chosen];
        if(panel!==view || !paths.length) return;
        dismiss();
        commit({paths,binding,access});
      },'btn-primary');
      actions.append(apply);
      const field=node('label','','apf-search'), search=node('input');
      search.type='search'; search.placeholder='搜索本案文件或文件夹';
      search.setAttribute('aria-label',search.placeholder);
      field.append(icon('find_case'),search);
      info.textContent='文件夹含子目录，排除办案成果、隐藏项和链接。发送前请核对清单。授权后，智能体可按需调阅原件，文件名、正文和页图可能发往云端。';
      if(changed) header.after(node('small','案件目录绑定已变更，请重新选取材料。','wb-scope-warning'));
      const modes=node('div','','wb-scope-modes');
      modes.setAttribute('role','group');
      modes.setAttribute('aria-label','本次调阅范围');
      const some=button('按需勾选',()=>mode(false));
      const all=button('整个案件文件夹',()=>mode(true));
      modes.append(some,all);
      tools.append(modes,field);
      const selected=node('div','','wb-scope-selected');
      selected.setAttribute('aria-label','已选本案材料');
      selected.setAttribute('role','group');
      const msg=node('small');
      msg.setAttribute('role','status');
      footer.before(tools,list,selected,msg);
      const base='case-manager/cases/'+target.case_id+'/local-files/';
      let hits=null, seq=0, limit=120;
      function mode(value) {
        useAll=value;
        some.setAttribute('aria-pressed',String(!useAll));
        all.setAttribute('aria-pressed',String(useAll));
        void load('');
      }
      function draw() {
        if(view!==panel) return;
        const offset=list.scrollTop;
        const active=list.contains(document.activeElement) && document.activeElement.closest('.apf-row');
        const control=document.activeElement.matches('input') ? '.apf-check' : '.apf-open';
        const rows=[];
        let more=false;
        function branch(entries,depth) {
          for(const item of entries || []) {
            if(rows.length>=limit) {more=true;break;}
            const {path,is_directory:folder}=item;
            items.set(path,item);
            const key=folder ? path+'/' : path;
            const covered=useAll || [...chosen].some(k=>k.endsWith('/') && k!==key && path.startsWith(k));
            const unavailable=item.ai_excluded || (!folder && !item.ai_supported);
            const open=folder && expanded.has(path);
            rows.push(ApexFilePicker.row(item,{depth,checked:!unavailable && (covered || chosen.has(key)),
              mixed:folder && !covered && !chosen.has(key) && [...chosen].some(k=>k.startsWith(key)),
              disabled:covered || unavailable,openable:folder && !hits,openDisabled:!!item.ai_excluded,
              expanded:folder && !hits ? open : undefined,loading:loading.has(path),
              rowClass:covered?'covered':'',detail:hits ? path : '',meta:unavailable?'不可调阅':covered && !useAll?'已含在上级目录':''
            }));
            if(open && !hits) branch(tree.get(path),depth+1);
          }
        }
        branch(hits || tree.get(''),0);
        list.innerHTML=rows.join('');
        ApexFilePicker.sync(list);
        if(more) list.append(button('显示更多',()=>{limit+=120;draw();},'wb-link'));
        if(!rows.length) list.append(node('small',loading.size?'正在读取目录…':hits?'没有匹配项':'目录为空'));
        list.scrollTop=offset;
        if(active) [...list.children].find(e=>e.dataset.path===active.dataset.path)?.querySelector(control)?.focus({preventScroll:true});
        apply.textContent='使用所选'+(!useAll && chosen.size?'（'+chosen.size+'）':'');
        apply.disabled=!useAll && !chosen.size;
        apply.title=useAll?'整个案件文件夹':[...chosen].join('\n');
        selected.replaceChildren();
        if(useAll || !chosen.size) {
          const tip=search.value.trim()?'搜索仅筛选列表，不改变调阅范围。':'如需限定范围，请切换到「按需勾选」。';
          selected.append(node('small',useAll?'已选整个案件文件夹。'+tip:'勾选左侧方框即可选取，点文件夹名称可展开目录。'));
          return;
        }
        for(const key of chosen) {
          const name=key.replace(/\/$/,'').split('/').pop();
          const remove=button('',()=>{
            chosen.delete(key);
            draw();
            (selected.querySelector('button') || search).focus({preventScroll:true});
          },'wb-scope-file');
          remove.append(icon(key.endsWith('/')?'folder':'notes'),node('span',name),node('i','','apex-close-icon-sm'));
          remove.title=key;
          remove.setAttribute('aria-label','取消选择 '+key);
          selected.append(remove);
        }
      }
      async function load(path) {
        if(tree.has(path) || loading.has(path)) return draw();
        loading.add(path); draw();
        try {
          const data=await localData(base+'list?path='+encodeURIComponent(path));
          tree.set(path,data.items.sort((a,b)=>Number(!!b.is_directory)-Number(!!a.is_directory) ||
            byName.compare(a.name,b.name)));
        } catch(error) { msg.textContent=error.message; expanded.delete(path); }
        finally { loading.delete(path); draw(); }
      }
      ApexFilePicker.attach(list,{
        open(path) {
          if(expanded.delete(path)) draw();
          else {expanded.add(path);void load(path);}
        },
        change(path,on) {
          const folder=items.get(path).is_directory;
          const key=folder ? path+'/' : path;
          if(!on) chosen.delete(key);
          else {
            if(folder) for(const old of chosen) if(old.startsWith(key)) chosen.delete(old);
            chosen.add(key);
            if(chosen.size>200) {chosen.delete(key);msg.textContent='最多勾选 200 项，可以直接选择文件夹。';}
          }
          draw();
        }
      });
      search.oninput=()=>{
        const query=search.value.trim(), version=++seq;
        clearTimeout(timer);limit=120;
        msg.textContent='';
        list.scrollTop=0;
        if(!query) {hits=null;draw();return;}
        timer=setTimeout(async()=>{
          if(panel!==view) return;
          try {
            const data=await localData(base+'search?q='+encodeURIComponent(query)+'&fuzzy=true');
            if(seq===version) {hits=data.items;draw();}
          } catch(error) {if(seq===version) msg.textContent=error.message;}
        },230);
      };
      mode(useAll);
    }
  }
  let cancelReview, generation=0;
  async function approve(target,recipient,open,{retentionNote,fullAccess,caseOption=false,mode='',draftScope}={}) {
    const scope=draftScope?.scope||target.scope, version=++generation;
    if (!scope.binding) {
      Object.assign(scope,await bindingFor(target.case_id));
      if (version!==generation) return null;
    }
    let review=draftScope?.ticket||await api('case-review',{case_id:target.case_id,scope});
    if (version!==generation) return null;
    if (review.recipient!==recipient || !review.review_id || !review.names?.length)
      throw new Error('请重新核对接收方和选材。');
    return new Promise(resolve=>{
      const view=node('div','','wb-sheet');
      view.id='wb-case-review';
      view.setAttribute('role','group');
      view.setAttribute('aria-label','核对本次原件授权');
      const total=review.names.length;
      const heading=node('div','','wb-grant-row');
      heading.append(node('strong','允许 '+recipient+' 读取这 '+total+' 份原件？'));
      const names=node('div','','wb-prompt');
      names.id='wb-grant-files';
      names.tabIndex=0;
      function showNames(all) {
        const files=all?review.names:review.names.slice(0,3);
        names.textContent=files.map((name,i)=>(i+1)+'. '+name).join('\n');
        names.scrollTop=0;
      }
      if(total>3) {
        const label='查看全部 '+total+' 份';
        const toggle=button(label,()=>{
          const all=toggle.getAttribute('aria-expanded')!=='true';
          toggle.textContent=all?'收起清单':label;
          toggle.setAttribute('aria-expanded',String(all));
          showNames(all);
        },'wb-link');
        toggle.setAttribute('aria-expanded','false');
        toggle.setAttribute('aria-controls',names.id);
        heading.append(toggle);
      }
      showNames(false);
      view.append(heading,node('span',target.title),names,
        node('small','本次授权包括清单中的全部原件。文件名、正文和页图可能发往云端模型。'));
      const selected=new Set();
      let caseOnly=caseOption && !fullAccess && target.onlySelected===true;
      const tools=node('div','','wb-grant-row wb-grant-option');
      const boundary=node('small');
      function describe() {
        if(recipient==='WorkBuddy') boundary.textContent=caseOnly
          ? '只限制 WorkBuddy 通过本任务向 Stella 查询的内容。其他连接、插件和本机文件权限不变。'
          : 'WorkBuddy 仍可按原有权限查询其他资料、访问本机文件。';
        else if(caseOnly) boundary.textContent='本次只使用你提供的材料和本地核对工具。关闭终端、插件、知识库、联网检索和建案功能。';
        else if(mode==='native'||fullAccess) boundary.textContent=recipient+' 还可读取任务目录外的文件、调用插件。'+(fullAccess?'完全访问须另行确认。':'');
        else boundary.textContent=recipient+' 通过已授权的 Stella 工具读取资料。';
      }
      if(caseOption&&!fullAccess) {
        const only=button(recipient==='WorkBuddy'?'限制本次 Stella 查询':'只用本次提供的材料',()=>{
          caseOnly=!caseOnly;
          only.setAttribute('aria-pressed',String(caseOnly));
          describe();
        },'wb-grant-switch');
        only.id='wb-case-only';
        only.setAttribute('aria-pressed',String(caseOnly));
        only.setAttribute('aria-describedby','wb-grant-boundary');
        tools.append(only);
      }
      describe();
      boundary.id='wb-grant-boundary';
      tools.append(boundary);
      const history=node('div','','wb-grant-history');
      const extra=node('div','','wb-grant-details');
      extra.id='wb-review-details';
      extra.hidden=true;
      const list=node('div','','wb-review-list');
      const hint=node('span');
      hint.setAttribute('role','status');
      const guide=node('div','','wb-review-guide');
      guide.hidden=true;
      const title=node('div','','wb-grant-row');
      const examples=node('small');
      const load=button('',async ()=>{
        if(!extra.hidden || list.childElementCount) {
          extra.hidden=!extra.hidden;
          load.setAttribute('aria-expanded',String(!extra.hidden));
          return;
        }
        extra.hidden=false;
        load.setAttribute('aria-expanded','true');
        load.disabled=confirm.disabled=true;
        guide.hidden=true;
        hint.textContent='正在本机查找与这批原件匹配的记录…';
        try {
          const next=await api('case-review',{case_id:target.case_id,scope,with_reviews:true});
          if(version!==generation||!view.isConnected) return;
          if(next.recipient!==recipient||!next.review_id||JSON.stringify(next.names)!==JSON.stringify(review.names)) {
            hint.textContent='原件清单有变化，请返回调整后重新授权。';
            return;
          }
          review=next;
          confirm.disabled=false;
          if(!next.reviewed?.length) {
            hint.textContent='这批原件没有匹配的记录。可以直接交办，不用先核对。';
            guide.hidden=false;
            return;
          }
          for(const row of next.reviewed) {
            const entry=button('',()=>{
              if(!selected.delete(row.key)) selected.add(row.key);
              entry.setAttribute('aria-pressed',String(selected.has(row.key)));
              count();
            },'wb-review-item');
            entry.setAttribute('aria-pressed','false');
            const against=row.decision==='确认存在反证';
            const label=against?'原文与这句话矛盾':row.decision==='确认初核支持'?'原文支持这句话':row.decision;
            if(against) entry.classList.add('wb-review-against');
            entry.append(node('strong',[label,row.date].filter(Boolean).join(' · ')),node('span',row.statement));
            if(row.note) entry.append(node('small','你的意见　'+row.note));
            entry.append(node('small',row.sources.map(r=>[next.names[r.file_id-1],r.locator].filter(Boolean).join(' ')).join('、')));
            list.append(entry);
          }
          count();
        } catch(error) {
          hint.textContent='没能加载之前的记录。'+error.message;
          confirm.disabled=false;
        } finally {load.disabled=confirm.disabled;}
      },'wb-grant-disclosure');
      function count() {
        load.textContent=selected.size?'已选 '+selected.size+' 条记录':'附上我确认过的记录（可选）';
        load.append(node('i','','wb-chevron'));
        if(!selected.size) examples.textContent='来自本案的「核对文书事实」和「案件时间轴」';
        else examples.textContent=recipient+' 可查看所选内容、出处和你的意见';
        if(list.childElementCount) hint.textContent='找到 '+review.reviewed.length+' 条。只附上你勾选的记录，再点一次可取消。';
      }
      load.id='wb-review-facts';
      load.setAttribute('aria-expanded','false');
      load.setAttribute('aria-controls',extra.id);
      count();
      title.append(load,examples);
      const how=node('div','','wb-grant-row');
      how.append(node('strong','在哪里确认？'));
      // Leave the draft and its selection intact. Return through a fresh authorization.
      if(window.frameElement && typeof parent.openCaseWorkflowsTab==='function') {
        how.append(button('去核对文书事实',()=>{
          finish(false);
          parent.openCaseWorkflowsTab(target.case_id,target.title,'fact');
        },'wb-link'));
      } else {
        const link=node('a','去核对文书事实','wb-link');
        link.href='/case-workflows?case_id='+encodeURIComponent(target.case_id)+'&mode=fact';
        link.target='_blank';
        link.rel='noopener';
        link.onclick=()=>finish(false);
        how.append(link);
      }
      guide.append(how,
        node('span','在「核对文书事实」里，选文书或粘贴一句话，选证据，点「开始核对」。'),
        node('span','例如，回单与文书金额不符，点「确认有矛盾」再点「保存我的判断」。'),
        node('span','已有时间轴？点开事件，核实后点「确认」并「保存」。'),
        node('small','跳转不会发送任务。返回后重新交办，选中同一版原件即可查找。'));
      extra.append(hint,list,guide);
      history.append(title,extra);
      view.append(tools,history);
      let keepOnce;
      if(retentionNote) {
        const choices=node('div','','wb-compose-tools');
        choices.setAttribute('role','group');
        choices.setAttribute('aria-label','本次成果保存期限');
        const temporary=button('仅临时使用',()=>choose(''));
        const save=button('本次保存 7 天',()=>choose('7'));
        const permanent=button('长期保留',()=>choose('always'));
        function choose(value) {
          keepOnce=value;
          temporary.setAttribute('aria-pressed',String(!value));
          save.setAttribute('aria-pressed',String(value==='7'));
          permanent.setAttribute('aria-pressed',String(value==='always'));
        }
        choose('always');
        choices.append(permanent,save,temporary);
        view.append(choices,node('small',retentionNote));
      }
      const actions=node('div','','wb-compose-tools');
      function finish(yes) {
        view.remove();
        cancelReview=null;
        resolve(yes ? {scope:{...scope,approved_for:recipient,review_id:review.review_id,
          ...(caseOnly?{case_only:true}:{}),...(selected.size?{review_keys:[...selected]}:{})},keepOnce} : null);
      }
      cancelReview=()=>finish(false);
      const back=button('返回调整',cancelReview);
      const confirm=button(fullAccess?'授权选材并核对完全访问':open?'授权并交给 '+recipient:'授权 WorkBuddy 并复制指令',()=>finish(true),'btn-primary');
      confirm.id='wb-approve-case';
      actions.append(back,confirm);
      view.append(actions);
      view.onkeydown=e=>{if(e.key==='Escape' && !e.isComposing) {e.stopPropagation();finish(false);}};
      document.getElementById('wb-compose').after(view);
      if(draftScope) load.click();
      back.focus({preventScroll:true});
      view.scrollIntoView({block:'nearest'});
    });
  }
  return {render,approve,bindingFor,cancel:()=>{++generation;dismiss();cancelReview?.();},editing:()=>!!panel};
};
