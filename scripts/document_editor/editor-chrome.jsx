import React from 'react';
import {createPortal,flushSync} from 'react-dom';
import {DocxEditor,VerticalRuler,useMeasurementUnit,usePageSetup,useZoom} from '@docx-editor.dev/react';
import {goToHeading} from '@docx-editor.dev/core/editor';
import {useRevisionStyle} from './revision-options.jsx';
import {Ribbon} from './word-ribbon.jsx';
import {sizes} from './font-sizes.js';
import './ruler.css';

const $ = id=>document.getElementById(id);
const paperFit = {type:'fit',fit:'pageWidth',minZoom:.25,maxZoom:1};


export function attachPaperTools(editor){
  const viewport=$('mount').querySelector('.docx-editor__scroll-container');
  const pagination=$('pagination');
  const releasePicker=attachPagePicker(editor,pagination,viewport);
  let frame;
  function updatePage(){
    frame=0;
    const total=editor.getTotalPages();
    const page=editor.getCurrentPage('viewport');
    const cols=editor.surface?.publishedLayout().stellaGrid?.columns||1;
    const first=page-(page-1)%cols,last=Math.min(total,first+cols-1);
    const label=total?'第 '+(first===last?first:first+'–'+last)+' / '+total+' 页':'';
    if(pagination.textContent!==label)pagination.textContent=label;
  }
  function schedule(){
    if(!frame)frame=requestAnimationFrame(updatePage);
  }
  function update({formatting}){
    const size=formatting?.fontSizePt;
    const label=sizes.get(size);
    const text=size?(label?label+' · ':'')+size+' 磅':'';
    if($('text-size').textContent!==text)$('text-size').textContent=text;
    schedule();
  }
  const off=editor.on('selectionChange',update);
  // Applying a size or undoing it need not move the selection.
  const offChange=editor.on('change',()=>update(editor.snapshot()));
  $('mount').addEventListener('paper-columns',schedule);
  viewport.addEventListener('scroll',schedule,{passive:true});
  const resize=new ResizeObserver(schedule);
  resize.observe(viewport);
  update(editor.snapshot());
  return ()=>{
    releasePicker();
    off();
    offChange();
    $('mount').removeEventListener('paper-columns',schedule);
    viewport.removeEventListener('scroll',schedule);
    resize.disconnect();
    cancelAnimationFrame(frame);
  };
}

const pageQuery=text=>text.normalize('NFKC').trim().replace(/^−/,'-').toLowerCase();

// Collect destinations only when the reader searches. Published fragments
// identify physical sheets, even with restarted numbering or a multi-page view.
// Never force a pending full-document layout just to label a result.
function pageDestinations(editor){
  const headings=editor.getOutline().filter(h=>h.text.trim());
  const pending=new Set(headings.map(h=>h.blockId)),pages=new Map();
  for(const page of editor.surface.publishedLayout().pages){
    if(!pending.size)break;
    for(const f of page.fragments){
      if(f.kind==='paragraph'&&pending.has(f.paragraphId)&&f.lines.some(line=>line.spans.some(s=>s.text?.trim()))){
        pages.set(f.paragraphId,page.index+1);
        pending.delete(f.paragraphId);
      }
    }
  }
  const targets=headings.map(({text,level,blockId})=>({
    text,blockId,page:pages.get(blockId),label:'标题 '+(level+1),key:pageQuery(text)
  }));
  for(const {name,hidden} of editor.query({type:'bookmarks'})){
    if(!hidden)targets.push({text:name,label:'书签',key:pageQuery(name)});
  }
  return targets;
}

