import React from 'react';
import {createPortal} from 'react-dom';
import {DocxEditor} from '@docx-editor.dev/react';
import {Ribbon} from './word-ribbon.jsx';
import {sizes} from './font-sizes.js';

const $ = id=>document.getElementById(id);
const paperFit = {type:'fit',fit:'pageWidth',minZoom:.25,maxZoom:1};


export function attachPaperTools(editor){
  const viewport=$('mount').querySelector('.docx-editor__scroll-container');
  const pagination=$('pagination'),input=$('go-page');
  let frame;
  function updatePage(){
    frame=0;
    const total=editor.getTotalPages();
    const label=total?'第 '+editor.getCurrentPage('viewport')+' / '+total+' 页':'';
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
  function close(){
    pagination.hidden=false;
    input.hidden=true;
  }
  pagination.onclick=()=>{
    input.value=editor.getCurrentPage('viewport');
    pagination.hidden=true;
    input.hidden=false;
    input.focus();
    input.select();
  };
  input.onkeydown=event=>{
    if(event.isComposing)return;
    if(event.key==='Enter'){
      const page=Number(input.value);
      if(!Number.isInteger(page)||page<1||page>editor.getTotalPages()){
        input.value='';
        input.placeholder='1–'+editor.getTotalPages();
        return;
      }
      editor.scrollToPage(page);
    }else if(event.key!=='Escape')return;
    close();
    pagination.focus({preventScroll:true});
  };
  input.onblur=close;
  const off=editor.on('selectionChange',update);
  // Applying a size or undoing it need not move the selection.
  const offChange=editor.on('change',()=>update(editor.snapshot()));
  viewport.addEventListener('scroll',schedule,{passive:true});
  const resize=new ResizeObserver(schedule);
  resize.observe(viewport);
  update(editor.snapshot());
  return ()=>{
    close();
    off();
    offChange();
    viewport.removeEventListener('scroll',schedule);
    resize.disconnect();
    cancelAnimationFrame(frame);
    pagination.onclick=input.onkeydown=input.onblur=null;
  };
}

// Listen to the page's shared color-theme.js, including changes while the
// tab is inactive. Keep the engine, document and undo session mounted.
function observeAppearance(update){
  const observer=new MutationObserver(update);
  observer.observe(document.documentElement,{attributeFilter:['class']});
  return ()=>observer.disconnect();
}
const mode=()=>document.documentElement.classList.contains('dark-mode')?'dark':'light';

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
  const [editor,attach]=React.useState(null);
  const ready=React.useCallback(ed=>{onReady(ed);attach(ed)},[onReady]);
  const colorMode=React.useSyncExternalStore(observeAppearance,mode);
  React.useEffect(()=>{
    if(article)return;
    const button=$('switch-mode');
    button.title=colorMode==='dark'?'切换到白天模式':'切换到黑夜模式';
    button.setAttribute('aria-label',button.title);
  },[article,colorMode]);
  const [rulers,setRulers]=React.useState(()=>article||$('rulers').getAttribute('aria-pressed')==='true');
  React.useEffect(()=>{
    const button=$('rulers');
    button.setAttribute('aria-pressed',String(rulers));
    button.onclick=()=>{
      button.setAttribute('aria-pressed',String(!rulers));
      setRulers(!rulers);
    };
    return ()=>{button.onclick=null};
  },[rulers,article]);
  return <DocxEditor {...props} colorMode={colorMode} rulers={rulers} zoomMode={article?'auto':paperFit}
    onReady={ready} toolbarChildren={editor&&<Ribbon ed={editor} {...ribbon}/>}
    renderFontNotice={article?undefined:notice=><FontNotice {...notice}/>}/>;
}
