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

  const container=document.querySelector('#mount .docx-pages');
  const pages=container?.querySelectorAll('.docx-page')||[];
  for(const page of pages){
    const index=Number(page.dataset.pageIndex);
    const other=layout.pages[index];
    const lines=[...page.querySelectorAll('.docx-page-content .docx-line')];
    if(!other||!lines.length)continue;
    if(checks.has(index))continue;
    const rect=page.getBoundingClientRect(),scale=72/96/ed.getZoom();
    if(!rect.width||!rect.height)continue;
    const differences=new Set();
    let checked=0,font='';
    if(Math.abs(rect.width*scale-other.width)>2||Math.abs(rect.height*scale-other.height)>2)differences.add(index+1);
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
      if(joined!==text)differences.add(index+1);
      else if(!font&&fonts.size)font=changedFont(line,fonts);
    }
    if(checked)checks.set(index,{checked,different:differences.size>0,font});
  }
  const differences=[...checks].filter(([,v])=>v.different).map(([i])=>i+1).sort((a,b)=>a-b);
  const checked=[...checks.values()].reduce((sum,r)=>sum+r.checked,0);
  const found=[...checks].sort(([a],[b])=>a-b).find(([,r])=>r.font);
  const font=found?'第 '+(found[0]+1)+' 页字体差异 · '+found[1].font:'';
  if(total!==layout.total)return {warning:true,font,label:'分页差异 · Stella '+total+' / WPS 后台 '+layout.total+' 页'};
  if(differences.length)return {warning:true,font,label:(font?'后台字体差异 · ':'')+'第 '+differences.slice(0,4).join('、')+' 页排版待核对'};
  if(!checked)return {warning:true,label:'尚未核对正文行'};
  const partial=checks.size<total;
  const lines=checks.size+'/'+total+' 页 · '+checked+' 行';
  return {warning:partial||!!font,font,label:(partial?'未完成核对 · ':'已核对 ')+lines+(font?' · 字体差异':'')};
}

export function attachProofing(ed,{api,json,prefix,mime,source,automatic,button,show}){
  let running,stored,timer,scrollTimer,active=true;
  const stamp=()=>ed.getDocumentHandle().revision;
  const label=(text,warning=false,font='')=>{
    if(!active)return;
    button.hidden=false;
    button.textContent=text;
    button.title=text+'。'+(font?'WPS 后台转换时检测到'+font+'。桌面版可能使用不同字体，请用「用 WPS 核对」打开副本确认。':'')+'仅对照已加载的正文文字行及其位置，滚动可继续核对。页眉、图片和脚注请点击查看定稿预览。';
    button.toggleAttribute('data-warning',warning);
  };
  function compare(){
    if(!active||!stored?.layout||stored.revision!==stamp())return;
    const status=compareLines(ed,stored.layout,stored.checks);
    stored.fontWarning=status.font;
    label(status.label,status.warning,status.font);
  }
  function onScroll(){
    if(!stored?.layout||stored.checks.size===stored.layout.total)return;
    clearTimeout(scrollTimer);
    scrollTimer=setTimeout(compare,250);
  }
  const mount=document.getElementById('mount');
  mount.addEventListener('scroll',onScroll,true);
  button.onclick=show;
  button.hidden=true;
  async function render(revision){
    const bytes=await source();
    if(!active||revision!==stamp())throw Error('文件已变化，请重新预览。');
    const res=await api(prefix+'/preview',bytes,{'Content-Type':mime});
    const result={revision,pdf:await res.blob(),engine:res.headers.get('X-Preview-Engine'),ticket:res.headers.get('X-Preview-Ticket')};
    if(!active||revision!==stamp())throw Error('文件已变化，请重新预览。');
    if(result.engine==='WPS'){
      stored=result;
      try{
        const layout=await json(prefix+'/layout-check',await result.pdf.arrayBuffer(),{'Content-Type':'application/pdf','X-Preview-Ticket':result.ticket});
        if(active&&revision===stamp()){
          result.layout=layout;
          result.checks=new Map();
          compare();
        }
      }catch{if(active&&revision===stamp())label('已有 WPS 预览 · 逐行核对未完成',true)}
    }else if(automatic)label('WPS 未完成核对 · 查看替代预览',true);
    return result;
  }
  async function request(){
    clearTimeout(timer);
    if(running)await running.catch(()=>{});
    if(!active)throw Error('文档已关闭。');
    const revision=stamp();
    if(stored?.revision===revision){compare();return stored}
    if(automatic)label('正在核对排版…');
    const job=running=render(revision);
    try{return await job}
    catch(e){if(active&&automatic&&revision===stamp())label('未完成排版核对',true);throw e}
    finally{if(running===job)running=null}
  }
  function schedule(delay){
    stored=null;
    if(!active)return;
    if(!automatic){button.hidden=true;return}
    clearTimeout(timer);
    label('待核对排版');
    timer=setTimeout(()=>{if(!document.hidden&&window.frameElement?.getClientRects().length)request().catch(()=>{})},delay);
  }
  schedule(1100);
  const off=ed.on('change',()=>schedule(12000));
  return {request,close(){active=false;clearTimeout(timer);clearTimeout(scrollTimer);mount.removeEventListener('scroll',onScroll,true);off?.();stored=null;button.onclick=null}};
}
