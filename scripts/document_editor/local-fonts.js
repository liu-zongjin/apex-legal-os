// The editor asks for the faces used by layout, including new ones after edits.
// Never build a font URL from document text or enumerate all weights on open.
const key=name=>name.trim().toLowerCase();
const chinese=name=>/[\u3400-\u9fff]/.test(name);
const MAX_BYTES=96*1024**2;
const MAX_FACE=24*1024**2;
const quoted=name=>'"'+CSS.escape(name)+'"';
const fontStack=names=>[...names].map(quoted).join(', ');
// These arrays are private fetch results. Neither the catalogue nor the
// renderer writes to them. Embedded files and caller-owned arrays never
// qualify, even if they provide a matching family, id or hash.
const ownedFontData=new WeakSet();
export const isLocalFontData=bytes=>ownedFontData.has(bytes);

export function localFonts(fonts,request,digest,article=false){
  const families=new Map(),lookup=new Map();
  for(const face of fonts){
    const name=key(face.family);
    if(!families.has(name)) families.set(name,{family:face.family,faces:[],names:new Set([face.family])});
    families.get(name).faces.push(face);
  }
  // A real family takes precedence over any substitute, regardless of scan order.
  for(const [name,row] of families) lookup.set(name,row);
  for(const row of families.values()){
    for(const face of row.faces) for(const alias of face.alias||[]){
      const name=key(alias);
      if(!lookup.has(name)) lookup.set(name,row);
      if(lookup.get(name)===row)row.names.add(alias);
    }
  }

  const cache=new Map(),fallback=new Set(),hashes=new Map();
  let refresh;
  let used=0;
  // Several weights/faces of a TTC can resolve to the same file. Share only
  // the file data, never the face index, request, or admission checks.
  const collections=new Map();
  const describe=(face,bytes,hash)=>({
    request:{family:face.family,style:face.style||'normal',weight:face.weight},
    id:'face'+face.i,faceIndex:face.faceIndex||0,bytes,hash
  });
  function cachedFace(face,limit,reserve){
    const id=face.i;
    const entry=cache.get(id);
    if(face.localOnly||entry===null)return;
    const source=entry?.buffer?.deref();
    if(source)return source;
    if(entry?.pending)return entry.pending;
    const resident=entry&&collections.get(entry.hash)?.deref();
    if(resident){
      const result=describe(face,resident,entry.hash);
      entry.buffer=new WeakRef(result);
      return result;
    }
    if(!entry&&(cache.size>=(reserve?47:48)||used>=limit))return;
    const pending=load(face,limit,entry).then(result=>{
      if(!result){cache.set(id,entry||null);return}
      if(typeof WeakRef==='function'&&result.bytes.length>=1024**2){
        cache.set(id,{buffer:new WeakRef(result),size:result.bytes.length,hash:result.hash});
      }
      return result;
    });
    cache.set(id,{pending});
    return pending;
  }
  async function load(face,limit,entry){
    try{
      const response=await request(face.i);
      const exceeds=size=>entry?size>entry.size:used+size>limit;
      if(exceeds(Number(response.headers.get('Content-Length')))){
        await response.body?.cancel();
        return;
      }
      let bytes=new Uint8Array(await response.arrayBuffer());
      if(exceeds(bytes.length))return;
      const hash='sha256:'+await digest(bytes);
      if(exceeds(bytes.length))return;
      if(entry&&entry.hash!==hash)return;
      if(!entry)used+=bytes.length;
      hashes.set(face.i,hash);
      if(typeof WeakRef==='function'){
        const shared=collections.get(hash)?.deref();
        if(shared?.length===bytes.length)bytes=shared;
        else collections.set(hash,new WeakRef(bytes));
      }
      ownedFontData.add(bytes);
      return describe(face,bytes,hash);
    }catch(error){
      // The file may have been removed since enumeration. The browser can still
      // resolve an installed face by name, and the editor reports substitutions.
      console.warn('未能读取本机字体',face.family,error);
    }
  }
  function closestFace(row,weight,style){
    const rank=f=>Math.abs(f.weight-weight)+((f.style||'normal')===style?0:1000);
    return row.faces.reduce((a,b)=>rank(a)<=rank(b)?a:b);
  }
  // A family name alone cannot distinguish a loaded typeface from a fallback.
  // Reuse the file hashes already computed for shaping, including TTC face indices.
  function paperFace(name,bold,italic){
    const row=name&&lookup.get(key(name));
    if(!row)return null;
    const face=closestFace(row,bold?700:400,italic?'italic':'normal');
    return [face.family,face.faceIndex||0,hashes.get(face.i)||'local',fallback.has(row)];
  }
  async function resolve({families:names,faces,signal}){
    const sources=new Set(),substitutions=[];
    const needs=faces?.length?faces:names.map(family=>({family,weight:400,style:'normal'}));
    for(const from of needs){
      if(signal?.aborted)return;
      const row=lookup.get(key(from.family));
      if(!row)continue;
      const face=closestFace(row,from.weight,from.style);
      // Leave room for a new face chosen after opening a large, mixed-font article.
      const reserve=article&&!row.chosen;
      const limit=reserve?MAX_BYTES-MAX_FACE:MAX_BYTES;
      const source=await cachedFace(face,limit,reserve);
      if(!source){
        if(!fallback.has(row)){
          fallback.add(row);
          refresh?.(row);
        }
        continue;
      }
      sources.add(source);
      const to=source.request;
      // A localized family name (FangSong / 仿宋) still uses the same file.
      // Keep the warning for genuine substitutes such as WPS FangS-SC.
      if(key(to.family)!==key(from.family)||to.weight!==from.weight||to.style!==from.style){
        const substitute=face.fallbackAliases?.some(alias=>key(alias)===key(from.family));
        substitutions.push({from,to,match:substitute?'similar':'metric'});
      }
    }
    return {sources:[...sources],substitutions,defaultFont:{family:'Times New Roman',sizeHalfPoints:24},
      maxFontBytes:MAX_FACE,language:'zh-CN'};
  }

  function attach(editor,mount,fail){
    const items=[...families.values()].map(({family,names})=>{
      const label=[...names].find(chinese)||family;
      const alt=family!==label?family:[...names].find(n=>!chinese(n)&&n!==label);
      return {family,label,alt,search:[...names].map(key)};
    });
    // Even without a local inventory, route the standard and document-only
    // fonts through the same menu so its search box owns keyboard focus.
    for(const family of editor.getAvailableFonts()){
      if(!lookup.has(key(family)))items.push({family,label:family,search:[key(family)]});
    }
    if(!items.length)return;
    const common=['宋体','宋体-简','仿宋','仿宋_GB2312','楷体','黑体','华文中宋','苹方-简','微软雅黑','等线'];
    const rank=new Map(common.map((family,index)=>[family,index]));
    const collator=new Intl.Collator('zh-CN');
    items.sort((a,b)=>(rank.get(a.label)??common.length)-(rank.get(b.label)??common.length)||
      Number(chinese(b.label))-Number(chinese(a.label))||collator.compare(a.label,b.label));
    const menu=attachMenu(editor,mount,fail,items,lookup,article,family=>{
      const row=lookup.get(key(family));
      if(!row||row.chosen)return;
      row.chosen=true;
      if(fallback.delete(row)){
        // Only retry misses. Successful weights still count towards the cap.
        for(const face of row.faces)if(cache.get(face.i)===null)cache.delete(face.i);
      }
    });
    if(!families.size)return menu;
    const display=localDisplay(mount.querySelector('.docx-editor__scroll-container'),lookup,fallback,fail);
    refresh=display.refresh;
    fallback.forEach(refresh);
    return ()=>{refresh=null;display.stop();menu()};
  }
  function applyPaperFonts(root){
    if(fallback.size)for(const node of root.querySelectorAll('.layout-run-text'))displayFont(node,lookup,fallback);
  }
  return {resolve,attach,applyPaperFonts,paperFace};
}

