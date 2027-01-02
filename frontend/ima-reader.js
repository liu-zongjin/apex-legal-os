// One scrolling surface per open original. The host owns book access, citations and OCR.
window.StellaImaReader = function createImaReader(viewport, host) {
  const paper=viewport.querySelector('#ima-paper');
  const radius=3, slots=new Map();
  let active,total,ratio,width,step,first,last,center,lastTop=0,direction=0;
  let queued,fetching,frame,gesture,paint,wheelEnd,pan;

  function forget(slot) {
    slot.img?.removeAttribute('src');
    slot.box.remove();
    slots.delete(slot.page);
  }
  function clear() {
    clearTimeout(queued);queued=null;
    cancelAnimationFrame(frame);
    endGesture();
    fetching?.abort();
    fetching=active=center=pan=null;
    for(const slot of slots.values()) forget(slot);
    paper.style.height='0';
    lastTop=direction=0;
  }
  function create(page) {
    const box=document.createElement('div');
    box.className='ima-leaf';
    box.dataset.pdfPage=page;
    const marks=document.createElement('div');
    marks.className='ima-highlights';
    marks.setAttribute('aria-hidden','true');
    const message=document.createElement('div');
    message.className='ima-page-wait';
    message.textContent='正在打开 PDF 第 '+page+' 页…';
    box.append(message,marks);
    paper.append(box);
    const slot={page,box,marks,message};
    slots.set(page,slot);
    return slot;
  }
  function populate(slot,entry) {
    Object.assign(slot,entry);
    slot.message.replaceWith(slot.img);
    slot.ratio=slot.img.naturalHeight/slot.img.naturalWidth;
  }

  // Reserve the rest of the document without creating a node per page. The
  // cap keeps unusually long books inside WebKit's layout coordinate range.
  function layout(page) {
    first=Math.max(1,page-radius);
    last=Math.min(total,page+radius);
    for(const slot of slots.values()) if(slot.page<first || slot.page>last) forget(slot);
    width=paper.getBoundingClientRect().width;
    const gap=parseFloat(getComputedStyle(paper).rowGap);
    step=width*ratio+gap;
    let top=Math.min(8000000,(first-1)*step);
    for(let n=first;n<=last;n++) {
      const slot=slots.get(n)||create(n);
      slot.top=top;
      slot.height=width*(slot.ratio||ratio);
      slot.box.style.top=top+'px';
      slot.box.style.height=slot.height+'px';
      top+=slot.height+gap;
    }
    paper.style.height=(top-gap+Math.min(8000000,(total-last)*step))+'px';
  }
  function locate(y) {
    const begin=slots.get(first);
    if(y<begin.top) {
      const delta=Math.floor((y-begin.top)/step);
      return {page:Math.max(1,first+delta),top:begin.top+delta*step,height:width*ratio};
    }
    for(let n=first;n<=last;n++) {
      const slot=slots.get(n);
      if(y<slot.top+slot.height) return slot;
      if(n<last && y<slots.get(n+1).top) return slots.get(n+1);
    }
    const end=slots.get(last);
    if(last===total) return end;
    const delta=Math.max(0,Math.floor((y-end.top-end.height)/step));
    return {page:Math.min(total,last+1+delta),top:end.top+end.height+delta*step,height:width*ratio};
  }

  // A paper coordinate, independent of scrolling, toolbar height, and page count.
  function point(fx=.5,fy=.5) {
    const box=viewport.getBoundingClientRect(),rect=paper.getBoundingClientRect();
    const x=box.left+viewport.clientWidth*fx-rect.left,y=box.top+viewport.clientHeight*fy-rect.top;
    const slot=locate(y);
    return {page:slot.page,x:x/width,y:(y-slot.top)/slot.height,fx,fy};
  }
  function align(pin) {
    const slot=slots.get(pin.page);
    if(!slot || !viewport.clientWidth) return;
    const box=viewport.getBoundingClientRect(),rect=paper.getBoundingClientRect();
    const dx=rect.left+width*pin.x-box.left-viewport.clientWidth*pin.fx;
    const dy=rect.top+slot.top+slot.height*pin.y-box.top-viewport.clientHeight*pin.fy;
    // Even writing back the same offset can stop momentum scrolling in WebKit.
    if(Math.abs(dx)>.5) viewport.scrollLeft+=dx;
    if(Math.abs(dy)>.5) viewport.scrollTop+=dy;
    lastTop=viewport.scrollTop;
    center=point();
  }
  function reveal() {
    if(!active || !width || !viewport.clientHeight) return;
    const hit=active.marks.firstElementChild;
    const padding=parseFloat(getComputedStyle(viewport).paddingTop);
    // Keep a citation at the very bottom of a sheet on its own page.
    const remainder=active.height-viewport.clientHeight+2*padding;
    const top=remainder<0 ? remainder/2 :
      Math.min(remainder,hit?Math.max(0,hit.offsetTop-viewport.clientHeight*.32):0);
    align({page:active.page,x:hit?(hit.offsetLeft+hit.offsetWidth/2)/width:0,
      y:top/active.height,fx:hit ? .5 : 0,fy:padding/viewport.clientHeight});
  }
  function select(slot) {
    active?.box.removeAttribute('id');
    active?.marks.removeAttribute('id');
    active=slot;
    slot.box.id='ima-sheet';
    slot.marks.id='ima-marks';
    host.change(slot);
  }
  function show(entry) {
    clear();
    total=entry.data.total;
    ratio=entry.img.naturalHeight/entry.img.naturalWidth;
    const slot=create(entry.data.page);
    populate(slot,entry);
    layout(slot.page);
    select(slot);
  }
  function resize(percent,pin=center) {
    paper.style.width=percent+'%';
    if(!active) return;
    if(!viewport.clientWidth) {center=pin;return;}
    layout(active.page);
    if(pin) align(pin);
    else reveal();
    schedule();
  }

  // Never queue a book's worth of work on a scrollbar fling. Re-evaluate
  // visibility after every decode, drawing only from the authorised page API.
  function schedule() {
    if(active && !active.failed && !queued && !fetching && !gesture && host.ready()) queued=setTimeout(fill,70);
  }
  async function fill() {
    queued=null;
    if(!active || fetching || gesture || !host.ready()) return;
    const y=viewport.getBoundingClientRect().top-paper.getBoundingClientRect().top;
    const height=viewport.clientHeight,lead=host.prefetch()?height*.55:0;
    const slot=[...slots.values()].filter(s=>!s.img && !s.failed &&
      s.top+s.height>y+(direction<0?-lead:1) && s.top<y+height+(direction>0?lead:-1))
      .sort((a,b)=>Math.abs(a.page-active.page)-Math.abs(b.page-active.page))[0];
    if(!slot) return;
    const controller=fetching=new AbortController();
    try {
      const entry=await host.load(slot.page,controller.signal);
      if(controller.signal.aborted || slots.get(slot.page)!==slot) return;
      if(entry.data.page!==slot.page || entry.data.total!==total) {
        throw Object.assign(new Error('原件页序发生变化，请重新打开原文。'),{code:'changed'});
      }
      const anchor=gesture?.pin || (viewport.clientWidth ? point() : center);
      populate(slot,entry);
      if(viewport.clientWidth) {
        layout(active.page);
        if(anchor) align(anchor);
      }
      if(slot===active) host.change(slot);
    } catch(error) {
      if(controller.signal.aborted || host.reject(error) || slots.get(slot.page)!==slot) return;
      slot.failed=true;
      const retry=document.createElement('button');
      retry.textContent='重新读取';
      retry.onclick=()=>{
        slot.failed=false;
        slot.message.textContent='正在打开 PDF 第 '+slot.page+' 页…';
        if(slot===active) host.change(slot);
        schedule();
      };
      slot.message.replaceChildren('第 '+slot.page+' 页 · '+(error.message||'读取失败'),retry);
      if(slot===active) host.change(slot);
    } finally {
      if(fetching===controller) {fetching=null;schedule();}
    }
  }
  function sync() {
    if(!active || !viewport.clientWidth || gesture || !host.ready() || !width) return;
    const diff=viewport.scrollTop-lastTop;
    if(Math.abs(diff)>viewport.clientHeight*.5) {clearTimeout(queued);queued=null;}
    if(Math.abs(diff)>1) direction=Math.sign(diff);
    lastTop=viewport.scrollTop;
    center=point();
    const end=viewport.scrollHeight-viewport.clientHeight;
    const page=end<=1 ? active.page : lastTop<=1 ? 1 : lastTop>=end-1 ? total : center.page;
    if(active.page!==page) {
      layout(page);
      align(center);
      select(slots.get(page));
    }
    schedule();
  }
  viewport.addEventListener('scroll',()=>{
    cancelAnimationFrame(frame);
    frame=requestAnimationFrame(sync);
  },{passive:true});
  new ResizeObserver(()=>{
    if(!active || !viewport.clientWidth) return;
    if(gesture) applyScale();
    else host.refit();
    schedule();
  }).observe(viewport);

  function endGesture() {
    clearTimeout(wheelEnd);
    cancelAnimationFrame(paint);
    gesture=null;
  }
  function begin(kind,x,y,span) {
    const rect=viewport.getBoundingClientRect();
    const positioned=x>=rect.left && x<rect.right && y>=rect.top && y<rect.bottom;
    const fx=positioned?(x-rect.left)/viewport.clientWidth:.5;
    const fy=positioned?(y-rect.top)/viewport.clientHeight:.5;
    const base=host.scale();
    gesture={kind,base,value:base,pin:point(fx,fy),span};
  }
  function applyScale() {
    if(gesture && active) host.zoom(gesture.value,gesture.pin);
  }
  function scale(value) {
    if(!Number.isFinite(value) || value<=0) return;
    gesture.value=host.clamp(value);
    cancelAnimationFrame(paint);
    paint=requestAnimationFrame(applyScale);
  }
  function finish() {
    if(!gesture) return;
    applyScale();
    endGesture();
    sync();
  }
  // WKWebView sends cumulative magnification. Chromium sends incremental
  // ctrl-wheel deltas. Do not consume ordinary vertical or horizontal scrolling.
  const options={passive:false};
  viewport.addEventListener('wheel',e=>{
    if(!active) return;
    if(!e.ctrlKey && !e.metaKey) {
      if(gesture?.kind==='wheel') finish();
      return;
    }
    e.preventDefault();
    if(!host.ready() || (gesture && gesture.kind!=='wheel')) return;
    if(!gesture) begin('wheel',e.clientX,e.clientY);
    const unit=e.deltaMode===1?16:e.deltaMode===2?viewport.clientHeight:1;
    scale(gesture.value*Math.exp(-Math.max(-60,Math.min(60,e.deltaY*unit))/160));
    clearTimeout(wheelEnd);
    wheelEnd=setTimeout(finish,130);
  },options);
  viewport.addEventListener('gesturestart',e=>{
    if(!active || !host.ready()) return;
    e.preventDefault();
    if(gesture?.kind==='touch') return;
    endGesture();
    begin('pinch',e.clientX,e.clientY);
  },options);
  for(const type of ['gesturechange','gestureend','gesturecancel']) {
    document.addEventListener(type,e=>{
      if(gesture?.kind!=='pinch') return;
      e.preventDefault();
      if(type==='gesturechange') scale(gesture.base*e.scale);
      else finish();
    },options);
  }
  for(const type of ['touchstart','touchmove','touchend','touchcancel']) {
    viewport.addEventListener(type,e=>{
      if(gesture?.kind==='touch' && e.touches.length!==2) return finish();
      if(!active || !host.ready() || e.touches.length!==2 || (gesture && gesture.kind!=='touch')) return;
      e.preventDefault();
      const [a,b]=e.touches,span=Math.hypot(a.clientX-b.clientX,a.clientY-b.clientY);
      if(!gesture && span) begin('touch',(a.clientX+b.clientX)/2,(a.clientY+b.clientY)/2,span);
      if(gesture) scale(gesture.base*span/gesture.span);
    },options);
  }
  window.addEventListener('blur',finish);
  document.addEventListener('pointerdown',e=>{
    if(gesture && !viewport.contains(e.target)) finish();
  },true);
  viewport.addEventListener('pointerdown',e=>{
    if(e.button!==0 || e.pointerType!=='mouse' || !e.target.closest('.ima-leaf img')) return;
    finish();
    viewport.setPointerCapture(e.pointerId);
    pan=[viewport.scrollLeft+e.clientX,viewport.scrollTop+e.clientY];
    viewport.focus({preventScroll:true});
  });
  viewport.addEventListener('pointermove',e=>{
    if(pan && viewport.hasPointerCapture(e.pointerId)) {
      viewport.scrollLeft=pan[0]-e.clientX;viewport.scrollTop=pan[1]-e.clientY;
    }
  });
  viewport.addEventListener('lostpointercapture',()=>{pan=null;});
  viewport.addEventListener('dblclick',e=>{
    // Pointer capture used for panning can retarget a double-click to the viewport.
    const image=document.elementFromPoint(e.clientX,e.clientY);
    if(!active || !image?.matches('.ima-leaf img')) return;
    const rect=viewport.getBoundingClientRect();
    host.zoom(host.scale()>100?100:160,
      point((e.clientX-rect.left)/viewport.clientWidth,(e.clientY-rect.top)/viewport.clientHeight));
  });
  return {show,clear,resize,reveal,point,schedule,finish,get active(){return active;}};
};