function attachPagePicker(editor,toggle,viewport){
  const panel=$('page-picker'),input=$('go-page'),hint=$('page-hint'),bookmarks=$('page-bookmarks');
  const shortcut=/Mac/.test(navigator.platform)?'⌘G':'Ctrl+G';
  toggle.title='定位页码、标题或书签 · '+shortcut;
  toggle.setAttribute('aria-keyshortcuts','Control+G Meta+G');
  const steps=[...panel.querySelectorAll('[data-step]')];
  const labels=steps.map(button=>button.textContent);
  const results=$('page-targets'),context=$('page-context');
  const batch=6;
  let current,pin,origin,session,targets,matches,active;
  function close(){
    if(!session)return;
    session.abort();
    session=null;
    panel.hidden=true;
    toggle.setAttribute('aria-expanded','false');
    if(pin!=null)editor.releaseSelection(pin);
    pin=origin=targets=matches=null;
    // Version changes reuse this form. The next editor reads its page
    // labels from these buttons, even if the last session ended mid-search.
    steps.forEach((button,i)=>{button.textContent=labels[i]});
    input.setAttribute('aria-expanded','false');
    input.removeAttribute('aria-activedescendant');
    input.removeAttribute('aria-invalid');
    results.hidden=true;
    results.replaceChildren();
    input.value=context.textContent='';
  }
  function message(error){
    if(error)input.setAttribute('aria-invalid','true');
    else input.removeAttribute('aria-invalid');
    hint.textContent=error||'用 +3、−2 前后跳页，按 ↓ 浏览标题和书签';
  }
  function show(){
    const search=!!matches,first=search?Math.floor(active/batch)*batch:0;
    context.hidden=$('page-total').hidden=search;
    results.hidden=!matches?.length;
    input.setAttribute('aria-expanded',String(!results.hidden));
    input.removeAttribute('aria-activedescendant');
    results.replaceChildren();
    const names=search?['首组','上一组','下一组','末组']:labels;
    steps.forEach((button,i)=>{
      button.textContent=names[i];
      button.disabled=search?(i<2?first===0:first+batch>=matches.length):
        (i<2?current<=1:current>=editor.getTotalPages());
    });
    if(!search)return message();
    input.removeAttribute('aria-invalid');
    hint.textContent=matches.length?(active+1)+' / '+matches.length+'　↑ ↓ 选择，回车跳转':'没有匹配的标题或书签';
    for(let i=first;i<Math.min(first+batch,matches.length);i++){
      const item=matches[i],option=document.createElement('button');
      option.type='button';
      option.tabIndex=-1;
      option.dataset.target=i;
      option.id='page-target-'+i;
      option.setAttribute('role','option');
      option.setAttribute('aria-selected',String(i===active));
      option.setAttribute('aria-posinset',i+1);
      option.setAttribute('aria-setsize',matches.length);
      const kind=document.createElement('span'),name=document.createElement('span');
      kind.textContent=item.label;
      name.textContent=name.title=item.text;
      option.append(kind,name);
      if(item.page){
        const page=document.createElement('span');
        page.textContent='第 '+item.page+' 页';
        option.append(page);
      }
      results.append(option);
      if(i===active)input.setAttribute('aria-activedescendant',option.id);
    }
    const selected=results.children[active-first];
    if(selected&&results.scrollHeight>results.clientHeight)selected.scrollIntoView({block:'nearest'});
  }
  function search(){
    const query=pageQuery(input.value);
    if(/^[+-]?\d+$|^[+-]$/.test(query))matches=null;
    else{
      targets??=pageDestinations(editor);
      const words=query.split(/\s+/);
      matches=query?targets.filter(item=>words.every(word=>item.key.includes(word))):targets;
      active=Math.max(0,matches.findIndex(item=>query?item.key===query:item.page===current));
    }
    show();
  }
  function choose(index){
    const target=matches[index];
    if(!target)return message('没有匹配的标题或书签');
    close();
    if(target.blockId?goToHeading(editor,target.blockId):editor.exec({type:'goToBookmark',name:target.text}).ok){
      editor.focus();
    }else{
      toggle.click();
      message('目标已变化，请重新查找');
    }
  }
  function update(page){
    current=page;
    matches=null;
    input.value=page;
    $('page-total').textContent='/ '+editor.getTotalPages()+' 页';
    const sheet=editor.surface.publishedLayout().pages[page-1];
    const line=sheet?.fragments.find(f=>f.kind==='paragraph'&&f.lines[0]?.spans.length)?.lines[0];
    const text=line?.spans.map(s=>s.text).join('').trim();
    context.textContent=text?'第 '+page+' 页 · '+text:'';
    show();
    input.focus({preventScroll:true});
    input.select();
  }
  function jump(page,stay){
    const total=editor.getTotalPages();
    if(!Number.isInteger(page)||page<1||page>total||!editor.scrollToPage(page)){
      message('请输入 1 到 '+total+' 之间的页码');
      input.focus({preventScroll:true});
      input.select();
      return;
    }
    if(stay)return update(page);
    close();
    toggle.focus({preventScroll:true});
  }
  // Advance from the last requested sheet, even if its neighbour is in
  // the same row or a previous scroll has not finished painting yet.
  function step(name){
    if(matches){
      if(!matches.length)return;
      const last=matches.length-1;
      active=Math.max(0,Math.min(last,{first:0,prev:active-batch,next:active+batch,last}[name]));
      show();
      input.focus({preventScroll:true});
      return;
    }
    const page={first:1,prev:current-1,next:current+1,last:editor.getTotalPages()}[name];
    if(page>=1&&page<=editor.getTotalPages())jump(page,true);
  }
  toggle.onclick=()=>{
    if(session)return close();
    session=new AbortController();
    const {signal}=session;
    origin=document.activeElement;
    pin=editor.retainSelection();
    panel.hidden=false;
    toggle.setAttribute('aria-expanded','true');
    bookmarks.disabled=!editor.can({type:'openGoTo'}).ok;
    update(editor.getCurrentPage('viewport'));
    let composing=false;
    input.addEventListener('compositionstart',()=>{composing=true},{signal});
    input.addEventListener('compositionend',()=>{composing=false;search()},{signal});
    input.addEventListener('input',event=>{if(!composing&&!event.isComposing)search()},{signal});
    // WebKit blurs the field to <body> when a button is pressed. A page
    // reveal then refocuses the paper and dismisses the picker mid-step.
    panel.addEventListener('mousedown',event=>{
      if(event.button===0&&event.target.closest('button'))event.preventDefault();
    },{signal});
    panel.addEventListener('submit',event=>{
      event.preventDefault();
      if(composing)return;
      if(matches)return choose(active);
      const raw=pageQuery(input.value);
      const n=/^[+-]?\d+$/.test(raw)?Number(raw):NaN;
      jump(/^[+-]/.test(raw)?current+n:n,false);
    },{signal});
    panel.addEventListener('click',event=>{
      if(event.target===bookmarks){
        close();
        editor.focus();
        editor.exec({type:'openGoTo'});
      }else if(event.target.dataset.step)step(event.target.dataset.step);
      else if(results.contains(event.target)){
        const option=event.target.closest('[data-target]');
        if(option)choose(Number(option.dataset.target));
      }
    },{signal});
    panel.addEventListener('keydown',event=>{
      if(composing||event.isComposing||event.keyCode===229)return;
      if(event.key==='Escape'){
        event.preventDefault();
        const target=origin?.isConnected&&origin!==document.body&&origin.offsetWidth?origin:toggle;
        close();
        target.focus({preventScroll:true});
      }else if(event.ctrlKey||event.metaKey||event.altKey||event.shiftKey)return;
      else if(event.target===input&&['ArrowDown','ArrowUp'].includes(event.key)){
        event.preventDefault();
        if(!matches){
          input.value='';
          search();
        }else if(matches.length){
          active=Math.min(matches.length-1,Math.max(0,active+(event.key==='ArrowDown'?1:-1)));
          show();
        }
      }else if(['PageUp','PageDown'].includes(event.key)){
        event.preventDefault();
        step(event.key==='PageUp'?'prev':'next');
      }
    },{signal});
    for(const name of ['pointerdown','focusin'])document.addEventListener(name,event=>{
      if(!panel.contains(event.target)&&event.target!==toggle)close();
    },{signal,capture:true});
    viewport.addEventListener('wheel',close,{signal,passive:true});
  };
  return ()=>{close();toggle.onclick=null};
}

