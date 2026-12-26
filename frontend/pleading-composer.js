// An in-memory composer owned by the existing task tab. No paths, sample text or case notes in browser storage.
window.StellaPleadings = function({node,button,icon,api,apiBase,compose,checkReady,notice,prefill,isolated,getCurrent,slots,relate,draftContext,draftRole,feedback}) {
  const {goals,stages,stage,recommend,suggested,groups,evidence,common} = window.StellaPleadingGoals;
  const make = (cls,...children) => { const el=node('div','','pl-'+cls); el.append(...children); return el; };
  const note = t=>node('small',t);
  const run = async fn=>{try {await fn();} catch(e) {notice(e.message);}};
  const act = (text,fn,cls='wb-tool')=>button(text,()=>run(fn),cls);
  function toggle(text,checked,fn,cls='pl-option') {
    const label=node('label','',cls), input=node('input');
    input.type='checkbox'; input.checked=checked; input.onchange=()=>fn(input.checked);
    label.append(input,node('span',text));
    return label;
  }
  function input(value,placeholder,fn) {
    const field=node('input','','pl-input');
    field.type='text'; field.value=value||''; field.placeholder=placeholder;
    field.setAttribute('aria-label',placeholder);
    field.oninput=()=>fn(field.value);
    return field;
  }
  function fold(text,open=false,onchange) {
    const box=node('details','','pl-fold');
    box.append(node('summary',text)); box.open=open;
    if(onchange) box.ontoggle=()=>{if(box.isConnected) onchange(box.open);};
    return box;
  }
  function choices(list,value,fn) {
    const row=make('choices');
    for(const [k,name] of list) {
      const b=act(name,()=>fn(k));
      b.setAttribute('aria-pressed',String(value===k)); row.append(b);
    }
    return row;
  }
  const cases = new Map();
  const labels={both:'行文与版式',writing:'仅仿行文',layout:'仅套版式'};
  let state, parked;
  const nav=document.getElementById('wb-pleadings');
  const draftActions=document.getElementById('wb-draft-actions');
  const match = (s)=>state===s && getCurrent().flow===s.flow && getCurrent().target===s.target && getCurrent().agent===s.agent;
  const flag = (path,list)=>list.some(x=>path===x || (x.endsWith('/')&&path.startsWith(x)));
  const filtered = (s,value)=>s.names.filter(n=>!flag(n,s.exclude) && flag(n,s[value]));
  function selected(s) {
    return [...s.goals].filter(id=>!evidence.includes(id)).concat(evidence.filter(id=>s.goals.has(id)));
  }
  function resetReferences(s) {
    s.switched=selected(s).some(id=>s.items[id]?.skill||s.items[id]?.samples?.length);
    s.items=s.items.custom?{custom:{title:s.items.custom.title}}:{};
  }
  function switchPausedAgent() {
    if(parked) resetReferences(parked.resume);
  }
  function recompute(s,typing=false) {
    const {files,notes} = getCurrent();
    if(!typing) {
      const priority=filtered(s,'priority');
      s.sources=[...files.flatMap(f=>f.folder?.names || [f.name]),...(priority.length?priority:s.names.filter(n=>!flag(n,s.exclude)))];
    }
    s.rows=recommend(s.identity,s.stage,s.sources,notes);
    s.recommended=suggested(s.rows,notes);
    if(!s.edited) {
      s.goals=new Set(s.recommended);
      const custom=s.rows.find(r=>r.id==='custom'&&r.selected);
      if(custom) (s.items.custom ||= {}).title=custom.title;
      else if(s.items.custom) delete s.items.custom.title;
    }
  }
  function sync() {
    const {flow,target,agent} = getCurrent();
    if(flow?.id!=='pleadings') { state=null; draftActions.querySelector('.pl-history')?.remove(); return; }
    if(!state || state.flow!==flow || state.target!==target || state.agent!==agent) {
      discardPaused();
      let saved=flow.resume;
      delete flow.resume;
      if(saved?.items) {
        // Keep each edit independent while retaining file identity for internal
        // materials and the chosen layout sample.
        const items={};
        for(const [kind,item] of Object.entries(saved.items)) {
          items[kind]={...item};
          if(item.samples) items[kind].samples=[...item.samples];
        }
        saved={...saved,items,goals:new Set(saved.goals),privateFiles:new Set(saved.privateFiles)};
      }
      const same=state?.flow===flow && state?.target===target;
      if(!saved && state?.flow===flow && !state.target && target) {
        const {items,goals,edited,mode,privateFiles}=state;
        saved={items,goals,edited,mode,privateFiles,linking:true};
      }
      const s=state={
        flow,target,agent,items:{},goals:new Set(),names:[],rows:[],
        stage:'',identity:'',priority:flow.priority||[],exclude:[],internal:[],mode:'draft',autosave:true,
        waiting:true,ctx:{},library:{skills:[],presets:{},documents:{}},history:[],privateFiles:new Set(),
        ...(same?{...state,agent,waiting:true,library:{skills:[],presets:{},documents:{}},history:[],loading:false,
          token:null,
          showHistory:false,historyView:null,historyError:'',initError:''}:{}),...saved
      };
      if(same) resetReferences(s);
      flow.priority=[];
      const case_id=target?.case_id;
      const context=case_id?api('pleading-context',{case_id}):Promise.resolve({});
      const history=case_id?api('pleading-history',{case_id}).catch(e=>({items:[],error:e.message})):Promise.resolve({items:[]});
      Promise.all([context,api('pleading-skills',{}),history]).then(([ctx,library,versions])=>{
        if(!match(s)) return;
        s.ctx=ctx; s.library=library; s.history=versions.items; s.historyError=versions.error;
        if(!same&&(!saved||saved.linking)) {
          const clients=ctx.clients||[];
          s.identity=clients.map(x=>[x.name,x.role].filter(Boolean).join(' · ')).join('、');
          s.stage=stage(ctx,s.identity);
          s.autosave=!!ctx.binding;
        }
        if(!same && ctx.binding && target.scope===undefined)
          target.scope={paths:['__CASE_ROOT__'],access:ctx.access,binding:ctx.binding};
        s.waiting=false;
        compose();
      }).catch(e=>{ if(match(s)){s.initError=e.message; compose();} });
    }
    const s=state;
    if(!s.waiting && s.token!==target?.scope) {
      s.token=target?.scope; s.names=[]; s.error=''; s.loading=false;
      if(s.token) {
        const scope=s.token;
        s.loading=true;
        api('case-review',{case_id:target.case_id,scope:{...scope,pleadings:true}}).then(review=>{
          if(!match(s)||s.token!==scope) return;
          s.names=review.names; s.summary=review.summary; s.loading=false; compose();
        }).catch(e=>{if(match(s)&&s.token===scope){s.error=e.message;s.loading=false;compose();}});
      }
    }
    recompute(s);
  }
  function pending(s=state) {
    if(!s||s.waiting) return '正在读取案件信息…';
    if(!s.goals.size) return '写下文书名称，或点选下方文件。';
    if(s.mode!=='amend'&&s.goals.has('custom')&&!s.items.custom?.title?.trim()) return '请填写其他文书的名称。';
    if(isolated()&&selected(s).some(id=>s.items[id]?.skill&&!s.library.skills.some(v=>v.id===s.items[id].skill&&v.source==='Stella')))
      return '隔离模式只支持 Stella 技能。请更换或取消已选的客户端技能，或切换至原生模式。';
    if(isolated()&&selected(s).some(id=>s.items[id]?.samples?.length&&s.items[id].reference!=='layout'))
      return '隔离模式仅支持本机提取版式。请选择「仅套版式」或切换至原生模式。';
    const bytes=selected(s).reduce((size,id)=>size+(s.items[id]?.samples||[]).reduce((sum,r)=>sum+(r.file?.size||0),0),0);
    if(bytes+getCurrent().files.reduce((sum,f)=>sum+f.size,0)>64*1024**2)
      return '本次上传的材料与范本合计超过 64 MiB，请移除部分文件。';
    if(s.target?.scope) {
      if(s.loading) return '正在核对材料目录…';
      if(s.error) return '请重新核对材料范围，或改用附件和说明。';
      if(!s.names.some(n=>!flag(n,s.exclude))) return '没有可用的案件文件，请调整材料范围或改用附件和说明。';
    } else if(!getCurrent().files.length&&!getCurrent().notes.trim())
      return s.target?'请选取案件文件、添加材料或填写案情。':'请关联案件、添加材料或填写案情，任选一种即可。';
    return '';
  }
  function ready() {
    const message=pending();
    if(state?.hint) {
      const empty=!state.goals.size;
      state.hint.textContent=empty?'请在下方选择文书或证据，也可以自定义文书。':message;
      state.hint.hidden=!message || (empty && !state.edited && !state.target && !getCurrent().files.length && !getCurrent().notes.trim());
    }
    return !message;
  }
  function changed() {
    const s=state;
    if(!s || !match(s) || s.waiting || s.mode==='amend') return;
    // Keep the textarea, caret and IME session intact. A shortcut immediately
    // after typing must submit exactly the choices currently displayed.
    const key=()=>JSON.stringify([s.rows,...s.recommended]);
    const before=key();
    recompute(s,true);
    if(before!==key()) render(s.host);
  }
  function placeholder() {
    if(state.mode==='amend') return '新增了哪些证据？写下需要补充或修改的内容…';
    if(state.goals.size) return state.target?.scope||getCurrent().files.length ?
      '补充写作要求（选填），例如，按争议焦点分段，标注证据页码。' :
      '输入案情和写作要求，或拖入文件、文件夹。';
    if(state.stage==='二审') return '例如，对方已上诉，帮我写一份二审答辩状，逐项回应上诉理由。';
    if(state.stage==='仲裁') return '例如，起草仲裁答辩状，先回应管辖问题，再论述合同履行情况。';
    return '输入起草要求，例如，帮我写一份答辩状，重点回应工程款的计算依据。';
  }
  function materials(s,box,body) {
    const list=make('scroll');
    const filters={priority:'优先阅读',internal:'仅供分析',exclude:'排除'};
    function refresh() {
      list.replaceChildren();
      const query=(s.search||'').toLowerCase();
      const names=s.names.filter(n=>n.toLowerCase().includes(query));
      const folders=[...new Set(names.flatMap(n=>n.split('/').slice(0,-1).map((_,i)=>n.split('/').slice(0,i+1).join('/')+'/')))];
      const rows=[...folders,...names];
      const start=Math.min(s.page||0,Math.max(0,rows.length-1));
      for(const path of rows.slice(start,start+60)) {
        const line=make('file',node('span',path));
        for(const [prop,title] of Object.entries(filters)) {
          const covered=s[prop].some(x=>x!==path && x.endsWith('/')&&path.startsWith(x));
          const selected=flag(path,s[prop]);
          const b=act(title,()=>{
            s[prop]=selected?s[prop].filter(x=>x!==path):[...s[prop],path];
            s.manage=true;
            const scroll=list.scrollTop;
            compose();
            const next=s.host.querySelector('.pl-materials .pl-scroll');
            if(next) {
              next.scrollTop=scroll;
              Array.from(next.querySelectorAll('button')).find(control=>control.title===b.title)?.focus({preventScroll:true});
            }
          },'wb-link');
          b.setAttribute('aria-pressed',String(selected));
          b.disabled=covered || (prop!=='exclude' && flag(path,s.exclude));
          b.title=title+' · '+path; line.append(b);
        }
        list.append(line);
      }
      if(start) list.append(act('上一页',()=>{s.page=Math.max(0,start-60);refresh();}));
      if(start+60<rows.length) list.append(act('下一页',()=>{s.page=start+60;refresh();}));
      list.scrollTop=0;
    }
    body.append(note('仅供分析的材料可以阅读，但不列为证据。排除的文件不提供给智能体。'+(s.summary||'')),
      input(s.search,'按文件或目录名查找',q=>{s.search=q;s.page=0;refresh();}),list);
    if(box.open) refresh();
    box.addEventListener('toggle',()=>{if(box.open&&!list.childElementCount) refresh();});
  }
  function fromPreset(saved) {
    const names=saved.names||(saved.name?[saved.name]:[]);
    const samples=names.map((name,index)=>({name,preset:saved.stamp,index}));
    return {skill:saved.skill,reference:saved.reference,samples,layoutSource:samples[saved.layout_index]};
  }
  function skillCatalog(skills) {
    // Group exact names for display only. Each source keeps its own selectable ID.
    const groups=new Map(['文书写作','法律实务','其他技能','插件','系统工具'].map(label=>[label,[]]));
    const rows=new Map();
    for(const entry of skills) {
      if(isolated()&&entry.source!=='Stella') continue;
      const kind=entry.id.startsWith('stella-system-')||entry.detail?.startsWith('.system/')?'系统工具':
        entry.id.startsWith('stella-plugin-')?'插件':'';
      const key=kind+'/'+entry.name;
      if(!rows.has(key)) rows.set(key,{kind,name:entry.name,entries:[]});
      const row=rows.get(key);
      row.entries.push(entry);
      if(entry.source==='Stella'&&entry.detail)
        row.title=row.title&&row.title!==entry.detail?row.name:entry.detail;
    }
    for(const row of rows.values()) {
      row.title ||= row.name;
      const text=row.name.replace(/_/g,' ')+' '+row.title;
      if(!row.kind) {
        if(/起草|撰写|写作|润色|改写|文风|去\s*AI\s*味|诉状|答辩状|代理词|裁决书|律师函|质证意见|证据清单|申请书|庭审提纲|\b(draft(ing)?|writ(e|ing)|pleadings?|rewrite|tone)\b/i.test(text))
          row.kind='文书写作';
        else if(/法律|法规|裁判|案例|案情|办案|诉讼|仲裁|证据|合同|时间轴|企业信用|\b(legal|litigation|arbitration|evidence|case|law[- ]search|gsxt)\b/i.test(text))
          row.kind='法律实务';
        else row.kind='其他技能';
      }
      groups.get(row.kind).push(row);
    }
    return [...groups].filter(([,items])=>items.length);
  }
  function skillPicker(host,s,current,select,close) {
    const groups=skillCatalog(s.library.skills);
    let active=groups.find(([,rows])=>rows.some(row=>row.entries.some(v=>v.id===current)))?.[0]||groups[0]?.[0];
    const tabs=node('div','','wb-categories'), results=make('scroll pl-skill-results');
    tabs.setAttribute('role','group');
    tabs.setAttribute('aria-label','技能分类');
    const query=input('',isolated()?'搜索全部 Stella 技能':'搜索全部技能，或输入客户端技能名',render);
    query.autocomplete='off';
    const clear=act('',()=>{query.value='';render();query.focus();},'pl-skill-clear');
    clear.setAttribute('aria-label','清空搜索');
    const cross=node('i','','apex-close-icon apex-close-icon-sm');
    cross.setAttribute('aria-hidden','true');
    clear.append(cross);
    const search=make('skill-query wb-search',icon('research'),query,clear);
    const bar=make('row pl-skill-bar',tabs,search);
    tabs.hidden=!groups.length;
    if(current) bar.append(act('不指定技能',()=>select(''),'wb-link'));
    for(const [label,items] of groups) {
      const tab=act(label,()=>{active=label;query.value='';render();},'pl-skill-tab');
      tab.dataset.group=label;
      tab.append(node('span',String(items.length)));
      tabs.append(tab);
    }
    function option(row,entries) {
      const label=make('skill-label',node('strong',row.title));
      if(row.title!==row.name) label.append(note(row.name));
      const actions=make('skill-actions');
      for(const entry of entries) {
        const peers=row.entries.filter(v=>v.source===entry.source);
        let source=entry.source;
        if(peers.length>1) {
          const parent=entry.source!=='Stella'&&entry.detail?.split('/').slice(0,-1).join('/').replace(/\/skills$/,'');
          if(parent) source+=' · '+parent;
          else if(peers.filter(v=>v.detail===entry.detail).length>1||entry.source==='Stella')
            source+=' '+(peers.indexOf(entry)+1);
        }
        const selected=entry.id===current;
        const b=act(source,()=>select(entry.id));
        b.prepend(icon(selected?'copied':'add'));
        b.title=[entry.source,entry.detail||entry.name].join(' · ');
        b.setAttribute('aria-label',source+' · '+row.title+(row.name!==row.title?' · '+row.name:''));
        b.setAttribute('aria-pressed',String(selected));
        actions.append(b);
      }
      return make('skill-row',label,actions);
    }
    function render() {
      const q=query.value.trim(), needle=q.toLowerCase();
      clear.hidden=!query.value;
      for(const tab of tabs.children) tab.setAttribute('aria-pressed',String(!q&&tab.dataset.group===active));
      results.replaceChildren();
      for(const [label,items] of groups) {
        if(!q&&label!==active) continue;
        const list=make('skill-grid');
        for(const row of items) {
          const entries=q?row.entries.filter(v=>[label,row.title,row.name,v.detail,v.source].join(' ').toLowerCase().includes(needle)):row.entries;
          if(entries.length) list.append(option(row,entries));
        }
        if(!list.childElementCount) continue;
        if(q) results.append(node('strong',label,'pl-skill-heading'));
        results.append(list);
      }
      if(!results.childElementCount) results.append(note(q?'没有匹配的技能':'暂无可用技能'));
      if(q&&!isolated()&&q.length<=344&&!/[/\\:<>{}]/.test(q))
        results.append(act('请 '+s.agent+' 按名称调用「'+q+'」',()=>select('named:'+q),'wb-link'));
      results.scrollTop=0;
    }
    host.onkeydown=e=>{
      if(e.key==='Escape'&&!e.isComposing) {e.stopPropagation();close();}
    };
    host.append(bar,results);
    render();
    query.focus();
    host.scrollIntoView({block:'nearest'});
    results.querySelector('[aria-pressed=true]')?.scrollIntoView({block:'nearest'});
  }
  function configure(s,id,title) {
    const library=s.library, saved=library.presets[id];
    const o=s.items[id] ||= {};
    const chosen=library.skills.find(v=>v.id===o.skill);
    const samples=o.samples ||= [];
    const panel=make('document');
    panel.dataset.document=id;
    const row=make('row',node('strong',title)), choicesHost=make('search');
    function update() {s.settings=true;compose();}
    function closeSkills() {
      choicesHost.replaceChildren();
      trigger.setAttribute('aria-expanded','false');
      trigger.focus({preventScroll:true});
    }
    function chooseSkill() {
      if(choicesHost.childNodes.length) return closeSkills();
      s.host.querySelector('.pl-skill-trigger[aria-expanded=true]')?.click();
      trigger.setAttribute('aria-expanded','true');
      skillPicker(choicesHost,s,o.skill,value=>{
        if(value) o.skill=value;
        else delete o.skill;
        update();
        s.host.querySelector('[data-document="'+id+'"] .pl-skill-trigger')?.focus({preventScroll:true});
      },closeSkills);
    }
    const file=node('input');file.type='file';file.accept='.doc,.docx';file.multiple=true;file.hidden=true;
    file.onchange=()=>{
      const batch=Array.from(file.files);
      if(!batch.length||!match(s)) return;
      const bad=batch.find(f=>!/\.docx?$/i.test(f.name)||f.size>16*1024**2||!f.size);
      if(bad) return notice('「'+bad.name+'」不可用。本批尚未添加，请选择每份 16 MiB 以内的非空 DOC 或 DOCX。');
      if(!samples.length) o.reference=isolated()?'layout':'both';
      samples.push(...batch.map(f=>({file:f,name:f.name})));
      notice();update();
    };
    const skill=chosen?chosen.source+' · '+(chosen.source==='Stella'&&chosen.detail||chosen.name):
      o.skill?.startsWith('named:')?o.skill.slice(6):o.skill?'更换技能':'';
    const trigger=act(skill||'选择技能',chooseSkill,'wb-tool pl-skill-trigger');
    trigger.setAttribute('aria-expanded','false');
    trigger.append(node('span','','wb-chevron'));
    row.append(trigger,act(samples.length?'继续添加':'上传范本',()=>file.click()),file);
    if(saved) row.append(act('用常用搭配',()=>{
      s.items[id]=fromPreset(saved);update();
    },'wb-link'));
    panel.append(row,choicesHost);
    if(samples.length) {
      const writing=o.reference==='writing';
      const options=make('row',node('strong',samples.length+' 份范本'));
      if(!isolated()||o.reference!=='layout')
        options.append(choices(Object.entries(labels),o.reference||'both',v=>{o.reference=v;update();}));
      const index=samples.indexOf(o.layoutSource);
      const format=index<0?'自动排版':'按第 '+(index+1)+' 份排版';
      const usage=writing?'只学写法，不套用排版':o.reference==='layout'?'仅在本机提取格式':'参考全部写法';
      const status=note(samples.length===1?(writing||o.reference==='layout'?usage:'按这份范本的写法和格式起草'):
        usage+(writing?'':'，'+format));
      status.setAttribute('role','status');
      options.append(status);
      if(samples.some(example=>/\.doc$/i.test(example.name))) options.append(note('DOC 将在本机转换副本，请核对复杂版式。'));
      const list=make('examples');
      samples.forEach((example,i)=>{
        const line=make('example',node('span',(i+1)+'　'+example.name));
        if(samples.length>1&&!writing) {
          const selected=o.layoutSource===example;
          const anchor=act(selected?'✓ 已选排版':'按这份排版',()=>{
            const offset=list.scrollTop;
            o.layoutSource=selected?null:example;
            update();
            const next=document.querySelector('.pl-writing [data-document="'+id+'"] .pl-examples');
            if(next) {
              next.scrollTop=offset;
              next.children[i]?.querySelector('[aria-pressed]')?.focus({preventScroll:true});
            }
          },'wb-link');
          anchor.setAttribute('aria-pressed',String(selected));
          anchor.title=selected?'再次点击，恢复自动排版':'使用这份范本的页眉、字体、段落、页边距和落款格式';
          anchor.setAttribute('aria-label',(selected?'取消按第 ':'按第 ')+(i+1)+' 份范本排版，'+example.name);
          line.classList.toggle('pl-chosen',selected);
          line.append(anchor);
        }
        const remove=act('移除',()=>{
          samples.splice(i,1);
          if(o.layoutSource===example) delete o.layoutSource;
          update();
        },'wb-link');
        remove.setAttribute('aria-label','移除第 '+(i+1)+' 份范本 '+example.name);
        line.append(remove);
        list.append(line);
      });
      panel.append(options,list);
    }
    if(id!=='custom'&&(skill||samples.length||saved)) panel.append(toggle('保存为此文书的常用搭配（范本副本留在本机）',!!o.remember,v=>o.remember=v));
    if(o.skill&&!chosen&&!o.skill.startsWith('named:')) panel.append(note('原技能暂不可用，请重新选择。'));
    return panel;
  }
  function identity(s) {
    const adjust=act(s.identityOpen?'完成':s.identity?'调整':'设置身份',()=>{
      s.identityOpen=!s.identityOpen;
      compose();
      const next=s.identityOpen?draftContext.querySelector('.pl-party input'):draftRole.querySelector('.pl-adjust');
      next?.focus({preventScroll:true});
    },'wb-link pl-adjust');
    adjust.setAttribute('aria-expanded',String(!!s.identityOpen));
    draftRole.replaceChildren();
    if(s.identity) draftRole.append(node('span','我方　'+s.identity));
    if(s.stage) draftRole.append(node('span',s.stage,'pl-phase'));
    draftRole.append(adjust);
    if(s.target || s.identity || s.stage || s.identityOpen) draftContext.append(draftRole);
    else relate.after(draftRole);
    if(!s.identityOpen) return;
    const set=v=>{s.identity=v;s.edited=false;compose();};
    const field=input(s.identity,'我方名称和本次程序地位',v=>s.identity=v);
    field.onchange=()=>{s.edited=false;recompute(s);};
    field.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing) {e.preventDefault();e.stopPropagation();adjust.click();}
    };
    const panel=make('party',field);
    const parties=s.ctx.clients||[];
    if(parties.length>1) panel.append(choices(parties.map(p=>{
      const label=[p.name,p.role].filter(Boolean).join(' · ');
      return [label,label];
    }),s.identity,set));
    const roles=s.stage==='二审'?['上诉人','被上诉人','双方上诉']:s.stage==='仲裁'?['仲裁申请人','仲裁被申请人']:s.stage==='再审'?['再审申请人','再审被申请人']:['原告','被告'];
    const partyName=s.identity.split('、').map(name=>name.split(' · ')[0]).join('、');
    const activeRole=s.identity.includes('上诉人及被上诉人')?'双方上诉':s.identity.split(' · ').pop();
    panel.append(make('row',node('strong','当前程序'),choices(stages.map(v=>[v,v]),s.stage,v=>{
      if(s.stage===v) return;
      s.stage=v;
      if(s.identity.includes(' · ')||roles.includes(s.identity)) s.identity=roles.includes(partyName)?'':partyName;
      s.edited=false;compose();
    })),make('row',node('strong','我方身份'),choices(roles.map(v=>[v,v]),activeRole,v=>{
      const name=roles.includes(partyName)||partyName==='上诉人及被上诉人'?'':partyName;
      set([name,v==='双方上诉'?'上诉人及被上诉人':v].filter(Boolean).join(' · '));
    })));
    draftContext.append(panel);
  }
  function titleFor(s,id) {
    if(id==='list'&&(s.stage==='二审'||s.goals.has('appeal')||s.goals.has('response'))) return '我方二审证据清单';
    return s.library.documents[id];
  }
  function pick(s,id) {
    const title=id==='custom'?'自定义文书':titleFor(s,id);
    const item=toggle(title,s.goals.has(id),checked=>{
      if(checked) s.goals.add(id); else s.goals.delete(id);
      s.edited=true;
      compose();
      const focus=s.host.querySelector(checked&&id==='custom'?'.pl-custom input':'[data-goal="'+id+'"] input');
      focus?.focus({preventScroll:true});
    },(evidence.includes(id)?'pl-option':'pl-goal')+' pl-pick');
    item.dataset.goal=id;
    item.title='建议材料　'+goals[id][1];
    const field=item.querySelector('input');
    field.setAttribute('aria-label',title);
    item.insertBefore(icon(field.checked?'copied':'add'),item.lastElementChild);
    return item;
  }
  function documents(s,area) {
    const visible=new Set(s.rows.filter(r=>!r.extra&&!evidence.includes(r.id)).map(r=>r.id));
    if(s.stage==='二审') for(const id of ['appeal','response']) visible.add(id);
    for(const id of [...common,...s.goals]) if(!evidence.includes(id)) visible.add(id);
    visible.delete('custom');
    const title=node('strong',s.mode==='plan'?'方案内容':'生成内容');
    const reason=s.rows.find(r=>r.selected)?.why;
    const origin=s.edited?'手动选择':reason==='本次要求'?'按要求选中':reason?.startsWith('我方为')?'按我方身份选中':'已选';
    const count=node('span',s.goals.size?origin+' '+s.goals.size+' 项':s.edited?'请选择文书或证据':'根据要求自动匹配，也可手动选择','pl-count');
    count.setAttribute('aria-live','polite');
    const line=make('heading',title,count);
    if(s.edited && s.recommended.size) line.append(act('恢复推荐',()=>{s.edited=false;compose();},'wb-link'));
    if(s.goals.size) line.append(act('清空选择',()=>{s.edited=true;s.goals.clear();compose();},'wb-link'));
    const mode=choices([['draft','直接起草'],['plan','先审阅方案']],s.mode,v=>{
      if(s.mode===v) return;
      s.mode=v;compose();
      s.host.querySelector('.pl-heading [aria-pressed=true]')?.focus({preventScroll:true});
    });
    mode.setAttribute('role','group');
    mode.setAttribute('aria-label','生成方式');
    line.append(mode);
    const group=(name,ids)=>{
      const row=make('picks',...ids.map(id=>pick(s,id)));
      row.setAttribute('role','group');
      row.setAttribute('aria-label',name);
      return make('outputs',node('span',name,'pl-muted'),row);
    };
    const docs=group('文书',[...visible]);
    visible.add('custom');
    const more=act('更多文书',()=>{
      s.more=!s.more;compose();
      s.host.querySelector('.pl-more')?.focus({preventScroll:true});
    },'wb-link pl-more');
    more.setAttribute('aria-expanded',String(!!s.more));
    more.append(node('i','','wb-chevron'));
    docs.lastElementChild.append(pick(s,'custom'),more);
    area.append(line,docs);
    if(s.more) {
      const box=make('catalog');
      for(const [name,ids] of groups) {
        const rest=ids.filter(id=>!visible.has(id));
        if(rest.length) box.append(group(name,rest));
      }
      area.append(box);
    }
    if(s.goals.has('custom')) {
      const item=s.items.custom ||= {};
      area.append(make('custom',input(item.title,'填写文书名称',v=>{s.edited=true;item.title=v;checkReady();})));
    }
    const proof=group('证据',evidence);
    if(s.goals.size>1 && evidence.some(id=>s.goals.has(id)) && [...s.goals].some(id=>!evidence.includes(id))) {
      proof.lastElementChild.append(act('只要文书',()=>{s.edited=true;evidence.forEach(id=>s.goals.delete(id));compose();},'wb-link'));
    }
    area.append(proof);
  }
  function setting(title,value,mark,open,change) {
    const box=fold('',open,change), body=make('setting-body');
    box.classList.add('pl-setting');
    box.firstElementChild.append(icon(mark),node('strong',title),node('span',value),node('i','','wb-chevron'));
    box.append(make('reveal',make('clip',body)));
    return {box,body};
  }
  function choicesPanel(s,area) {
    const chosen=selected(s),{files}=getCurrent();
    const editable=chosen.filter(id=>id!=='folder');
    const panels=make('settings');
    area.append(panels);
    if(s.target||files.length) {
      const range=[];
      const full=s.target?.scope?.paths?.includes('__CASE_ROOT__');
      const allowed=s.names.filter(n=>!flag(n,s.exclude)).length;
      const priority=filtered(s,'priority').length,internal=filtered(s,'internal').length;
      if(s.loading) range.push('核对中…');
      else if(s.error) range.push('请核对材料');
      else if(s.target?.scope) range.push((full?'整个案件文件夹':'指定范围')+' · '+allowed+' 份');
      const folders=files.filter(f=>f.folder).length;
      if(folders) range.push(folders+' 个本地文件夹');
      if(files.length>folders) range.push((files.length-folders)+' 份附件');
      if(priority) range.push(priority+' 份优先');
      if(internal) range.push(internal+' 份仅分析');
      if(allowed<s.names.length) range.push('已排除 '+(s.names.length-allowed)+' 份');
      const {box,body}=setting('用于起草的材料',range.join(' · ')||'选择案件文件','inventory',s.manage,v=>s.manage=v);
      box.classList.add('pl-materials');
      body.append(slots.scope);
      const hints=[...new Set(chosen.filter(id=>!evidence.includes(id)).map(id=>goals[id][1]))];
      if(hints.length) body.append(note('建议提供　'+hints.join('、')));
      if(files.length) {
        body.append(node('strong',folders?'本地文件夹按需调阅，勾选后整组仅供内部分析':'附件优先阅读，勾选后仅供内部分析'));
        const attachments=make('scroll');
        for(const f of files) attachments.append(toggle(f.name+(f.folder?'（文件夹 · '+f.folder.names.length+' 份）':'')+' · 仅分析，不列证',s.privateFiles.has(f),
          v=>v?s.privateFiles.add(f):s.privateFiles.delete(f)));
        body.append(attachments);
      }
      if(s.names.length) materials(s,box,body);
      panels.append(box);
    }
    if(s.mode!=='amend'&&editable.length) {
      const count=editable.filter(id=>s.items[id]?.skill||s.items[id]?.samples?.length).length;
      const total=editable.reduce((n,id)=>n+(s.items[id]?.samples?.length||0),0);
      const {box,body}=setting('写作技能与范本',count?'已设置 '+count+' 项'+(total?' · '+total+' 份范本':''):'可选，支持多份定稿','notes',s.settings,v=>s.settings=v);
      box.classList.add('pl-writing');
      body.append(node('p',isolated()?'上传 Word 定稿，只在本机提取格式。':
        '上传你满意的 Word 定稿，可多选，案情不同也可以。只学写法和格式，事实和观点看本案材料。','pl-example-help'));
      for(const id of editable) body.append(configure(s,id,titleFor(s,id)));
      panels.append(box);
      if(editable.some(id=>{const o=s.items[id];return o?.samples?.length&&o.reference!=='layout';}))
        feedback.append(node('p',s.agent+' 将收到旧案范本的未脱敏原文副本，内容可能发送至云端。选「仅套版式」可不传正文。','pl-warning'));
    }
    if(!s.ctx.binding&&s.target) area.append(note('案件尚无可用文件夹。可添加附件起草，完成后下载。'));
    if(s.error) area.append(make('row',note(s.error),act('重新核对',()=>{s.token=null;compose();}),
      act('仅用附件和说明',()=>{s.target.scope=null;compose();},'wb-link')));
    if(isolated()) area.append(note('隔离模式仅支持文字和本机排版。如需使用原文范本或客户端技能，请切至原生模式。'));
    area.append(note('对话保存仅保留起草要求、对话和材料名。'+(s.ctx.binding?'文书文件由「保存到本案」单独控制。':'文书文件请另行下载。')));
    if(s.ctx.binding) {
      const save=toggle('保存到本案',s.autosave,v=>{s.autosave=v;compose();});
      const location=s.ctx.output+' / 文书起草';
      save.title=location;
      area.append(make('preferences',save,note(!s.autosave?'仅临时保留，请及时下载':s.mode==='plan'?'确认方案并生成后保存':location)));
    }
    s.hint=node('span','','pl-hint');
    s.hint.setAttribute('role','status');
    feedback.append(s.hint);
    ready();
  }
  async function loadVersion(panel,case_id,version_id,current) {
    panel.textContent='正在核对本案文稿…';
    try {
      const info=await api('pleading-load',{case_id,version_id});
      if(!panel.isConnected||!current()) return;
      panel.replaceChildren();
      result(panel,info);
      panel.scrollIntoView({block:'nearest'});
      return true;
    } catch(e) {panel.textContent=e.message;}
  }
  function history(s,area) {
    draftActions.querySelector('.pl-history')?.remove();
    if(!s.history.length && !s.historyError) return;
    const open=act('本案文稿'+(s.history.length?' · '+s.history.length:''),()=>{
      s.showHistory=!s.showHistory;
      if(!s.showHistory) s.historyView=null;
      render(s.host);
      draftActions.querySelector('.pl-history').focus({preventScroll:true});
    },'wb-link pl-history');
    open.prepend(icon('recent'));
    open.setAttribute('aria-expanded',String(!!s.showHistory));
    draftActions.prepend(open);
    if(!s.showHistory) return;
    if(s.historyError) {area.append(note(s.historyError));return;}
    if(s.historyView) {area.append(...s.historyView);return;}
    const list=make('scroll'), panel=make('version');
    s.historyView=[list,panel];
    for(const item of s.history) {
      const label=[item.date.replace('T',' '),item.identity,item.stage,'初稿 '+item.version].filter(Boolean).join(' · ');
      const row=act(label,async()=>{
        list.inert=true;
        try { await loadVersion(panel,s.target.case_id,item.id,()=>match(s)); }
        finally {list.inert=false;}
      },'wb-link');
      list.append(row);
    }
    area.append(list,panel);
  }
  function render(host) {
    const s=state;
    if(!s||!host) return;
    s.host=host;
    host.hidden=false;
    const area=make('area');
    host.replaceChildren(area);
    history(s,area);
    draftRole.remove();
    draftContext.replaceChildren(slots.context);
    if(getCurrent().files.length) draftContext.append(slots.material);
    feedback.replaceChildren();
    if(s.initError) {
      area.append(note(s.initError),act('重新加载',()=>{state=null;compose();}));
      return;
    }
    if(s.waiting) { area.append(note('正在读取本机案件和技能目录…'));return; }
    if(s.switched) area.append(note('已切换智能体，请重新选择本次写作技能和范本。'));
    if(s.mode==='amend') area.append(node('strong','补充证据 · '+s.baseLabel),
      note('将根据最新正文和证据清单另存新版。编号自动更新，实质改动逐条确认。'));
    else {
      identity(s);
      documents(s,area);
    }
    choicesPanel(s,area);
  }
  function payload(data) {
    const s=state;
    const items=selected(s).map(kind=>{
      const {samples=[],title,skill,reference,layoutSource,remember}=s.items[kind]||{};
      const item={kind,title,skill,reference,remember};
      if(samples.length) item.samples=samples.map(({file,preset,index})=>{
        if(!file) return {preset,index};
        const sample=data.getAll('sample').length;
        data.append('sample',file,file.name);
        return {sample};
      });
      if(reference!=='writing'&&layoutSource&&samples.includes(layoutSource)) item.layout_index=samples.indexOf(layoutSource);
      return item;
    });
    return {pleadings:{items,mode:s.mode,identity:s.identity,stage:s.stage,base:s.base,
      internal:filtered(s,'internal'),priority:filtered(s,'priority'),autosave:s.autosave,
      internal_uploads:getCurrent().files.filter(f=>!f.folder).flatMap((f,i)=>s.privateFiles.has(f)?[i+1]:[]),
      internal_folders:getCurrent().files.filter(f=>f.folder).flatMap((f,i)=>s.privateFiles.has(f)?[i+1]:[]),
      output:s.ctx.output,binding:s.ctx.binding}};
  }
  async function approve(target,recipient) {
    const s=state;
    const scope={...target.scope,pleadings:true,exclude:s.exclude};
    const review=await api('case-review',{case_id:target.case_id,scope});
    if(!match(s)||review.recipient!==recipient||!review.review_id) return null;
    if(JSON.stringify(review.names)!==JSON.stringify(s.names.filter(n=>!flag(n,s.exclude)))) {
      s.token=null;compose();
      throw new Error('案件目录有变化，请核对更新后的阅卷范围。');
    }
    return {...scope,approved_for:recipient,review_id:review.review_id};
  }
  function snapshot(s) {
    const {files,notes}=getCurrent();
    const resume={};
    for(const key of ['identity','stage','priority','internal','privateFiles','exclude','goals','items','autosave','base','baseLabel'])
      resume[key]=s[key];
    resume.mode=s.mode;
    resume.edited=s.edited;
    resume.items={...s.items};
    return {kind:'case_workflow',workflow:'pleadings',paths:[],caseId:s.target?.case_id,
      caseTitle:s.target?.title,hubTab:s.flow.hubTab,scope:s.target?.scope,files,text:notes,resume};
  }
  function empty() {
    const {target,files,notes}=getCurrent();
    return !target&&!files.length&&!notes.trim()&&!state.goals.size&&!state.identity&&!state.stage&&state.mode==='draft';
  }
  function hasEdits() {
    const {files,notes}=getCurrent();
    return files.length || notes.trim() || state.edited || state.mode!=='draft' ||
      Object.values(state.items).some(item=>item.skill||item.samples?.length);
  }
  function discardPaused() {
    parked=null;
    nav.lastChild.textContent='起草文书';
    nav.removeAttribute('title');
  }
  function pause() {
    if(!state||empty()) return;
    parked=snapshot(state);
    if(state.waiting) parked.resume.linking=true;
    nav.lastChild.textContent='继续起草';
    nav.title='未发送的草稿仅在当前任务页保留';
  }
  function paused(caseId) {
    if(parked && (!caseId || parked.caseId===caseId)) return parked;
  }
  function remember(task) {
    const s=state;
    if(!s||!match(s)) return;
    const draft=snapshot(s);
    if(s.mode!=='amend') draft.resume.mode='draft';
    draft.resume.edited=true;
    for(const [kind,saved] of Object.entries(task.saved_presets||{})) draft.resume.items[kind]=fromPreset(saved);
    cases.set(task.id,{agent:s.agent,snapshot:draft});
    setTimeout(()=>cases.delete(task.id),1000*(task.remaining||1800));
    if(cases.size>16) cases.delete(cases.keys().next().value);
  }
  function delivery(host,task) {
    if(task.draft_result) {
      result(host,task.draft_result,task.archived?{}:task);
    } else if(task.draft_version) {
      const {case_id,version_id}=task.draft_version;
      const panel=make('version'), agent=getCurrent().agent;
      const open=act('查看本案文稿',async()=>{
        if(open.disabled||!open.isConnected||getCurrent().agent!==agent) return;
        open.disabled=true;
        if(await loadVersion(panel,case_id,version_id,()=>getCurrent().agent===agent)) open.remove();
        else open.disabled=false;
      });
      host.append(open,panel);
    } else if(task.draft_temporary) {
      host.append(note('这条对话未保存文书文件。临时文件只能在原任务有效期内下载或存入案件。'));
    }
  }
  function result(host,info,task={}) {
    const panel=make('result'), error=node('p','','pl-warning');
    host.append(panel);
    const {agent}=getCurrent();
    const retry=cases.get(task.id);
    const safe=fn=>async()=>{
      if(panel.inert || !panel.isConnected || getCurrent().agent!==agent) return;
      panel.inert=true;
      try { error.textContent='';await fn(); } catch(e) {error.textContent=e.message;}
      finally {panel.inert=false;}
    };
    function action(text,fn,cls='wb-tool'){return button(text,safe(fn),cls);}
    if(info.plan) {
      const editor=node('textarea','','pl-plan');editor.value=info.plan;
      editor.setAttribute('aria-label',info.question?'待澄清事项':'起草方案');
      panel.append(node('strong',info.question?'请补充以下信息':'审阅方案 · 可直接修改主张、证据和页码'),editor);
      if(retry?.agent===agent) panel.append(action('带入方案并核对生成内容',()=>{
        const source=retry.snapshot;
        prefill({...source,text:[source.text,'按以下修订方案办理：',editor.value].filter(Boolean).join('\n')});
      },'btn-primary'));
      else panel.append(note('当前页面未保留原选材，请在新任务中重新选择并带入方案。'));
      panel.append(error);
      return;
    }
    const args={case_id:info.case_id,version_id:info.id,...(!info.saved&&task.id?{id:task.id}:{})};
    async function download(file) {
      const endpoint=apiBase()+'/pleading-download';
      const name=file?.split('/').pop()||'文书初稿.zip';
      const downloads=window.frameElement && window.parent.ApexDownloads;
      const options={method:'POST',cache:'no-store',headers:{'Content-Type':'application/json','X-Stella-Tasks':'1'},
        body:JSON.stringify({...args,file})};
      const res=downloads?await downloads.fetch(endpoint,options,{name,category:'ai',source:agent,purpose:'other'}):
        await fetch(endpoint,options);
      if(!res.ok) throw new Error((await res.json()).detail||'无法下载，请核对文件。');
      const link=node('a'),blob=await res.blob();
      link.href=downloads?downloads.objectURL(blob):URL.createObjectURL(blob);link.download=name;
      document.body.append(link);link.click();link.remove();
      if(link.href.startsWith('blob:')) setTimeout(()=>URL.revokeObjectURL(link.href),60000);
    }
    async function update(operation,action={}) {
      const saved=await api('pleading-'+operation,{...args,...action});
      const anchor=make('version');panel.replaceWith(anchor);result(anchor,saved);anchor.scrollIntoView({block:'nearest'});
    }
    const title=info.saved?'初稿 '+info.version+' · '+info.destination:'仅本次任务可用，请及时下载';
    const actions=make('row',action('下载全部',()=>download(),'btn-primary'));
    if(info.saved) {
      actions.append(action('打开文件夹',()=>api('pleading-open',args)),
        action('补充证据',()=>prefill({kind:'case_workflow',workflow:'pleadings',caseId:info.case_id,paths:[],
          text:'',resume:{mode:'amend',base:info.id,baseLabel:title,identity:info.identity,stage:info.stage,edited:true,
            goals:new Set([...Object.keys(info.documents),...(info.folder?['folder']:[])]),autosave:true}})));
    } else if(info.case_id&&!info.missing.length) actions.append(action(info.save_error?'重试保存':'保存到本案',()=>update('save')));
    panel.append(node('strong',title),actions,error);
    if(info.save_error) panel.append(note('未保存。'+info.save_error));
    if(info.missing.length) panel.append(node('p','尚缺 '+info.missing.join('、')+'。已收到的文件可单独下载。','pl-warning'));
    if(info.review.length) {
      const groups=info.checks||{};
      const local=new Set(Object.values(groups).flat());
      const other=[...new Set(info.review.filter(x=>!local.has(x)))];
      const count=local.size+other.length;
      const review=fold('待核事项 · '+count,local.size>0||count<=3);
      review.classList.add('pl-audit');
      const listed=new Set();
      for(const name of ['旧案信息','金额','引文','核对范围','版式','行文','其他']) {
        const items=(name==='其他'?other:groups[name]||[]).filter(x=>!listed.has(x));
        if(!items.length) continue;
        const section=make('check-group');
        const collapsible=items.length>2||(name==='其他'&&local.size>0);
        const box=collapsible?fold((name==='其他'?'其他提醒':name)+' · '+items.length):section;
        if(collapsible) section.append(box);
        else if(name!=='其他') section.append(node('strong',name));
        for(const item of items) {listed.add(item);box.append(node('p',item));}
        review.append(section);
      }
      if(info.checks) review.append(note('按初稿交回时的文件核对。金额和引文只比对可读原文，手改、计算及法律判断请另行复核。'));
      panel.append(review);
    }
    for(const [id,doc] of Object.entries(info.documents)) {
      const row=make('row',action(doc.file,()=>download(doc.file),'wb-link'),note(doc.skill||''));
      if(info.saved) {
        const f=node('input'); f.type='file'; f.accept='.doc,.docx'; f.hidden=true;
        f.onchange=safe(async()=>{
          const file=f.files[0];
          if(!file) return;
          if(!file.size||file.size>16*1024**2||!/\.docx?$/i.test(file.name)) throw new Error('请选择 16 MiB 以内的非空 DOC 或 DOCX 手改稿。');
          const blob=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result.split(',')[1]);r.onerror=reject;r.readAsDataURL(file);});
          await update('revise',{replacement:id,blob});
        });
        row.append(action('用手改稿另存新版',()=>f.click(),'wb-link'),f);
      }
      panel.append(row);
      if(doc.sources.length){const src=fold('查看依据 · '+doc.sources.length);src.append(node('p',doc.sources.join('\n')));panel.append(src);}
    }
    const rows=info.evidence.slice();
    if(rows.length) {
      const box=fold('',rows.length<6), list=make('evidence');
      const changes=make('row',
        action('联动清单、合集和引用，另存新版',()=>update('revise',{order:rows.map(r=>r.id)}),'btn-primary'),
        act('恢复原顺序',()=>{rows.splice(0,rows.length,...info.evidence);reorder();},'wb-link'));
      box.append(list);
      list.addEventListener('apex:reorder', event=>{
        const {from,to}=event.detail;
        rows.splice(to,0,rows.splice(from,1)[0]);
        reorder();
        list.children[to].querySelector('.apex-reorder-grip').focus();
      });
      function reorder() {
        const sortable=info.saved && rows.length>1;
        box.firstElementChild.textContent='我方证据 · '+rows.length+' 项，核对来源与顺序';
        list.toggleAttribute('data-reorder-list',sortable);
        list.replaceChildren();
        rows.forEach((item,i)=>{
          const row=make('row',node('strong',(i+1)+'　'+item.name));
          const block=make('evidence-item',row,note(item.source+(item.pages?' · 第 '+item.pages+' 页':' · 整件')),node('p',item.purpose));
          if(item.file) row.append(action('下载证据',()=>download(item.file),'wb-link'));
          if(sortable) {
            const grip=node('button','','apex-reorder-grip');
            grip.setAttribute('aria-label','拖动排序 · '+item.name);
            block.prepend(grip);
            row.append(act('移除',()=>{rows.splice(i,1);reorder();},'wb-link'));
          }
          list.append(block);
        });
        if(rows.length!==info.evidence.length || rows.some((item,i)=>item!==info.evidence[i])) box.append(changes);
        else changes.remove();
      }
      reorder();panel.append(box);
    }
    if(info.changes.length) {
      const accepted=new Set(),declined=new Set();
      panel.append(node('strong','实质改动 · 尚未写入'));
      info.changes.forEach((item,i)=>{
        const option=make('change',node('strong',info.documents[item.kind].title),node('del',item.old),node('ins',item.new),note(item.reason));
        function decide(v='') {
          accepted.delete(i);declined.delete(i);
          if(v==='yes') accepted.add(i);if(v==='no') declined.add(i);
          const picker=choices([['','稍后判断'],['yes','采纳'],['no','保留原文']],v,next=>{picker.remove();decide(next);});
          option.append(picker);
        }
        if(info.saved) decide();panel.append(option);
      });
      if(info.saved) panel.append(action('应用已选决定，另存新版',()=>{
        if(!accepted.size&&!declined.size) throw new Error('请先选择要处理的建议。');
        return update('revise',{accept:[...accepted],decline:[...declined]});
      }));
    }
    if(info.missing.length&&retry?.agent===agent) panel.append(action('带回选材继续调整',()=>prefill(retry.snapshot)));
  }
  return {sync,ready,pending,changed,render,payload,approve,remember,delivery,placeholder,empty,hasEdits,pause,paused,discardPaused,switchPausedAgent,
    label:()=>state?.mode==='plan'?'生成方案':state?.mode==='amend'?'分析补证':'生成初稿'};
};
