// Moving the caret or selecting another picture does not change the revision.
// After an asynchronous read, never paste into the newly selected content.
export function trackInsertion(ed){
  const handle=ed.getDocumentHandle(),range=ed.getSelectionRange();
  const image=ed.snapshot().image?.id;
  return ()=>{
    const now=ed.getDocumentHandle(),current=ed.getSelectionRange();
    if(handle.loadId!==now.loadId||handle.revision!==now.revision||image!==ed.snapshot().image?.id)return false;
    if(!range||!current)return !!image&&range===current;
    return JSON.stringify(range.scope)===JSON.stringify(current.scope)&&
      ['anchor','head'].every(k=>range[k].blockId===current[k].blockId&&range[k].offset===current[k].offset);
  };
}

// Each editor runs in its own frame. The formatting palette only needs the
// final range. Keep drawing the selection while the pointer is moving.
const dragObservers=new WeakMap();
export function observeSelectionDrag(doc,notify){
  dragObservers.set(doc,notify);
  return ()=>dragObservers.delete(doc);
}

// An iframe can miss pointerup when the mouse is released outside the
// window. End through the engine's normal cancellation path so it also
// stops its edge-scroll animation, without invoking click-only commands.
export function bindSelectionDrag(pages,press,move,finish,resetClicks){
  const doc=pages.ownerDocument,{pointerId,pointerType,clientX,clientY}=press;
  const events=new AbortController(),options={signal:events.signal};
  let moved=false;
  function settle(event){
    if(event.pointerId!==pointerId)return;
    if(moved||event.type!=='pointerup')resetClicks();
    finish(event);
  }
  const cancel=()=>settle({type:'pointercancel',pointerId});
  doc.addEventListener('pointermove',event=>{
    if(event.pointerId!==pointerId)return;
    if(pointerType==='mouse'&&!(event.buttons&1))return cancel();
    // Match the engine's four-pixel click tolerance. Starting another
    // drag at the same character must not select a whole word/paragraph.
    moved ||= Math.abs(event.clientX-clientX)>4||Math.abs(event.clientY-clientY)>4;
    move(event);
  },options);
  doc.addEventListener('pointerup',settle,options);
  doc.addEventListener('pointercancel',settle,options);
  pages.addEventListener('lostpointercapture',event=>{
    if(event.target===pages&&event.pointerId===pointerId)cancel();
  },options);
  doc.defaultView.addEventListener('blur',cancel,options);
  doc.addEventListener('visibilitychange',()=>{if(doc.hidden)cancel()},options);
  dragObservers.get(doc)?.(true);
  return ()=>{
    events.abort();
    dragObservers.get(doc)?.(false);
  };
}

// The editable DOM spans the whole paper. WebKit paints the unused end of
// intermediate blocks when a drag crosses a paragraph. Keep the native Range
// for editing, accessibility and copying, but paint its visible lines ourselves.
export function selectionLayer(mount){
  const layer=document.createElement('div');
  layer.className='word-selection';
  layer.setAttribute('aria-hidden','true');
  mount.parentElement.append(layer);
  const lineOf=node=>(node.nodeType===Node.ELEMENT_NODE?node:node.parentElement)?.closest('.docx-line');
  let previous=[];
  const clear=()=>{
    if(!mount.hasAttribute('data-text-selection'))return;
    mount.removeAttribute('data-text-selection');
    layer.replaceChildren();
    previous=[];
  };
  function paint(){
    const selection=document.getSelection();
    if(!selection?.rangeCount||selection.isCollapsed||!mount.contains(selection.anchorNode)||
       !mount.contains(selection.focusNode)||mount.closest('[inert]'))return clear();
    const range=selection.getRangeAt(0);
    const start=range.startContainer,end=range.endContainer;
    const first=lineOf(start),last=lineOf(end);
    const firstPage=first?.closest('.docx-page-content'),lastPage=last?.closest('.docx-page-content');
    const viewport=mount.querySelector('.docx-editor__scroll-container');
    if(!firstPage||!lastPage||!viewport||first.closest('td,th')!==last.closest('td,th'))return clear();
    const clip=viewport.getBoundingClientRect();
    const rects=[];
    // A short drag need not measure any unrelated pages. Keep the one native
    // range untouched and reuse a scratch range only across line boundaries.
    const pages=firstPage===lastPage?[firstPage]:viewport.querySelectorAll('.docx-page-content');
    const part=first===last?range:document.createRange();
    for(const content of pages){
      if(firstPage!==lastPage){
        const page=content.getBoundingClientRect();
        if(page.bottom<clip.top||page.top>clip.bottom||!range.intersectsNode(content))continue;
      }
      let prev=null;
      const lines=first===last?[first]:content.querySelectorAll('.docx-line');
      for(const line of lines){
        if(first!==last&&!range.intersectsNode(line))continue;
        const box=line.getBoundingClientRect();
        if(box.bottom<clip.top-50||box.top>clip.bottom)continue;
        if(first!==last){
          part.selectNodeContents(line);
          if(line===first)part.setStart(start,range.startOffset);
          if(line===last)part.setEnd(end,range.endOffset);
        }
        if(part.collapsed)continue;
        // A range limited to line contents excludes full-width block wrappers.
        let left=Infinity,right=-Infinity;
        for(const r of part.getClientRects()){
          if(!r.height||!r.width)continue;
          left=Math.min(left,r.left);
          right=Math.max(right,r.right);
        }
        if(left>=right)continue;
        if(line!==last&&!line.nextElementSibling)right+=Math.min(7,box.height*.19);
        if(prev&&box.top>prev.top&&box.top-prev.bottom<box.height*.8&&
           left<prev.right&&prev.left<right)prev.bottom=box.top;
        prev={left,right,top:box.top,bottom:box.bottom};
        rects.push(prev);
      }
    }
    if(!rects.length)return clear();
    // Extending a selection usually changes only the last strip. Replacing
    // every node on each pointer move/scroll forces the whole layer to paint.
    const styles=rects.map(r=>{
      const x=Math.round(r.left),y=Math.round(r.top);
      return 'left:'+x+'px;top:'+y+'px;width:'+(Math.round(r.right)-x)+'px;height:'+(Math.round(r.bottom)-y)+'px';
    });
    styles.forEach((css,i)=>{
      if(css===previous[i])return;
      const el=layer.children[i]||layer.appendChild(document.createElement('i'));
      el.style.cssText=css;
    });
    while(layer.childElementCount>styles.length)layer.lastElementChild.remove();
    previous=styles;
    layer.style.clipPath='inset('+clip.top+'px '+(innerWidth-clip.right)+'px '+(innerHeight-clip.bottom)+'px '+clip.left+'px)';
    mount.toggleAttribute('data-text-selection',true);
  }
  return {paint,clear,remove(){clear();layer.remove()}};
}