// Listen to the page's shared color-theme.js, including changes while the
// tab is inactive. Keep the engine, document and undo session mounted.
function observeAppearance(update){
  const observer=new MutationObserver(update);
  observer.observe(document.documentElement,{attributeFilter:['class']});
  return ()=>observer.disconnect();
}
const mode=()=>document.documentElement.classList.contains('dark-mode')?'dark':'light';

// Both vendor rulers commit on release and keep provisional values internally.
// On interruption discard just those components before another release can
// commit stale margins/indents. Never dispatch an edit or undo to cancel.
function useRulerEpoch(enabled){
  const [epoch,reset]=React.useReducer(n=>n+1,0);
  React.useEffect(()=>{
    if(!enabled)return;
    const mount=$('mount');
    let session;
    function start(e){
      if(!e.target.closest('.docx-horizontal-ruler,.docx-ruler-marker'))return;
      if(e.button!==0||!e.isPrimary||session){
        e.preventDefault();
        e.stopPropagation();
        return;
      }
      session=new AbortController();
      const {signal}=session;
      const finish=()=>{session.abort();session=null};
      const cancel=()=>{finish();flushSync(reset)};
      const on=(name,fn)=>window.addEventListener(name,fn,{signal,capture:true});
      // The vertical engine uses document mouse events, without capture.
      const marker=e.target.closest('.docx-ruler-marker');
      if(marker&&e.pointerType==='mouse')marker.setPointerCapture(e.pointerId);
      on('pointerup',event=>{if(event.pointerId===e.pointerId)finish()});
      for(const name of ['pointercancel','lostpointercapture']){
        on(name,event=>{if(event.pointerId===e.pointerId)cancel()});
      }
      window.addEventListener('blur',cancel,{signal});
      on('resize',cancel);
      on('wheel',event=>{if(event.ctrlKey||event.metaKey)cancel()});
      on('keydown',event=>{
        if(event.isComposing||['Shift','Alt','Control','Meta'].includes(event.key))return;
        if(event.key==='Escape'){
          event.preventDefault();
          event.stopPropagation();
        }
        // A navigation key may move the selection (and the target section).
        cancel();
      });
    }
    mount.addEventListener('pointerdown',start,true);
    return ()=>{session?.abort();mount.removeEventListener('pointerdown',start,true)};
  },[enabled]);
  return epoch;
}

