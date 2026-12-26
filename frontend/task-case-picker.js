// Only the current composer owns this selection. Never persist paths in templates.
window.StellaTaskCasePicker = function(host, {node,button,api,localData,check,commit}) {
  const root='__CASE_ROOT__';
  let panel;
  async function bindingFor(case_id) {
    const result=await api('case-scope',{case_id});
    if (result.access!=='agent_read_v1' || !result.binding) throw new Error('服务尚未更新，请稍后重新打开任务中心。');
    return result;
  }
  function render(target) {
    panel=null;
    host.replaceChildren();
    host.hidden=!target;
    if(!target) return;
    const current=target.scope;
    const paths=current?.paths || [];
    const whole=paths[0]===root;
    const folders=paths.filter(p=>p.endsWith('/')).length;
    const label=whole ? '整个案件文件夹' : [
      folders && folders+' 个文件夹', paths.length>folders && (paths.length-folders)+' 个文件'
    ].filter(Boolean).join('、');
    const trigger=button(current ? label+' · 自主调阅' : '选择案件文件或文件夹',toggle,'wb-tool');
    trigger.append(node('i','','wb-chevron'));
    trigger.id='wb-scope-trigger';
    trigger.title=whole?'含子文件夹，排除办案成果':paths.join('\n');
    trigger.setAttribute('aria-expanded','false');
    const line=node('div','','wb-compose-tools');
    line.append(trigger);
    if(current) line.append(button('移除范围',()=>commit(null),'wb-link'));
    host.append(line);
    function close() {
      panel?.remove(); panel=null;
      trigger.setAttribute('aria-expanded','false');
      trigger.focus({preventScroll:true});
    }
    async function toggle() {
      if(panel) return close();
      if(!check(trigger)) return;
      const view=panel=node('div','','wb-scope-panel');
      trigger.setAttribute('aria-expanded','true');
      const tools=node('div','','wb-compose-tools');
      const info=node('small','正在核对案件目录…');
      info.setAttribute('role','status');
      const list=node('div','','apf-picker');
      list.id='wb-scope-tree';
      view.append(info,tools,list);
      host.append(view);
      view.onkeydown=e=>{if(e.key==='Escape' && !e.isComposing) {e.stopPropagation();close();}};
      let binding, access;
      try {
        ({binding,access}=await bindingFor(target.case_id));
      }
      catch(error) {
        if(panel===view) {
          info.textContent=error.message+' 请在案件详情中检查文件夹绑定。';
          tools.append(button('收起',close,'wb-link'));
        }
        return;
      }
      if(panel!==view) return;
      const changed=current?.binding && current.binding!==binding;
      const chosen=new Set(whole || changed ? [] : paths);
      const tree=new Map(), items=new Map(), expanded=new Set(), loading=new Set();
      const apply=button('',()=>finish([...chosen]),'wb-tool');
      const search=node('input','','form-input');
      search.type='search'; search.placeholder='搜索本案文件或子文件夹';
      search.setAttribute('aria-label',search.placeholder);
      info.textContent=(changed?'绑定已变更，请重新勾选。':'')+
        '文件夹含子目录，排除办案成果和链接。发送后，智能体可自行查阅所选范围内全部支持的原件，文件名、正文和页图可能发往云端。';
      const all=button('整个案件文件夹 · 自主调阅',()=>finish([root]));
      all.setAttribute('aria-pressed',String(whole && !changed));
      tools.append(all,search,apply,button('取消',close,'wb-link'));
      const msg=node('small');
      msg.setAttribute('role','status');
      view.append(msg);
      const base='case-manager/cases/'+target.case_id+'/local-files/';
      let hits=null, timer, seq=0, limit=120;
      function finish(paths) {
        if(panel===view && paths.length) commit({paths,binding,access});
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
            const covered=[...chosen].some(k=>k.endsWith('/') && k!==key && path.startsWith(k));
            const unavailable=item.ai_excluded || (!folder && !item.ai_supported);
            const open=folder && expanded.has(path);
            rows.push(ApexFilePicker.row(item,{depth,checked:covered || chosen.has(key),
              mixed:folder && !chosen.has(key) && [...chosen].some(k=>k.startsWith(key)),
              disabled:covered || unavailable,openable:folder && !hits,openDisabled:!!item.ai_excluded,
              expanded:folder && !hits ? open : undefined,loading:loading.has(path),
              detail:hits ? path : '',meta:unavailable?'不可调阅':covered?'已含在上级目录':''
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
        apply.textContent='使用所选'+(chosen.size?'（'+chosen.size+'）':'');
        apply.disabled=!chosen.size;
        apply.title=[...chosen].join('\n');
      }
      async function load(path) {
        if(tree.has(path) || loading.has(path)) return draw();
        loading.add(path); draw();
        try {
          const data=await localData(base+'list?path='+encodeURIComponent(path));
          tree.set(path,data.items);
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
        if(!query) {hits=null;draw();return;}
        timer=setTimeout(async()=>{
          if(panel!==view) return;
          try {
            const data=await localData(base+'search?q='+encodeURIComponent(query)+'&fuzzy=true');
            if(seq===version) {hits=data.items;draw();}
          } catch(error) {if(seq===version) msg.textContent=error.message;}
        },230);
      };
      await load('');
    }
  }
  let cancelReview, generation=0;
  async function approve(target,recipient,open) {
    const scope=target.scope, version=++generation;
    if (!scope.binding) {
      Object.assign(scope,await bindingFor(target.case_id));
      if (version!==generation) return null;
    }
    const review=await api('case-review',{case_id:target.case_id,scope});
    if (version!==generation) return null;
    if (review.recipient!==recipient || !review.review_id || !review.names?.length)
      throw new Error('请重新核对接收方和选材。');
    return new Promise(resolve=>{
      const view=node('div','','wb-sheet');
      view.id='wb-case-review';
      view.setAttribute('role','group');
      view.setAttribute('aria-label','核对本次原件授权');
      const names=node('div','','wb-prompt');
      names.style.cssText='max-height:min(24vh,240px);overflow:auto;white-space:pre-wrap;overscroll-behavior:contain';
      names.tabIndex=0;
      names.textContent=review.names.map((name,i)=>(i+1)+'. '+name).join('\n');
      const actions=node('div','','wb-compose-tools');
      function finish(yes) {
        view.remove();
        cancelReview=null;
        resolve(yes ? {...scope,approved_for:recipient,review_id:review.review_id} : null);
      }
      cancelReview=()=>finish(false);
      const back=button('返回调整',cancelReview);
      const confirm=button(open?'授权并交给 '+recipient:'授权 WorkBuddy 并复制指令',()=>finish(true),'btn-primary');
      confirm.id='wb-approve-case';
      actions.append(back,confirm);
      view.append(node('strong',recipient+' · '+review.summary),node('small',target.title),names,
        node('small','仅本次任务有效。'+recipient+' 可自行检索和读取以上每份文件。文件名、正文和页图可能发送到该智能体使用的云端模型。'),actions);
      view.onkeydown=e=>{if(e.key==='Escape') finish(false);};
      document.getElementById('wb-compose').after(view);
      back.focus({preventScroll:true});
      view.scrollIntoView({block:'nearest'});
    });
  }
  return {render,approve,bindingFor,cancel:()=>{++generation;cancelReview?.();},editing:()=>!!panel};
};
