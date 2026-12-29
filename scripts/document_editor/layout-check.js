// Only report recognizable Chinese family substitutions. The browser's first
// family may be an internal font id. Never replace the requested DOCX font.
function family(name){
  const n=name.replace(/[\s"'_-]/g,'').toLowerCase();
  if(/仿宋|fangsong|fangssc/.test(n))return '仿宋';
  if(/苹方|pingfang/.test(n))return '苹方';
  if(/楷体|kaiti/.test(n))return '楷体';
  if(/中宋|zhongsong/.test(n))return '中宋';
  if(/宋体|simsun|songti|书宋|shussc/.test(n))return '宋体';
  if(/黑体|simhei|heiti|zhongjianhei/.test(n))return '黑体';
  if(/微软雅黑|yahei/.test(n))return '微软雅黑';
}
function changedFont(line,pdfFonts){
  const actual=new Set([...pdfFonts].map(family));
  if(actual.size!==1||actual.has(undefined))return '';
  const requested=new Set();
  for(const span of line.querySelectorAll('.layout-run-text')){
    if(!/[\u3400-\u9fff]/.test(span.textContent))continue;
    const name=span.style.fontFamily.split(',').find(s=>!s.trim().startsWith('docx-embedded-'));
    requested.add(family(name||''));
  }
  if(requested.size!==1||requested.has(undefined))return '';
  const [from]=requested,[to]=actual;
  return from===to?'':from+' → '+to;
}

// Compare visible editor line endings with the signed local proof. Virtualized
// pages not present in the DOM are unverified, never counted as a pass.
export function compareLines(ed,layout,checks=new Map()){
  const simplify=s=>s.replace(/[\s\u00ad\u200b\ufeff]/g,'');
  const total=ed.getTotalPages();

  const complete=checks.size===layout.pages.length;
  const pages=complete?[]:document.querySelector('#mount .docx-pages')?.querySelectorAll('.docx-page')||[];
  for(const page of pages){
    const index=Number(page.dataset.pageIndex);
    const other=layout.pages[index];
    if(!other||checks.has(index))continue;
    const lines=page.querySelectorAll('.docx-page-content .docx-line');
    if(!lines.length)continue;
    const rect=page.getBoundingClientRect(),scale=72/96/ed.getZoom();
    if(!rect.width||!rect.height)continue;
    const paper=Math.abs(rect.width*scale-other.width)>2||Math.abs(rect.height*scale-other.height)>2;
    let checked=0,font='',unmatched=0;
    // PDF extractors can split an ideographic space or a font change
    // into separate text blocks on the same line. Keep table cells separate.
    const rows=other.rows.map(([s,x,y,end,,fonts=[]])=>({s:simplify(s),x,y,end,fonts})).filter(r=>r.s).sort((a,b)=>a.x-b.x);
    for(const line of lines){
      const text=simplify(line.textContent);
      if(!text)continue;
      checked++;
      const bounds=line.getBoundingClientRect(),top=(bounds.top-rect.top)*scale,left=(bounds.left-rect.left)*scale;
      let row=rows.find(r=>!r.used&&Math.abs(r.x-left)<5&&Math.abs(r.y-top)<12&&text.startsWith(r.s));
      let joined='';
      const fonts=new Set();
      while(row){
        joined+=row.s;
        for(const face of row.fonts)fonts.add(face);
        row.used=true;
        if(joined===text)break;
        row=rows.find(r=>!r.used&&r.x>=row.end-1&&r.x-row.end<36&&Math.abs(row.y-r.y)<3&&text.startsWith(joined+r.s));
      }
      if(joined!==text)unmatched++;
      else if(!font&&fonts.size)font=changedFont(line,fonts);
    }
    if(checked)checks.set(index,{checked,unmatched,paper,font});
  }
  let checked=0,font='',positionIssue=false;
  const issues=[];
  for(const [index,row] of [...checks].sort(([a],[b])=>a-b)){
    checked+=row.checked;
    if(row.paper||row.unmatched)positionIssue=true;
    const page=index+1;
    if(!font&&row.font)font='第 '+page+' 页字体差异 · '+row.font;
    const parts=[row.paper&&'纸张尺寸不同',row.unmatched&&row.unmatched+' 行未在相同位置匹配',row.font&&'字体 '+row.font].filter(Boolean);
    if(parts.length)issues.push({page,reason:parts.join('，')});
  }
  const pagination=total!==layout.total;
  const partial=checks.size<total;
  const progress='已核对 '+checks.size+'/'+total+' 页';
  const fontOnly=font&&!positionIssue&&!pagination;
  const label=pagination?'分页差异 · 页数不同':fontOnly?'排版差异 · '+issues.length+' 页字体不同':issues.length?'排版差异 · '+issues.length+' 页':
    !checked?'尚未核对正文':partial?progress:'已核对 · 未发现差异';
  const summary=pagination?'Stella 编辑稿 '+total+' 页，WPS 核对样稿 '+layout.total+' 页。':
    fontOnly?'已比对的正文行位置一致，字体不同。请在外部核对样稿中确认字形。':
    issues.length?'以下页面的换行、位置或字体可能不同。':'已比对的正文行未发现差异。';
  const limit=layout.pages.length<Math.min(layout.total,total);
  const more=limit?'仅前 '+layout.pages.length+' 页可自动比对，其余请查看外部核对样稿。':
    partial?'滚动正文可继续核对已加载的页面。':'';
  return {warning:pagination||!!issues.length,font,label,issues,more,
    summary:!pagination&&!checked?'当前未找到可比对的正文行。':summary,progress:progress+' · '+checked+' 行'};
}

export function attachProofing(ed,{api,json,prefix,mime,source,automatic,button,show,onReport}){
  let running,stored,timer,scrollTimer,active=true;
  let due=false,pendingComparison=false,composing=false,wakeTimer;
  const events=new AbortController();
  const mount=document.getElementById('mount');
  const stamp=()=>ed.getDocumentHandle().revision;
  const label=(text,warning=false,font='')=>{
    if(!active)return;
    const title=[text,font,'点击查看编辑稿与 WPS 核对样稿的排版对照'].filter(Boolean).join('。');
    if(!button.hidden&&button.title===title&&button.hasAttribute('data-warning')===warning)return;
    button.hidden=false;
    button.textContent=text;
    button.title=title;
    button.toggleAttribute('data-warning',warning);
  };
  function compare(){
    if(!active||!stored?.layout||stored.revision!==stamp())return;
    if(automatic&&blocked()){pendingComparison=true;return}
    pendingComparison=false;
    const status=compareLines(ed,stored.layout,stored.checks);
    // A page is checked once per revision. Keep its summary, not the full
    // extracted text, font arrays and coordinates alongside the cached PDF.
    for(const index of stored.checks.keys())stored.layout.pages[index]=null;
    stored.fontWarning=status.font;
    stored.report=status;
    label(status.label+' · WPS',status.warning,status.font);
    onReport?.(status);
  }
  function onScroll(){
    // The server caps the returned pages independently of the PDF total.
    if(!stored?.layout||stored.checks.size===stored.layout.pages.length)return;
    clearTimeout(scrollTimer);
    scrollTimer=setTimeout(compare,250);
  }
  mount.addEventListener('scroll',onScroll,{capture:true,signal:events.signal});
  button.onclick=show;
  button.hidden=true;
  async function render(revision,background){
    const bytes=await source(background);
    if(!active||revision!==stamp())throw Error('文件已变化，请重新预览。');
    const res=await api(prefix+'/preview',bytes,{'Content-Type':mime});
    if(!active||revision!==stamp()){
      res.body?.cancel().catch(()=>{});
      throw Error('文件已变化，请重新预览。');
    }
    // Keep one binary body for layout and page requests. Only a download
    // needs a Blob, not each page of a potentially large PDF.
    const result={revision,pdf:await res.arrayBuffer(),engine:res.headers.get('X-Preview-Engine'),ticket:res.headers.get('X-Preview-Ticket')};
    if(!active||revision!==stamp())throw Error('文件已变化，请重新预览。');
    if(result.engine==='WPS'){
      stored=result;
      try{
        const layout=await json(prefix+'/layout-check',result.pdf,{'Content-Type':'application/pdf','X-Preview-Ticket':result.ticket});
        if(active&&revision===stamp()){
          result.layout=layout;
          result.checks=new Map();
          compare();
        }
      }catch(error){
        if(active&&revision===stamp()){
          if(stored!==result)throw error;
          label('未完成核对 · 可预览',true);
        }
      }
    }else if(automatic)label('未完成核对 · 可预览',true);
    // A manual preview may have joined the background job while the layout
    // request was in flight. Never return its old PDF after a revision change.
    if(!active||revision!==stamp())throw Error('文件已变化，请重新预览。');
    return result;
  }
  async function request(background=false){
    if(!active)throw Error('文档已关闭。');
    if(!background&&!composing)ed.surface?.flushPendingInput();
    clearTimeout(timer);
    due=false;
    const revision=stamp();
    while(running){
      if(running.revision===revision)return running.job;
      await running.job.catch(()=>{});
      if(!active||stamp()!==revision)throw Error('文件已变化，请重新预览。');
    }
    if(background&&blocked()){due=true;return}
    if(stored?.revision===revision){compare();return stored}
    if(automatic)label('正在核对排版…');
    const job=render(revision,background);
    running={revision,job};
    try{return await job}
    catch(e){if(active&&automatic&&revision===stamp())label('未完成排版核对',true);throw e}
    finally{if(running?.job===job)running=null}
  }
  // A hidden editor keeps its document and undo stack, but doesn't need
  // a background serialization. Resume once on return, modal close or IME end.
  function blocked(){
    if(document.hidden||composing||!mount.getClientRects().length||
       (window.frameElement&&!window.frameElement.getClientRects().length))return true;
    const dialog=document.querySelector('dialog[open]');
    if(dialog)dialog.addEventListener('close',wake,{once:true,signal:events.signal});
    return !!dialog;
  }
  function resume(){
    if(!active)return;
    if(due)request(true).catch(()=>{});
    else if(pendingComparison)compare();
  }
  function wake(){
    if(!due&&!pendingComparison)return;
    // Let focus, caret restoration and the last IME transaction finish first.
    clearTimeout(wakeTimer);
    wakeTimer=setTimeout(resume,120);
  }
  function schedule(delay){
    stored=null;
    onReport?.(null);
    due=pendingComparison=false;
    if(!active)return;
    if(!automatic){if(!button.hidden)button.hidden=true;return}
    clearTimeout(timer);
    label('待核对排版');
    timer=setTimeout(()=>{due=true;resume()},delay);
  }
  let visibility;
  if(automatic){
    const options={signal:events.signal};
    document.addEventListener('visibilitychange',wake,options);
    mount.addEventListener('compositionstart',()=>{composing=true},options);
    mount.addEventListener('compositionend',()=>{composing=false;wake()},options);
    visibility=new IntersectionObserver(wake);
    visibility.observe(mount);
  }
  schedule(1100);
  const off=ed.on('change',()=>schedule(12000));
  return {request,expire(pdf){
    // An old page request can finish after closing and reopening the preview.
    // Invalidate only its own snapshot and let the next user action render it.
    if(!active||!stored||stored.pdf!==pdf)return;
    stored=null;
    pendingComparison=false;
    onReport?.(null);
    label('请重新核对排版',true);
  },close(){
    active=false;clearTimeout(timer);clearTimeout(scrollTimer);clearTimeout(wakeTimer);
    visibility?.disconnect();events.abort();off?.();stored=null;button.onclick=null;onReport?.(null);
  }};
}