// A stationary ruler has no way to reveal the lower margin by scrolling the
// document. Offer an independent full-sheet scale, also on keyboard focus of
// an off-screen handle. The engine still owns tick positions and hit testing.
function PageRuler({overview,setOverview}){
  const {pageSetup,isEnabled,apply}=usePageSetup();
  const {zoom}=useZoom();
  const {unit}=useMeasurementUnit();
  const rail=React.useRef(null);
  const [height,setHeight]=React.useState(0);
  const [preview,setPreview]=React.useState(null);
  const pending=React.useRef(null);
  React.useLayoutEffect(()=>{
    const observer=new ResizeObserver(([entry])=>setHeight(entry.contentRect.height));
    observer.observe(rail.current);
    return ()=>observer.disconnect();
  },[]);
  // 1 CSS px = 15 twips at 100%. Leave room for a zero-margin handle.
  const fit=height>12&&pageSetup?(height-6)*15/pageSetup.pageHeightTwips:zoom;
  const compact=overview&&fit<zoom;
  const scale=compact?fit:zoom;
  const box=preview&&pageSetup?{...pageSetup,marginsTwips:{...pageSetup.marginsTwips,...preview}}:pageSetup;
  function change(margin){
    pending.current=margin;
    setPreview(margin);
  }
  function commit(){
    // Keyboard changes can preview and commit in the same event.
    const margin=pending.current;
    change(null);
    if(margin&&isEnabled)apply({scope:'section',marginTopTwips:margin.top,marginBottomTwips:margin.bottom});
  }
  function reveal(event){
    const rect=event.target.getBoundingClientRect();
    if(rect.bottom>rail.current.getBoundingClientRect().bottom)setOverview(true);
  }
  const title=compact?'恢复实际比例标尺':'显示整页标尺，调整上下边距';
  const bottom=preview?.bottom!==undefined;
  const value=preview?.bottom??preview?.top;
  return <div className="wr-ruler-side" data-sparse={zoom<.45||undefined}>
    {fit<zoom&&<button type="button" title={title} aria-label="整页纵标尺" aria-pressed={compact}
      onClick={()=>setOverview(!overview)}>
      <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor"
        strokeWidth="1.25" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M2 1h12M2 15h12"/>
        <path d={compact?'M5.5 6L8 3.5 10.5 6M5.5 10L8 12.5 10.5 10':'M5.5 4L8 6.5 10.5 4M5.5 12L8 9.5 10.5 12'}/>
      </svg>
    </button>}
    {preview&&box&&<span aria-hidden="true" style={{top:(bottom?box.pageHeightTwips-value:value)*scale/15}}>
      {bottom?'下边距':'上边距'} {unit==='cm'?(value*2.54/1440).toFixed(2)+' cm':(value/1440).toFixed(2)+' in'}
    </span>}
    <div ref={rail} className="wr-ruler-track" onFocus={reveal} data-compact={compact||undefined}
      data-sparse={scale<.45||undefined}>
      {box&&<VerticalRuler unit={unit} pageSetup={box} zoom={scale} editable={isEnabled}
        onTopMarginChange={top=>change({top})} onBottomMarginChange={bottom=>change({bottom})}
        onMarginDragEnd={commit}/>}
    </div>
  </div>;
}