// For large system collections and unavailable files, the renderer sometimes
// puts unrelated embedded substitutes *before* the requested family. Restore
// the installed family and its aliases for display only, never in the document.
function displayFont(node,lookup,fallback){
  const stack=node.style.fontFamily;
  if(!stack.startsWith('docx-embedded-'))return;
  const family=stack.split(',').map(n=>n.trim().replace(/^["']|["']$/g,''))
    .find(n=>!n.startsWith('docx-embedded-'));
  const row=family&&lookup.get(key(family));
  if(!fallback.has(row))return;
  node.style.fontFamily=fontStack(row.names)+', '+stack;
}
function localDisplay(mount,lookup,fallback,fail){
  const selector='.layout-run-text';
  const update=node=>displayFont(node,lookup,fallback);
  const observer=new MutationObserver(records=>{
    for(const record of records){
      if(record.type==='attributes'){
        if(record.target.matches(selector))update(record.target);
      }else for(const node of record.addedNodes){
        if(node.nodeType!==1)continue;
        if(node.matches(selector))update(node);
        else node.querySelectorAll(selector).forEach(update);
      }
    }
  });
  let stopped=false,frame;
  function refresh(row){
    if(!frame)frame=requestAnimationFrame(()=>{
      frame=0;
      mount.querySelectorAll(selector).forEach(update);
      observer.observe(mount,{childList:true,subtree:true,attributeFilter:['style']});
    });
    // Warn only on an explicit choice. A WPS-only font may not be installed.
    if(!row.chosen)return;
    const src=[...row.names].map(name=>'local('+quoted(name)+')').join(',');
    new FontFace('stella-local-check',src).load().catch(()=>{
      if(!stopped&&fallback.has(row)&&!document.getElementById('status')?.textContent)
        fail(Error('无法显示本机字体“'+row.family+'”，已使用替代字体。'));
    });
  }
  return {refresh,stop(){stopped=true;cancelAnimationFrame(frame);observer.disconnect()}};
}

function attachMenu(editor,mount,fail,items,lookup,article,choose){
  const box=document.createElement('div');
  box.id='local-fonts';
  box.hidden=true;
  box.innerHTML='<input id="local-font-search" class="docx-toolbar__font-search" role="combobox" aria-label="搜索字体" aria-controls="local-font-options" aria-autocomplete="list" aria-expanded="true" autocomplete="off" placeholder="搜索中文或英文字体名">'+
    '<div id="local-font-options" role="listbox" aria-label="字体"></div><div role="status">没有匹配的字体</div>';
  mount.after(box);
  const [input,list,empty]=box.children;
  const events=new AbortController();
  const options={capture:true,signal:events.signal};
  const trigger='.docx-toolbar__font-family-trigger';
  const height=36;
  let pin,button,current,rows=[],active=0;
  function close(focus=false){
    if(!button)return;
    button.setAttribute('aria-expanded','false');
    button=null;
    box.hidden=true;
    if(focus)editor.focus();
    editor.releaseSelection(pin);
  }
  function render(){
    // Keep a small window of rows even with thousands of installed families.
    const start=Math.max(0,Math.floor(list.scrollTop/height)-2);
    const end=Math.min(rows.length,start+14);
    const fragment=document.createDocumentFragment();
    for(let i=start;i<end;i++){
      const row=rows[i],option=document.createElement('button');
      option.type='button';option.tabIndex=-1;
      option.dataset.family=row.family;
      option.id='local-font-'+i;
      option.setAttribute('role','option');
      option.setAttribute('aria-posinset',i+1);
      option.setAttribute('aria-setsize',rows.length);
      option.setAttribute('aria-selected',row.family===current);
      option.classList.toggle('active',i===active);
      option.style.top=i*height+'px';
      option.title=row.label;
      const label=document.createElement('span');
      label.textContent=row.label;
      // Native CSS only. Scrolling the menu must not fetch font files.
      label.style.fontFamily=fontStack(lookup.get(key(row.family))?.names||[row.family]);
      option.append(label);
      if(row.alt){
        const alt=document.createElement('small');
        alt.textContent=row.alt;
        option.append(alt);
      }
      fragment.append(option);
    }
    list.replaceChildren(fragment);
    if(active>=start&&active<end)input.setAttribute('aria-activedescendant','local-font-'+active);
    else input.removeAttribute('aria-activedescendant');
  }
  function search(){
    const q=key(input.value);
    rows=q?items.filter(row=>row.search.some(name=>name.includes(q))):items;
    if(q)rows.sort((a,b)=>Number(b.search.includes(q))-Number(a.search.includes(q)));
    // Opening the picker should highlight the applied face, not a different
    // first entry. With a query, Enter still accepts the best match.
    active=q?0:Math.max(0,rows.findIndex(row=>row.family===current));
    empty.hidden=!!rows.length;
    list.hidden=!rows.length;
    list.style.setProperty('--list-height',rows.length*height+'px');
    list.scrollTop=Math.max(0,(active+1)*height-list.clientHeight);
    render();
  }
  function open(event){
    const target=event.target.closest(trigger);
    if(!target||target.disabled||mount.closest('[inert]'))return;
    event.stopPropagation();
    event.preventDefault();
    if(button)return close(true);
    pin=editor.retainSelection();
    button=target;
    button.setAttribute('aria-expanded','true');
    const name=editor.snapshot().formatting?.fontFamily||'';
    current=lookup.get(key(name))?.family||name;
    const rect=button.getBoundingClientRect();
    box.hidden=false;
    box.style.left=Math.max(8,Math.min(rect.left,innerWidth-box.offsetWidth-8))+'px';
    box.style.top=rect.bottom+4+'px';
    box.style.maxHeight=Math.max(90,innerHeight-rect.bottom-12)+'px';
    input.value='';
    search();
    input.focus({preventScroll:true});
  }
  function select(family){
    if(!button||!family||mount.closest('[inert]'))return;
    // The built-in command infers eastAsia from the family name and misses
    // Han fonts like MiSans. Keep an existing eastAsia choice for Latin-only
    // faces. Article HTML has a single family for both scripts.
    const command={type:'setMarkAttr',mark:'fontFamily',attr:'family',value:family};
    choose(family);
    const applyHan=article||lookup.get(key(family))?.faces.some(face=>face.hasHan);
    const ok=editor.can(command).ok && (applyHan && editor.surface
      ? editor.surface.setRunProperty('rFonts',{ascii:family,hAnsi:family,eastAsia:family})===null
      : editor.exec(command).ok);
    close(true);
    if(!ok)fail(Error('无法在当前位置应用该字体。'));
  }
  input.oninput=search;
  input.onkeydown=e=>{
    if(e.isComposing||e.keyCode===229)return;
    if(e.key==='Escape')close(true);
    else if(e.key==='Enter')select(rows[active]?.family);
    else if(['ArrowDown','ArrowUp'].includes(e.key)&&rows.length){
      active=Math.max(0,Math.min(rows.length-1,active+(e.key==='ArrowDown'?1:-1)));
      if(active*height<list.scrollTop)list.scrollTop=active*height;
      if((active+1)*height>list.scrollTop+list.clientHeight)list.scrollTop=(active+1)*height-list.clientHeight;
      render();
    }else return;
    e.preventDefault();
  };
  list.onscroll=render;
  list.onmousedown=e=>e.preventDefault();
  list.onclick=e=>select(e.target.closest('[data-family]')?.dataset.family);
  mount.addEventListener('click',open,options);
  mount.addEventListener('keydown',e=>{if(e.key==='ArrowDown')open(e)},options);
  function outside(e){
    if(button&&!box.contains(e.target)&&!button.contains(e.target))close();
  }
  document.addEventListener('pointerdown',outside,options);
  document.addEventListener('focusin',outside,options);
  window.addEventListener('resize',()=>close(),options);
  return ()=>{events.abort();close();box.remove()};
}
