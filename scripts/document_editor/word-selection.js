// The editable DOM spans the whole paper. WebKit paints the unused end of
// intermediate blocks when a drag crosses a paragraph. Keep the native Range
// for editing, accessibility and copying, but paint its visible lines ourselves.
export function selectionLayer(mount){
  const layer=document.createElement('div');
  layer.className='word-selection';
  layer.setAttribute('aria-hidden','true');
  mount.parentElement.append(layer);
  const clear=()=>{
    if(!mount.hasAttribute('data-text-selection'))return;
    mount.removeAttribute('data-text-selection');
    layer.replaceChildren();
  };
  function paint(){
    const selection=document.getSelection();
    if(!selection?.rangeCount||selection.isCollapsed||!mount.contains(selection.anchorNode)||
       !mount.contains(selection.focusNode)||mount.closest('[inert]'))return clear();
    const range=selection.getRangeAt(0);
    const start=range.startContainer,end=range.endContainer;
    const first=start.parentElement?.closest('.docx-line'),last=end.parentElement?.closest('.docx-line');
    const viewport=mount.querySelector('.docx-editor__scroll-container');
    if(!first||!last||!viewport||!first.closest('.docx-page-content')||
       !last.closest('.docx-page-content')||first.closest('td,th')!==last.closest('td,th'))return clear();
    const clip=viewport.getBoundingClientRect();
    const rects=[];
    for(const content of viewport.querySelectorAll('.docx-page-content')){
      const page=content.getBoundingClientRect();
      if(page.bottom<clip.top||page.top>clip.bottom||!range.intersectsNode(content))continue;
      let prev=null;
      for(const line of content.querySelectorAll('.docx-line')){
        if(!range.intersectsNode(line))continue;
        const box=line.getBoundingClientRect();
        if(box.bottom<clip.top-50||box.top>clip.bottom)continue;
        const part=document.createRange();
        part.selectNodeContents(line);
        if(line===first)part.setStart(start,range.startOffset);
        if(line===last)part.setEnd(end,range.endOffset);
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
    const fragments=document.createDocumentFragment();
    for(const r of rects){
      const el=document.createElement('i');
      const x=Math.round(r.left),y=Math.round(r.top);
      el.style.cssText='left:'+x+'px;top:'+y+'px;width:'+(Math.round(r.right)-x)+'px;height:'+(Math.round(r.bottom)-y)+'px';
      fragments.append(el);
    }
    layer.style.clipPath='inset('+clip.top+'px '+(innerWidth-clip.right)+'px '+(innerHeight-clip.bottom)+'px '+clip.left+'px)';
    layer.replaceChildren(fragments);
    mount.toggleAttribute('data-text-selection',true);
  }
  return {paint,remove(){clear();layer.remove()}};
}
