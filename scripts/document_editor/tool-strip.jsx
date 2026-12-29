import React,{useLayoutEffect,useRef,useState} from 'react';

const strip='.wr-tabs,.wr-panel,.wr-scroll,.docx-toolbar';
const popups='dialog[open],.wh-menu,.stella-size-menu,.docx-toolbar [aria-expanded=true],.docx-editor [role=menu],.docx-editor [role=dialog]';

// A peek never replaces the pinned category. Listen for dismissal only
// while it is visible, including menus portalled to the frame's body.
export function useRibbonPreview(folded,dialog){
  const [preview,set]=useState('');
  const dwell=useRef();
  const cancel=()=>clearTimeout(dwell.current);
  function enter(e,title){
    if(!folded||dialog||e.pointerType!=='mouse'||e.buttons!==0)return;
    const target=e.currentTarget;
    cancel();
    dwell.current=setTimeout(()=>{
      if(target.matches(':hover')&&!document.querySelector(popups))set(title);
    },110);
  }
  useLayoutEffect(()=>{
    if(!folded)set('');
    return cancel;
  },[folded,dialog]);
  useLayoutEffect(()=>{
    if(!folded||!preview||dialog)return;
    const controller=new AbortController();
    const opt={capture:true,signal:controller.signal};
    let leave;
    const dismiss=()=>set('');
    function check(){
      clearTimeout(leave);
      leave=setTimeout(()=>{
        if(document.querySelector(popups)||document.querySelector(':is('+strip+'):hover'))return;
        const focus=document.activeElement;
        if(focus.closest(strip)&&focus.matches('input,select,textarea,:focus-visible'))return;
        dismiss();
      },180);
    }
    function outside(e){
      if(e.target.closest(strip))return;
      check();
    }
    // The short grace period also bridges the gap below a menu button.
    document.addEventListener('pointerout',e=>{
      if(e.target.closest(strip)&&!e.relatedTarget?.closest?.(strip))check();
    },opt);
    document.addEventListener('pointerup',outside,opt);
    document.addEventListener('focusout',check,opt);
    document.addEventListener('keyup',check,opt);
    window.addEventListener('blur',dismiss,{signal:controller.signal});
    check();
    return ()=>{clearTimeout(leave);controller.abort()};
  },[folded,preview,dialog]);
  return {preview:folded?preview:'',enter,cancel,dismiss:()=>set('')};
}

// Keep the ribbon horizontally scrollable by trackpad. Expose the same
// commands to mouse users when even the compact groups cannot fit.
export function ToolStrip({tab,children,keepSelection}){
  const panel=useRef();
  const [edges,show]=useState(0);
  useLayoutEffect(()=>{
    const el=panel.current;
    el.scrollLeft=0;
    function update(){
      const max=el.scrollWidth-el.clientWidth;
      show((el.scrollLeft>1?1:0)|(max-el.scrollLeft>1?2:0));
    }
    const observer=new ResizeObserver(update);
    observer.observe(el);
    for(const group of el.children)observer.observe(group);
    el.addEventListener('scroll',update,{passive:true});
    update();
    return ()=>{observer.disconnect();el.removeEventListener('scroll',update)};
  },[tab]);
  function revealControl(e){
    // A partly visible button can still sit under an arrow. Let scroll-padding
    // clear the overlay, but leave focus inside portalled menus alone.
    if(edges&&e.currentTarget.contains(e.target)&&e.target.matches(':focus-visible')){
      e.target.scrollIntoView({block:'nearest',inline:'nearest'});
    }
  }
  function arrow(right){
    const label=right?'显示右侧工具':'显示左侧工具';
    return <button type="button" className={'wr-scroll '+(right?'wr-forward':'wr-backward')}
      onMouseDown={e=>e.preventDefault()} aria-label={label} title={label}
      onClick={()=>{
        const el=panel.current;
        el.scrollBy({left:(right?1:-1)*Math.max(80,el.clientWidth-96),
          behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
      }}>
      <svg aria-hidden="true" width="14" height="14" viewBox="0 0 16 16">
        <path d={right?'M6 3l5 5-5 5':'M10 3 5 8l5 5'} fill="none" stroke="currentColor" strokeWidth="1.6"/>
      </svg>
    </button>;
  }
  return <>
    <div className="wr-panel" role="group" aria-label={tab+'功能'} ref={panel} onMouseDown={keepSelection} onFocus={revealControl}>
      {children}
    </div>
    {!!(edges&1)&&arrow(false)}
    {!!(edges&2)&&arrow(true)}
  </>;
}
