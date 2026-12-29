import React,{useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {caretAt} from '@docx-editor.dev/core/layout';
import {autoColumns,zoomDocument} from './article-zoom.js';
import {revisionDate} from './revision-options.jsx';
import {sameRevision} from './tracked-edits.js';
import './deletion-balloons.css';

// Use the same document positions as the editor. Splitting replacement
// pairs here affects presentation only. The decision still owns both parts.
export function deletionPages(ed){
  const pages=new Map();
  for(const change of ed.getReviewItems({pairReplacements:false})){
    if(change.kind!=='revision'||change.revisionKind!=='delete')continue;
    const i=change.pageIndex;
    if(!pages.has(i))pages.set(i,[]);
    pages.get(i).push(change);
  }
  return pages;
}

function anchor(layout,page,change,scale){
  const {box,contentBox}=page;
  const range=change.item.ranges[0];
  const options={preferredPageIndex:change.pageIndex};
  let caret;
  if(range?.partName==='/word/document.xml'){
    caret=caretAt(layout,range.start,options);
    if(caret?.pageIndex!==change.pageIndex)caret=caretAt(layout,range.end,options);
  }
  const precise=caret&&caret.pageIndex===change.pageIndex;
  const x=contentBox.x-box.x+(precise?caret.x:contentBox.width);
  const y=precise?contentBox.y-box.y+caret.y+caret.height:change.anchorY-box.y;
  return {change,x:x*scale,y:y*scale};
}

// Greedy placement followed by a backwards pass keeps neighbouring notes
// apart even if several changes share the last line of a page.
function arrange(points,heights,limit,gap){
  let top=gap;
  const positions=points.map(({y},i)=>{
    const start=Math.max(top,y-heights[i]/2);
    top=start+heights[i]+gap;
    return start;
  });
  for(let i=points.length-1;i>=0;i--){
    limit=positions[i]=Math.min(positions[i],limit-gap-heights[i]);
  }
  return positions;
}

export const BalloonPage=React.memo(function BalloonPage({layout,index,scale,width,changes,open,current,options}){
  const page=layout.pages[index];
  const edge=page.box.width*scale,height=page.box.height*scale;
  const points=React.useMemo(()=>changes.map(change=>anchor(layout,page,change,scale))
    .sort((a,b)=>a.y-b.y),[layout,page,changes,scale]);
  const selected=current?points.findIndex(({change})=>sameRevision(change.item.address,current)):-1;
  const lines=options?.lines!==false,author=options?.author!==false;
  const dated=!!(options?.date||options?.time);
  const root=useRef();
  const [batch,turn]=useState(0);
  const font=Math.max(10,Math.min(13,width/16));
  const rowHeight=font*1.4*(1+Number(author)+Number(dated));
  const dense=points.length*(rowHeight+5)>height;
  const gap=dense?4:5;
  // Extremely dense pages are browsed in groups. Never draw notes across
  // another sheet, and keep the full text reachable through the review pane.
  const rows=Math.max(1,Math.floor((height-42)/((dense?font*1.5:rowHeight)+gap)));
  const pages=open?Math.ceil(points.length/rows):1;
  // Navigation in the review pane must also reveal changes in a later
  // group, without preventing manual paging while the selection is stable.
  useLayoutEffect(()=>{
    if(selected>=0)turn(Math.floor(selected/rows));
  },[selected,rows,current]);
  const part=Math.min(batch,pages-1);
  const visible=open?points.slice(part*rows,(part+1)*rows):points;
  const limit=height-(pages>1?36:0);
  const cap=Math.min(font*8,Math.floor((limit-gap)/visible.length-gap));
  const currentIndex=selected-part*rows;
  const textLines=Math.max(1,Math.floor(cap/(font*1.4))-Number(author)-Number(dated));
  useLayoutEffect(()=>{
    const nodes=[...root.current.querySelectorAll('.wr-deletion-balloon')];
    const paths=root.current.querySelectorAll('.wr-deletion-leader');
    const heights=nodes.map(node=>node.offsetHeight);
    const positions=arrange(visible,heights,limit,gap);
    nodes.forEach((node,i)=>{
      node.style.top=positions[i]+'px';
      if(!lines)return;
      const {x,y}=visible[i],end=positions[i]+heights[i]/2;
      const bend=Math.max(x,edge-26);
      paths[i].setAttribute('d',
        'M'+x+' '+(y-5)+'v5H'+bend+'L'+edge+' '+end);
    });
  },[points,part,rows,limit,gap,edge,width,options]);
  function highlight(i,active){
    root.current.querySelectorAll('.wr-deletion-leader')[i]?.toggleAttribute('data-active',active);
  }
  return <div className="wr-deletion-page" ref={root} data-dense={dense||undefined} data-narrow={width<100||undefined}
    style={{width,height,left:edge,fontSize:font,'--deletion-cap':cap+'px','--deletion-lines':textLines}}>
    {lines&&<svg aria-hidden="true" className="wr-deletion-lines" width={edge} height={height}>
      {visible.map(({change},i)=><path className="wr-deletion-leader" data-current={i===currentIndex||undefined} key={change.key}/>)}
    </svg>}
    {visible.map(({change},i)=>{
      const stamp=dated&&revisionDate(change.date,options);
      // Only the sidebar and print output need the whole deletion. Avoid a
      // second large text node and a native tooltip containing a full chapter.
      const text=change.text||'非文字内容';
      const summary=open&&text.length>200?text.slice(0,200).replace(/[\uD800-\uDBFF]$/,'')+'…':text;
      return <button className="wr-deletion-balloon" key={change.key} type="button"
        aria-current={i===currentIndex||undefined}
        onPointerEnter={()=>highlight(i,true)} onPointerLeave={()=>highlight(i,false)}
        onFocus={()=>highlight(i,true)} onBlur={()=>highlight(i,false)}
        onMouseDown={e=>e.preventDefault()} onClick={()=>open?.(change)}
        aria-description={open?'点击查看完整修订并处理':undefined}>
        {(author||stamp)&&<strong>{author&&(change.author||'未知作者')}{stamp&&<time>{stamp}</time>}</strong>}
        <span>删除：{summary}</span>
      </button>;
    })}
    {pages>1&&<div className="wr-deletion-nav">
      <button type="button" aria-label="上一组删除修订" disabled={!part} onClick={()=>turn(part-1)}>‹</button>
      <span>{part+1} / {pages}</span>
      <button type="button" aria-label="下一组删除修订" disabled={part+1===pages} onClick={()=>turn(part+1)}>›</button>
    </div>}
  </div>;
});

// Portal into the zoomable surface, outside contenteditable. Never scan the
// package during typing or mount another copy of every offscreen revision.
export function DeletionBalloons({ed,columns,open,options,current}){
  const viewport=document.querySelector('#mount .docx-editor__scroll-container');
  const surface=viewport?.querySelector('.docx-paginated-surface');
  const [sheets,set]=useState([]);
  const action=useRef(open);
  action.current=open;
  const pick=React.useCallback(change=>action.current(change),[]);
  useLayoutEffect(()=>{
    if(!surface)return;
    const paper=surface.querySelector('.docx-pages');
    let frame,previous,revision,items;
    function place(){
      frame=0;
      if(!surface.isConnected||!viewport.clientWidth)return;
      // The review counter includes caret movements. Only document edits
      // and newly published geometry can change the text and anchors here.
      const layout=ed.surface.publishedLayout(),version=ed.getDocumentHandle().revision;
      if(version!==revision||layout!==previous){
        items=deletionPages(ed);
        items.delete(null);
        revision=version;
        previous=layout;
      }
      const grid=layout.stellaGrid;
      viewport.toggleAttribute('data-deletion-margin',!!items.size&&!grid);
      if(grid&&grid.reviewWidth!==(items.size?156:0)){
        ed.surface.setPageColumns(grid.columns,items.size?156:0);
        if(autoColumns(ed))zoomDocument(ed,grid.columns===2?'multiple':'three');
        return schedule();
      }
      if(!items.size)return set(old=>old.length?[]:old);
      const scale=ed.getRenderScale();
      const width=grid?grid.reviewWidth*scale:parseFloat(getComputedStyle(viewport).paddingRight);
      const visible=[];
      const top=viewport.scrollTop-surface.offsetTop;
      const bottom=top+viewport.clientHeight;
      for(const sheet of paper.querySelectorAll('.docx-page[data-materialized=true]')){
        const index=Number(sheet.dataset.pageIndex);
        if(!items.has(index)||!layout.pages[index])continue;
        if(sheet.offsetTop>bottom+120||sheet.offsetTop+sheet.offsetHeight<top-120)continue;
        visible.push({layout,index,scale,width,changes:items.get(index),
          left:sheet.offsetLeft,top:sheet.offsetTop});
      }
      set(old=>old.length===visible.length&&visible.every((sheet,i)=>
        sheet.layout===old[i].layout&&sheet.index===old[i].index&&sheet.scale===old[i].scale&&
        sheet.changes===old[i].changes&&sheet.width===old[i].width&&sheet.left===old[i].left&&
        sheet.top===old[i].top)?old:visible);
    }
    function schedule(){if(!frame)frame=requestAnimationFrame(place)}
    function check(){
      if(ed.getDocumentHandle().revision!==revision||ed.surface.publishedLayout()!==previous)schedule();
    }
    const off=ed.on('selectionChange',check),change=ed.on('change',schedule);
    const resize=new ResizeObserver(schedule);
    resize.observe(surface);resize.observe(viewport);
    viewport.addEventListener('scroll',schedule,{passive:true});
    // Virtualization can replace an entire sheet with a pre-populated node.
    // Do not observe text mutations or changes to the balloon layer itself.
    const observer=new MutationObserver(schedule);
    observer.observe(paper,{childList:true});
    const mounted=new MutationObserver(schedule);
    mounted.observe(paper,{attributes:true,attributeFilter:['data-materialized'],subtree:true});
    place();
    return ()=>{
      off();change();observer.disconnect();mounted.disconnect();resize.disconnect();cancelAnimationFrame(frame);
      viewport.removeEventListener('scroll',schedule);
      viewport.removeAttribute('data-deletion-margin');
    };
  },[ed,columns,surface]);
  useLayoutEffect(()=>()=>{
    const grid=ed.surface.publishedLayout().stellaGrid;
    if(grid?.reviewWidth&&surface?.isConnected){
      ed.surface.setPageColumns(grid.columns,0);
      if(autoColumns(ed))zoomDocument(ed,grid.columns===2?'multiple':'three');
    }
  },[ed,surface]);
  if(!sheets.length||!surface)return null;
  return createPortal(<div className="wr-deletion-layer" role="group" aria-label="删除修订">
    {sheets.map(({left,top,...sheet})=><div key={sheet.index} style={{position:'absolute',left,top}}>
      <BalloonPage {...sheet} open={pick} current={current} options={options}/>
    </div>)}
  </div>,surface);
}
