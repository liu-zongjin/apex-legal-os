import React,{useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {linkedNotes} from './note-ranges.js';
import {reviewData} from './word-package.js';
import './review-links.css';

const base='stellaNotes',focus='stellaActiveNote';
const mark='.wr-note-mark[data-highlight-index]';

// Notes live outside the DOCX. Never insert spans or badges into editable
// paragraphs. The editor maps each range to lines, tables and paginated pages.
export function useReviewLinks(ed,article,hasComments,rail,inspect){
  const [data,set]=useState({notes:[],comments:[]}),[busy,wait]=useState(false),[error,warn]=useState('');
  const [active,activate]=useState(''),[revision,refresh]=useState(0);
  const request=useRef(0),open=rail==='批注';
  const reload=useCallback(async()=>{
    const ticket=++request.current;
    wait(true);warn('');
    try{
      const [notes,review]=await Promise.all([article?.notes?.()||[],
        hasComments||!article?reviewData(ed):{comments:[]}]);
      if(!Array.isArray(notes))throw Error('笔记加载失败，请刷新列表。');
      if(request.current===ticket)set({notes,comments:review.comments});
    }catch(err){
      if(request.current===ticket)warn(err.message||'未能加载笔记，请刷新列表。');
    }finally{if(request.current===ticket)wait(false)}
  },[ed,article,hasComments]);
  useEffect(()=>()=>{
    request.current++;
  },[reload]);
  useEffect(()=>{if(article)reload()},[reload,article]);
  useEffect(()=>{if(open)reload()},[reload,open]);
  const enabled=!!article||open;
  const any=enabled&&(data.notes.length||data.comments.length)>0;
  useEffect(()=>{
    if(!any)return;
    let timer;
    const off=ed.on('change',()=>{
      clearTimeout(timer);
      timer=setTimeout(()=>refresh(r=>r+1),180);
    });
    return ()=>{clearTimeout(timer);off?.()};
  },[ed,any]);
  const items=useMemo(()=>any?linkedNotes(ed,data.notes,data.comments):[],[ed,data,revision,any]);
  const ranges=useMemo(()=>items.flatMap(item=>item.ranges),[items]);
  const current=open?items.find(item=>item.key===active):null;
  useLayoutEffect(()=>{
    if(!ranges.length)return;
    ed.setHighlights(base,ranges,{className:'wr-note-mark',color:'var(--wr-note-color)',priority:1});
    return ()=>ed.clearHighlights(base);
  },[ed,ranges]);
  useLayoutEffect(()=>{
    if(!current?.ranges.length)return;
    ed.setHighlights(focus,current.ranges,{className:'wr-note-focus',color:'var(--wr-note-focus)',priority:2});
    document.querySelector('.wr-rail [data-active]')?.scrollIntoView({block:'nearest'});
    return ()=>ed.clearHighlights(focus);
  },[ed,current]);
  function reveal(key){
    activate(key);
    if(!open)inspect('批注');
    else if(active===key)document.querySelector('.wr-rail [data-active]')?.scrollIntoView({block:'nearest'});
  }
  function jump(item){
    if(!item.ranges.length)return;
    // Leave the edit caret intact on painted pages. Only ask the editor to
    // navigate when virtualization has not created the destination yet.
    const range=item.ranges[0];
    const text=ed.getParagraphText(range.blockId)?.text;
    const target=document.querySelector('.wr-note-mark[data-highlight-index="'+ranges.indexOf(range)+'"]');
    if(text?.slice(range.start,range.start+range.length)!==range.expectedText){
      warn('原文位置已变化，请重新定位。');refresh(r=>r+1);return;
    }
    if(target)target.scrollIntoView({block:'center',inline:'nearest'});
    else if(!ed.selectMatch(range).ok){warn('原文位置已变化，请重新定位。');return}
    activate(item.key);warn('');
  }
  useEffect(()=>{
    if(!ranges.length)return;
    const root=document.getElementById('mount');
    // The editor captures the pointer. On WebKit the click then targets
    // .docx-pages, even though the press was on a specific text run.
    let press;
    const down=e=>{
      press=e.button===0&&!e.shiftKey&&!e.altKey&&!e.ctrlKey&&!e.metaKey&&
        e.target.closest('.docx-page-content')&&!ed.getHeaderFooterState()?.editing
        ?{x:e.clientX,y:e.clientY}:null;
    };
    const click=e=>{
      const start=press;
      press=null;
      if(!start||e.detail!==1||Math.hypot(start.x-e.clientX,start.y-e.clientY)>4||
        !document.getSelection()?.isCollapsed)return;
      const hits=ed.getHighlightsAt(e.clientX,e.clientY).filter(h=>h.name===base);
      if(!hits.length)return;
      hits.sort((a,b)=>a.index-b.index);
      const index=hits.findIndex(h=>h.range.key===active);
      reveal(hits[(index+1)%hits.length].range.key);
    };
    // Ordinary text clicks must not open a panel over another tool or lose
    // a new comment draft. Badges remain explicit entry points.
    if(rail&&!open)return;
    root.addEventListener('pointerdown',down,true);
    root.addEventListener('click',click,true);
    return ()=>{
      root.removeEventListener('pointerdown',down,true);
      root.removeEventListener('click',click,true);
    };
  },[ed,ranges,rail,active]);
  return {...data,items,ranges,active:current?.key,reveal,jump,reload,busy,error};
}

// Place the numbers in the page margin, outside the text flow. Observe the
// engine's highlight layer so zoom, reflow and virtualized pages stay aligned.
export function NoteBadges({links}){
  const root=useRef();
  const viewport=document.querySelector('#mount .docx-editor__scroll-container');
  const {ranges,items,active,reveal}=links;
  const visible=items.filter(item=>item.ranges.length);
  useLayoutEffect(()=>{
    if(!root.current||!viewport)return;
    const surface=viewport.querySelector('.docx-paginated-surface');
    if(!surface)return;
    const buttons=new Map([...root.current.children].map(b=>[b.dataset.noteKey,b]));
    let frame;
    function place(){
      const marks=surface.querySelectorAll(mark);
      const area=viewport.getBoundingClientRect();
      const papers=[...surface.querySelectorAll('.docx-page')].map(p=>{
        const rect=p.getBoundingClientRect();
        const edge=p.querySelector('.docx-page-content')?.getBoundingClientRect().right??rect.right;
        return {rect,columns:Math.max(1,Math.min(3,Math.floor((rect.right-edge-10)/27)))};
      });
      const placed=new Map(),rows=[];
      let index=0;
      for(const m of marks){
        const key=ranges[+m.dataset.highlightIndex]?.key;
        if(!buttons.has(key)||placed.has(key))continue;
        const rect=m.getBoundingClientRect();
        if(!rect.width||!rect.height)continue;
        placed.set(key,true);
        rows.push({key,y:rect.top+rect.height/2});
      }
      // Adjacent or overlapping quotes share a row when the margin permits.
      // Keep the badges in reading order even if the engine paints in reverse.
      const groups=[];
      for(const row of rows.sort((a,b)=>a.y-b.y)){
        const {key,y}=row;
        while(index<papers.length&&papers[index].rect.bottom<y)index++;
        const page=papers[index],last=groups.at(-1);
        if(!page||y<page.rect.top){placed.delete(key);continue}
        const top=y-10;
        if(last?.page===page&&top<last.top+22&&last.keys.length<page.columns)last.keys.push(key);
        else groups.push({page,top:last?.page===page?Math.max(top,last.top+22):top,keys:[key]});
      }
      for(const {page,top,keys} of groups){
        const right=page.rect.right-area.left+viewport.scrollLeft-33;
        keys.sort((a,b)=>buttons.get(a).textContent-buttons.get(b).textContent);
        keys.forEach((key,i)=>placed.set(key,{
          x:right-(keys.length-1-i)*27,y:top-area.top+viewport.scrollTop
        }));
      }
      for(const [key,button] of buttons){
        const pos=placed.get(key);
        button.hidden=!pos;
        if(pos)button.style.transform='translate('+Math.round(pos.x)+'px,'+Math.round(pos.y)+'px)';
      }
    }
    const schedule=()=>{if(!frame)frame=requestAnimationFrame(()=>{frame=0;place()})};
    const observer=new MutationObserver(schedule);
    const overlay=surface.querySelector('.docx-text-highlight-overlay');
    observer.observe(overlay||surface,{childList:true,subtree:true,attributes:true,attributeFilter:['style']});
    if(overlay)observer.observe(surface,{childList:true,attributes:true,attributeFilter:['style']});
    const resize=new ResizeObserver(schedule);
    resize.observe(viewport);resize.observe(surface);
    place();
    return ()=>{observer.disconnect();resize.disconnect();cancelAnimationFrame(frame)};
  },[ranges,viewport]);
  if(!visible.length||!viewport)return null;
  return createPortal(<div className="wr-note-layer" ref={root} role="group" aria-label="正文批注位置">
    {visible.map(item=><button type="button" key={item.key} data-note-key={item.key}
      aria-pressed={active===item.key} aria-label={'查看批注 '+item.number}
      title={item.source.content.slice(0,120)} onMouseDown={e=>e.preventDefault()}
      onClick={()=>reveal(item.key)}>{item.number}</button>)}
  </div>,viewport);
}
