/* Shared court and arbitration selector. Existing forms retain ownership of values. */
(function (root) {
  'use strict';
  const doc = root.document;
  if (!doc) return;
  const selector = 'input[data-apex-tribunal], textarea[data-apex-tribunal]';
  const storeKey = 'stella:tribunal-picker:custom:v1';
  const pageSize = 60;
  const normalize = value => String(value || '').normalize('NFKC').toLowerCase().replace(/[\s\p{P}]/gu, '');
  const provinceOrder = ['北京市','天津市','河北省','山西省','内蒙古自治区','辽宁省','吉林省','黑龙江省','上海市','江苏省','浙江省','安徽省','福建省','江西省','山东省','河南省','湖北省','湖南省','广东省','广西壮族自治区','海南省','重庆市','四川省','贵州省','云南省','西藏自治区','陕西省','甘肃省','青海省','宁夏回族自治区','新疆维吾尔自治区','新疆生产建设兵团','香港特别行政区','澳门特别行政区'];
  let data, pending, panel, search, tabs, list, footer, current, writing = false;
  function customs() {
    try { const value = JSON.parse(root.localStorage.getItem(storeKey)); return Array.isArray(value) ? value.filter(x => x && typeof x.name === 'string' && ['court','arbitration'].includes(x.kind)).slice(0, 500) : []; }
    catch (_) { return []; }
  }
  function saveCustom(name, kind) {
    const rows = customs();
    if (!rows.some(item => item.name === name && item.kind === kind)) rows.unshift({name, kind});
    try { root.localStorage.setItem(storeKey, JSON.stringify(rows.slice(0, 500))); } catch (_) {}
  }
  function removeCustom(item) {
    try { root.localStorage.setItem(storeKey, JSON.stringify(customs().filter(x => x.name !== item.name || x.kind !== item.kind))); } catch (_) {}
  }
  function courtIndex(rows) {
    const byId = new Map();
    rows.forEach(row => byId.set(String(row.id), {id: String(row.id), name: String(row.name || ''), level: row.court_level || '', province: row.province || '', city: row.city || '', parent: row.parent_id == null ? null : String(row.parent_id), children: [], kind: 'court'}));
    const roots = [];
    byId.forEach(node => {
      const parent = byId.get(node.parent);
      // A malformed directory must not make the selector recurse forever.
      if (parent && parent !== node) parent.children.push(node); else roots.push(node);
    });
    return {byId, roots, nodes: [...byId.values()]};
  }
  async function load() {
    if (data) return data;
    if (!pending) pending = Promise.allSettled([
      fetch('/api/court-directory/courts').then(r => { if (!r.ok) throw Error('法院通讯录不可用'); return r.json(); }),
      fetch('/static/apex-tribunal-arbitration.json?v=1').then(r => { if (!r.ok) throw Error('仲裁目录不可用'); return r.json(); })
    ]).then(([courts, arbitration]) => {
      const result = {courts: courtIndex(courts.status === 'fulfilled' ? courts.value.items || [] : []), arbitration: arbitration.status === 'fulfilled' ? arbitration.value : {items:[],sources:{},priority:[]}, courtError:courts.status !== 'fulfilled', arbitrationError:arbitration.status !== 'fulfilled'};
      // Failed requests can be retried the next time the user opens the picker.
      if (!result.courtError && !result.arbitrationError) data = result;
      return result;
    }).finally(() => { pending = null; });
    return pending;
  }
  function button(label, action, cls) {
    const el = doc.createElement('button'); el.type = 'button'; el.textContent = label; if (cls) el.className = cls; el.addEventListener('click', action); return el;
  }
  function init() {
    if (panel) return;
    panel = doc.createElement('section'); panel.id = 'apex-tribunal-picker'; panel.className = 'apex-cause-picker apex-tribunal-picker'; panel.hidden = true; panel.setAttribute('role','dialog'); panel.setAttribute('aria-label','选择法院或仲裁机构');
    const searchWrap = doc.createElement('div'); searchWrap.className = 'apex-cause-search';
    search = doc.createElement('input'); search.type = 'search'; search.placeholder = '搜索法院、仲裁机构或所属地区'; search.setAttribute('aria-label', search.placeholder); search.autocomplete = 'off';
    search.addEventListener('input', event => { if (!event.isComposing) updateQuery(); }); search.addEventListener('compositionend', updateQuery);
    search.addEventListener('keydown', event => {
      if(event.key==='ArrowDown'){const first=list.querySelector('button');if(first){event.preventDefault();first.focus();}}
    });
    searchWrap.append(search);
    tabs = doc.createElement('div'); tabs.className = 'apex-cause-controls'; tabs.setAttribute('role','group'); tabs.setAttribute('aria-label','机构分类');
    list = doc.createElement('div'); list.className = 'apex-cause-list'; list.setAttribute('aria-label','法院及仲裁机构列表');
    footer = doc.createElement('div'); footer.className = 'apex-cause-footer';
    panel.append(searchWrap,tabs,list,footer); doc.body.append(panel);
  }
  function updateQuery() { if (!current) return; current.query = search.value; current.limit = pageSize; refreshLocal(current); render(true); }
  function close(restore) {
    if (!current) return;
    const anchor = current.anchor; current.observer?.disconnect(); root.clearTimeout(current.localTimer); current = null; panel.hidden = true; anchor.setAttribute('aria-expanded','false');
    if (restore && anchor.isConnected) { writing = true; anchor.focus({preventScroll:true}); writing = false; }
  }
  function place() {
    if (!current) return;
    const rect = current.anchor.getBoundingClientRect(), vh = root.visualViewport?.height || root.innerHeight, top = root.visualViewport?.offsetTop || 0;
    if (!current.anchor.isConnected || !rect.width || rect.bottom < top || rect.top >= top + vh) { close(); return; }
    const width = Math.min(root.innerWidth - 16, Math.max(380, rect.width)), below = top + vh - rect.bottom - 12, above = rect.top - top - 12;
    const overlay = Math.max(below,above) < (root.innerWidth <= 440 ? 390 : 245), up = !overlay && below < 350 && above > below;
    Object.assign(panel.style,{left:Math.max(8,Math.min(rect.left,root.innerWidth-width-8))+'px',width:width+'px',maxHeight:Math.min(520,overlay?vh-16:up?above:below)+'px',top:up?'auto':(overlay?top+8:rect.bottom+5)+'px',bottom:up?(root.innerHeight-rect.top+5)+'px':'auto'});
  }
  function commit(name, kind, custom) {
    if (!current) return;
    const anchor = current.anchor, onChange = current.onChange;
    if (custom) saveCustom(name,kind);
    anchor.value = name;
    close(true);
    writing = true;
    try { anchor.dispatchEvent(new Event('input',{bubbles:true})); anchor.dispatchEvent(new Event('change',{bubbles:true})); }
    finally { writing = false; }
    onChange?.(name);
  }
  function heading(label) { const el=doc.createElement('div'); el.className='apex-cause-group'; el.textContent=label; list.append(el); }
  function noteFor(item) {
    if (item.kind === 'custom') return '自定义 · ' + (item.customKind === 'court' ? '法院' : '仲裁机构');
    if (item.kind === 'local') return '本地备选';
    if (item.kind === 'court') return item.note || [item.province,item.city,item.level].filter(Boolean).filter((v,i,a)=>a.indexOf(v)===i).join(' · ');
    const source = current.data.arbitration.sources[item.source];
    return [item.province,item.branch?'分支机构':'仲裁机构',source ? source.year+(source.asOf?'年查询摘录':'年公开资料')+(source.year<2024?'，名称及现状待核对':'') : ''].filter(Boolean).join(' · ');
  }
  function row(item, container=list, depth=0) {
    const wrap=doc.createElement('div'); wrap.className='apex-cause-row apex-tribunal-row';
    if (item.name === current.anchor.value.trim()) wrap.classList.add('is-selected');
    if (depth) wrap.style.paddingInlineStart = (depth * 16)+'px';
    const pick=button(item.name,()=>commit(item.name,item.customKind || item.kind,false),'apex-cause-option');
    const info=noteFor(item); if (info) { const small=doc.createElement('small'); small.textContent=info; pick.append(small); }
    wrap.append(pick);
    if (item.kind === 'arbitration') {
      const source=current.data.arbitration.sources[item.source];
      if(source?.url){const link=doc.createElement('a');link.className='apex-tribunal-source';link.href=source.url;link.target='_blank';link.rel='noopener noreferrer';link.textContent='来源';link.title=source.title;link.setAttribute('aria-label',item.name+'的公开来源');wrap.append(link);}
    }
    if (item.kind === 'custom') {
      const del=button('移除',()=>{removeCustom({name:item.name,kind:item.customKind});render();},'apex-tribunal-remove'); del.setAttribute('aria-label','移除自定义'+item.name); wrap.append(del);
    }
    container.append(wrap);
  }
  function branch(node, container, depth=0, seen=new Set()) {
    if (depth > 12 || seen.has(node.id)) return;
    const trail=new Set(seen); trail.add(node.id);
    const wrap=doc.createElement('div'), line=doc.createElement('div'); wrap.className='apex-cause-branch'; line.className='apex-cause-row apex-tribunal-tree-row';
    if (node.children.length) {
      const expanded=current.expanded.has(node.id);
      const toggle=button('',()=>{expanded?current.expanded.delete(node.id):current.expanded.add(node.id);render(); const el=panel.querySelector(`[data-tribunal-toggle="${CSS.escape(node.id)}"]`);el?.focus({preventScroll:true});},'apex-cause-toggle');
      toggle.dataset.tribunalToggle=node.id; toggle.setAttribute('aria-label',(expanded?'收起':'展开')+node.name); toggle.setAttribute('aria-expanded',String(expanded)); line.append(toggle);
    } else { const spacer=doc.createElement('span'); spacer.className='apex-tribunal-spacer'; line.append(spacer); }
    const pick=button(node.name,()=>{if(node.level==='分组'){current.expanded.add(node.id);render();}else commit(node.name,'court',false);},'apex-cause-option');
    if(node.name===current.anchor.value.trim()) line.classList.add('is-selected');
    if(node.level && node.level!=='分组'){const small=doc.createElement('small');small.textContent=node.level;pick.append(small);}
    line.append(pick);wrap.append(line);container.append(wrap);
    if(node.children.length && current.expanded.has(node.id)) { const children=doc.createElement('div');children.className='apex-cause-children';wrap.append(children);node.children.forEach(child=>branch(child,children,depth+1,trail)); }
  }
  function groupBranch(province, items) {
    const id='province:'+province, expanded=current.expanded.has(id), wrap=doc.createElement('div'), line=doc.createElement('div');
    wrap.className='apex-cause-branch';line.className='apex-cause-row apex-tribunal-tree-row';
    const toggle=button('',()=>{expanded?current.expanded.delete(id):current.expanded.add(id);render(); panel.querySelector(`[data-tribunal-toggle="${CSS.escape(id)}"]`)?.focus({preventScroll:true});},'apex-cause-toggle');
    toggle.dataset.tribunalToggle=id;toggle.setAttribute('aria-label',(expanded?'收起':'展开')+province);toggle.setAttribute('aria-expanded',String(expanded));
    const label=button(province+'（'+items.length+'）',()=>toggle.click(),'apex-cause-option');line.append(toggle,label);wrap.append(line);list.append(wrap);
    if(expanded){const children=doc.createElement('div');children.className='apex-cause-children';wrap.append(children);items.forEach(item=>row({...item,kind:'arbitration'},children));}
  }
  function courtPath(node, index) {
    const labels=[], seen=new Set(); let n=node;
    while(n && !seen.has(n.id) && labels.length<12){seen.add(n.id);labels.unshift(n.name);n=index.byId.get(n.parent);}
    return labels.join(' › ');
  }
  function render(reset=false) {
    if (!current) return;
    const {data:d, category, query, limit, courtOnly}=current, words=query.trim().split(/\s+/).map(normalize).filter(Boolean), q=normalize(query), oldScroll=list.scrollTop;
    const matches=value=>words.every(word=>normalize(value).includes(word));
    tabs.replaceChildren();
    const categories=courtOnly?[['all','全部'],['court','法院'],['custom','自定义']]:[['all','全部'],['court','法院'],['arbitration','仲裁机构'],['custom','自定义']];
    categories.forEach(([id,label])=>{const tab=button(label,()=>{current.category=id;current.limit=pageSize;render(true);});tab.setAttribute('aria-pressed',String(category===id));tabs.append(tab);});
    list.replaceChildren(); footer.replaceChildren();
    const customRows=customs().filter(x=>!courtOnly||x.kind==='court').map(x=>({name:x.name,kind:'custom',customKind:x.kind}));
    const arb=d.arbitration.items || [];
    const known=new Set([...d.courts.nodes.map(x=>x.name),...arb.map(x=>x.name),...customRows.map(x=>x.name)]);
    const localRows=(current.local || []).filter(name=>!known.has(name)&&(!courtOnly||!name.includes('仲裁'))).map(name=>({name,kind:'local'}));
    const hasCourt=category==='all'||category==='court', hasArb=!courtOnly&&(category==='all'||category==='arbitration');
    if(hasArb) heading('仲裁名录尚未覆盖全部机构，历史名称请核对。');
    if(q){
      const results=[];
      if(hasCourt) d.courts.nodes.forEach(x=>{if(x.level!=='分组' && matches(courtPath(x,d.courts)+' '+x.province+' '+x.city))results.push({...x, note:courtPath(x,d.courts)});});
      if(hasArb) arb.forEach(x=>{if(matches([x.name,x.province,...(x.aliases||[])].join(' ')))results.push({...x,kind:'arbitration'});});
      [...customRows,...localRows].filter(x=>matches(x.name) && (category==='all'||category==='custom'||(category==='court'&&!x.name.includes('仲裁'))||(category==='arbitration'&&x.name.includes('仲裁')))).forEach(x=>results.push(x));
      results.sort((a,b)=>Number(!normalize(a.name).startsWith(q))-Number(!normalize(b.name).startsWith(q)));
      if(results.length) { heading('搜索结果'); results.slice(0,limit).forEach(x=>row(x)); } else heading('未找到匹配的机构');
      if(results.length>limit) list.append(button(`显示更多（${limit} / ${results.length}）`,()=>{current.limit+=pageSize;render();},'apex-cause-option'));
    } else {
      if(category==='custom'){if(customRows.length||localRows.length)[...customRows,...localRows].forEach(x=>row(x));else heading('暂无自定义机构，在搜索框输入名称后添加');}
      if(hasArb){
        heading('优先显示的仲裁机构');
        (d.arbitration.priority||[]).map(name=>arb.find(x=>x.name===name)).filter(Boolean).forEach(x=>row({...x,kind:'arbitration'}));
      }
      if(hasCourt){heading(d.courtError?'法院通讯录暂不可用':`法院目录（${d.courts.nodes.filter(x=>x.level!=='分组').length}）`); d.courts.roots.forEach(x=>branch(x,list));}
      if(hasArb){
        heading(d.arbitrationError?'仲裁机构目录暂不可用':'仲裁机构 · 按省份');
        const grouped=new Map(); arb.forEach(x=>{const p=x.province||'其他';if(!grouped.has(p))grouped.set(p,[]);grouped.get(p).push(x);});
        [...grouped.keys()].sort((a,b)=>{const ai=provinceOrder.indexOf(a),bi=provinceOrder.indexOf(b);return (ai<0?999:ai)-(bi<0?999:bi)||a.localeCompare(b,'zh-CN');}).forEach(p=>groupBranch(p,grouped.get(p)));

      }
    }
    const value=query.trim();
    if(value){
      const exists=(d.courts.nodes.some(x=>x.name===value)||arb.some(x=>x.name===value)||customRows.some(x=>x.name===value)||localRows.some(x=>x.name===value));
      if(!exists){
        const kinds=category==='court'||courtOnly?['court']:category==='arbitration'?['arbitration']:['court','arbitration'];
        kinds.forEach(kind=>footer.append(button('添加自定义'+(kind==='court'?'法院':'仲裁机构')+'：'+value,()=>commit(value,kind,true),'apex-cause-use')));
      }
    }
    if(current.anchor.value) footer.append(button('清除机构',()=>commit('', 'court', false)));
    footer.hidden=!footer.childElementCount;list.scrollTop=reset?0:oldScroll;
  }
  function refreshLocal(session) {
    root.clearTimeout(session.localTimer);
    const request = session.localRequest = (session.localRequest || 0) + 1;
    session.localTimer = root.setTimeout(async () => {
      const query = session.query;
      const results = await Promise.allSettled([
        fetch('/api/case-manager/court-options?q='+encodeURIComponent(query)+'&limit=220').then(r=>r.ok?r.json():{}),
        fetch('/api/suohan/options?type=court').then(r=>r.ok?r.json():{})
      ]);
      if(current!==session || request!==session.localRequest) return;
      const first=results[0].status==='fulfilled' ? results[0].value.items || [] : [];
      const second=results[1].status==='fulfilled' ? results[1].value.court || [] : [];
      session.local=[...new Set([...first,...second].map(x=>String(typeof x==='string'?x:x?.name||'').trim()).filter(Boolean))].slice(0,500);
      render();
    }, session.query ? 180 : 0);
  }
  async function open(anchor, options = {}) {
    if (current?.anchor===anchor) return;
    close(); init();
    if (Object.prototype.hasOwnProperty.call(options,'value')) anchor.value = String(options.value || '');
    const session=current={anchor,onChange:options.onChange,category:'all',query:'',expanded:new Set(),limit:pageSize,courtOnly:anchor.dataset.apexTribunal==='court',data:{courts:courtIndex([]),arbitration:{items:[],sources:{},priority:[]}}};
    anchor.setAttribute('aria-haspopup','dialog');anchor.setAttribute('aria-controls',panel.id);anchor.setAttribute('aria-expanded','true');
    search.value='';panel.hidden=false;tabs.replaceChildren();list.replaceChildren();heading('正在读取机构目录…');footer.hidden=true;place();
    session.observer=new MutationObserver(()=>{if(!anchor.isConnected||!anchor.getClientRects().length)close();});
    session.observer.observe(anchor.closest('[role=dialog],#drawer,#seriesSide,.form-card,#seriesChildTableHost')||anchor.parentElement,{attributes:true,childList:true,subtree:true});
    refreshLocal(session);
    try {const d=await load();if(current!==session)return;session.data=d;const supreme=d.courts.roots.find(x=>x.name==='最高人民法院');if(supreme)session.expanded.add(supreme.id);render();place();} catch (_) {if(current===session){heading('机构目录暂不可用，可直接输入名称');}}
  }
  doc.addEventListener('focusin', event=>{if(event.target.matches?.(selector)&&!event.target.readOnly&&!event.target.disabled&&!writing)open(event.target);else if(current && event.target!==current.anchor&&!panel.contains(event.target))close();});
  doc.addEventListener('click',event=>{if(event.target.matches?.(selector)&&!event.target.readOnly&&!event.target.disabled&&!writing)open(event.target);});
  doc.addEventListener('pointerdown',event=>{if(current&&event.target!==current.anchor&&!panel.contains(event.target))close();});
  doc.addEventListener('input',event=>{if(current&&event.target===current.anchor&&!writing&&!event.isComposing){search.value=event.target.value;updateQuery();}});
  doc.addEventListener('keydown',event=>{if(current&&event.key==='Escape'){event.preventDefault();close(true);}});
  root.addEventListener('resize',place);doc.addEventListener('scroll',event=>{if(current&&!panel.contains(event.target))place();},true);
  root.ApexTribunalPicker={open,close,load};
})(window);
