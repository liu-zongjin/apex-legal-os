/* Read a single, revision-bound original. No HTML from the file enters the page.
   Use the same windowed scroller as the case list for long PDF previews. */
(() => {
  'use strict';
  function open(host,{url,body,name,initialPage=1}) {
    const session=new AbortController();
    const {signal}=session;
    host.innerHTML=`<div class="org-pages" tabindex="0" aria-label="文件内容"><div class="org-loading" role="status">正在读取原件…</div></div>
      <div class="org-reader-tools" hidden>
        <span></span>
        <button type="button" aria-label="缩小">−</button>
        <button type="button" aria-label="恢复默认大小">100%</button>
        <button type="button" aria-label="放大">＋</button>
      </div>`;
    const pages=host.firstElementChild, tools=host.lastElementChild;
    const [status,minus,reset,plus]=tools.children;
    let token='', total=1, zoom=100, textOnly=false, ratio=1, height=0, width=0;
    let list, resize, frame, inFlight=0;
    const cache=new Map(), loading=new Set();
    const active=()=>!signal.aborted&&host.isConnected;
    function clear() {
      session.abort();
      resize?.disconnect();
      cancelAnimationFrame(frame);
      list?.destroy();
      cache.forEach(value=>URL.revokeObjectURL(value));
      cache.clear();
      host.replaceChildren();
    }
    function error(el,detail,retry) {
      const box=document.createElement('div'), button=document.createElement('button');
      box.className='org-loading';
      box.textContent=detail||'无法预览这份文件。';
      button.type='button';
      button.textContent='重新加载';
      button.onclick=retry;
      box.append(button);
      el.replaceChildren(box);
    }
    async function fetchPage(page, reuse=true) {
      const request={...body,page};
      if(token&&reuse) request.preview_id=token;
      const response=await fetch(url,{method:'POST',body:JSON.stringify(request),headers:{'Content-Type':'application/json'},signal,cache:'no-store'});
      if(!response.ok) {
        if(request.preview_id&&response.status===410) return fetchPage(page,false);
        const result=await response.json().catch(()=>({}));
        throw new Error(typeof result.detail==='string'?result.detail:'无法预览，请稍后重试。');
      }
      const type=response.headers.get('Content-Type')?.split(';')[0];
      if(type==='text/plain'&&page===1) return {text:await response.text()};
      if(!/^image\/(png|jpeg|gif|webp)$/.test(type)) throw new Error('暂不支持预览此文件。');
      const blob=await response.blob();
      if(!active()) return;
      token=response.headers.get('X-Preview-Id')||token;
      const image=new Image();
      image.src=URL.createObjectURL(blob);
      try {
        await image.decode();
        if(!active()) return;
        cache.set(page,image.src);
        return {ratio:image.naturalHeight/image.naturalWidth,total:Number(response.headers.get('X-Preview-Pages'))||1};
      } finally {
        if(!cache.has(page)) URL.revokeObjectURL(image.src);
      }
    }
    function schedule() {
      if(active()&&!frame) frame=requestAnimationFrame(paint);
    }
    function paint() {
      frame=0;
      if(!active()||!height||!pages.clientHeight) return;
      const start=Math.max(1,Math.floor(pages.scrollTop/height)+1);
      const end=Math.min(total,Math.ceil((pages.scrollTop+pages.clientHeight)/height));
      status.textContent=total>1?'第 '+start+' / '+total+' 页':'本机预览';
      for(const [page,src] of cache) {
        if(page<start-1||page>end+1) {
          URL.revokeObjectURL(src);
          cache.delete(page);
          pages.querySelector('[data-paper="'+page+'"] img')?.remove();
        }
      }
      for(let page=start;page<=Math.min(end+1,total);page++) {
        const paper=pages.querySelector('[data-paper="'+page+'"]');
        if(!paper||paper.childElementCount||loading.has(page)) continue;
        if(cache.has(page)) {
          const image=new Image();
          image.alt=name+' · 第 '+page+' 页';
          image.src=cache.get(page);
          paper.append(image);
        } else if(inFlight<2) {
          inFlight++;
          loading.add(page);
          fetchPage(page).catch(err=>{
            if(active()&&paper.isConnected) error(paper,err.message,()=>{paper.replaceChildren();schedule();});
          }).finally(()=>{inFlight--;loading.delete(page);schedule();});
        }
      }
    }
    function layout() {
      if(!active()||!pages.clientWidth) return;
      const nextWidth=Math.round((pages.clientWidth-24)*zoom/100);
      if(width===nextWidth) return;
      const position=height?pages.scrollTop/height:Math.min(total,Math.max(1,initialPage))-1;
      width=nextWidth;
      height=Math.max(110,Math.round(width*ratio)+14);
      pages.style.setProperty('--org-paper-width',width+'px');
      list=StellaFileScroll.attach(pages,{
        height,focus:'button',
        row:(_,i)=>'<div class="org-paper" data-paper="'+(i+1)+'" aria-label="第 '+(i+1)+' 页"></div>',
        after:schedule
      });
      list.render({length:total},{top:Math.round(position*height)});
      schedule();
    }
    function setZoom(value) {
      zoom=Math.max(75,Math.min(250,value));
      minus.disabled=zoom<=75;
      plus.disabled=zoom>=250;
      reset.textContent=zoom+'%';
      if(textOnly) pages.querySelector('pre').style.fontSize=(zoom*0.15)+'px';
      else layout();
    }
    minus.onclick=()=>setZoom(zoom-25);
    plus.onclick=()=>setZoom(zoom+25);
    reset.onclick=()=>setZoom(100);
    async function begin() {
      pages.textContent='正在读取原件…';
      try {
        const result=await fetchPage(initialPage);
        if(!active()) return;
        pages.replaceChildren();
        tools.hidden=false;
        if(result.text!==undefined) {
          textOnly=true;
          const pre=document.createElement('pre');
          pre.textContent=result.text;
          pages.append(pre);
          status.textContent='文字预览';
          return;
        }
        total=result.total;
        ratio=result.ratio;
        resize=new ResizeObserver(()=>{layout();schedule();});
        resize.observe(pages);
        pages.addEventListener('scroll',schedule,{passive:true,signal});
        layout();
      } catch(err) {
        if(active()) error(pages,err.message,begin);
      }
    }
    begin();
    return clear;
  }
  window.StellaOrganizerReader={open};
})();