function FontNotice({fonts,dismiss}){
  const [open,setOpen]=React.useState(false);
  const ref=React.useRef(null);
  React.useEffect(()=>{
    if(!open)return;
    const close=e=>{if(!ref.current?.contains(e.target))setOpen(false)};
    const escape=e=>{
      if(e.key==='Escape'){setOpen(false);ref.current?.firstElementChild.focus()}
    };
    document.addEventListener('pointerdown',close);
    document.addEventListener('keydown',escape);
    return ()=>{
      document.removeEventListener('pointerdown',close);
      document.removeEventListener('keydown',escape);
    };
  },[open]);
  if(!fonts.length)return null;
  return createPortal(<div ref={ref}>
    <button type="button" aria-expanded={open} title={fonts.join('、')} onClick={()=>setOpen(!open)}>替代字体 · {fonts.length}</button>
    {open&&<div className="font-popover">
      <strong>以下字体已用其他字形显示</strong>
      <p>{fonts.join('、')}</p>
      <p>换行和分页可能变化，定稿前请核对。</p>
      <button onClick={dismiss}>本次忽略</button>
    </div>}
  </div>,$('font-notice'));
}

export function EditorView({article,ribbon,onReady,...props}){
  const revisionStyle=useRevisionStyle();
  const [editor,attach]=React.useState(null);
  const ready=React.useCallback(ed=>{onReady(ed);attach(ed)},[onReady]);
  const colorMode=React.useSyncExternalStore(observeAppearance,mode);
  React.useEffect(()=>{
    if(article)return;
    const button=$('switch-mode');
    button.title=colorMode==='dark'?'切换到白天模式':'切换到黑夜模式';
    button.setAttribute('aria-label',button.title);
  },[article,colorMode]);
  const [rulers,setRulers]=React.useState(()=>$('rulers').getAttribute('aria-pressed')==='true');
  const [overview,setOverview]=React.useState(false);
  const [columns,setColumns]=React.useState(1);
  React.useLayoutEffect(()=>{
    const mount=$('mount');
    const sync=()=>setColumns(Number(mount.dataset.pageColumns)||1);
    sync();
    mount.addEventListener('paper-columns',sync);
    return ()=>mount.removeEventListener('paper-columns',sync);
  },[editor]);
  const showRulers=rulers&&columns===1;
  const rulerEpoch=useRulerEpoch(showRulers);
  React.useEffect(()=>{
    const button=$('rulers');
    button.disabled=columns>1;
    button.title=columns>1?'返回单页后可使用标尺':'显示或隐藏标尺';
    button.setAttribute('aria-pressed',String(showRulers));
    button.onclick=()=>{
      button.setAttribute('aria-pressed',String(!rulers));
      setRulers(!rulers);
    };
    return ()=>{button.onclick=null};
  },[rulers,article,columns,showRulers]);
  return <DocxEditor {...props} revisionMarkup={revisionStyle.markup} colorMode={colorMode} rulers={showRulers} rulerEpoch={rulerEpoch}
    verticalRuler={<PageRuler key={rulerEpoch} overview={overview} setOverview={setOverview}/>} zoomMode={article?'auto':paperFit}
    onReady={ready} toolbarChildren={editor&&<Ribbon ed={editor} revisionStyle={revisionStyle} columns={columns} rulers={showRulers} {...ribbon}/>}
    renderFontNotice={article?undefined:notice=><FontNotice {...notice}/>}/>;
}
