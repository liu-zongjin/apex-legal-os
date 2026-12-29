import React from 'react';
import {createPortal,flushSync} from 'react-dom';
import {BalloonPage,deletionPages} from './deletion-balloons.jsx';
import {createRoot} from 'react-dom/client';
import {DocxEditor} from '@docx-editor.dev/react';
import {resolveRevisionMarkup} from '@docx-editor.dev/core/editor';
import {localFonts} from './local-fonts.js';
import {reviewModules} from './tracked-edits.js';

export async function digest(bytes){
  const hash=await crypto.subtle.digest('SHA-256',bytes);
  return Array.from(new Uint8Array(hash),n=>n.toString(16).padStart(2,'0')).join('');
}

function marginChanges(ed,display,markup){
  return display==='all-markup'&&markup?.deletions?.mark==='hidden'?deletionPages(ed):null;
}

// Match the complete labels on each sheet, including duplicates. Saving can
// renumber revisions and the grid changes their absolute viewport positions.
function deletionLabels(changes){
  return changes.map(({author,text})=>JSON.stringify([author||'未知作者','删除：'+text])).sort();
}

// Compare page records rather than the mounted viewport. Exclude editor-only
// ids, zoom and selection, which differ between two openings of the same file.
async function signature(layout,catalog,groups){
  const rows=[],faces=new Map();
  function span({text,style}){
    const {fontFamily,fontFamilyEastAsia,fontSizePt,bold,italic,color,underline,strike,highlight,shading}=style;
    for(const name of [fontFamily,fontFamilyEastAsia]){
      if(!name)continue;
      const id=name+'|'+Number(bold)+Number(italic);
      if(!faces.has(id))faces.set(id,catalog.paperFace(name,bold,italic));
    }
    return [text,fontFamily,fontFamilyEastAsia,fontSizePt,bold,italic,color,underline,strike,highlight,shading];
  }
  const box=b=>b&&[b.x,b.y,b.width,b.height].map(n=>Math.round(n*10));
  function story(part){
    if(!part)return;
    for(const drawing of part.anchoredDrawings||[])rows.push(['image',box(drawing.box)]);
    blocks(part.fragments);
  }
  function blocks(items){
    for(const item of items){
      if(item.kind==='table'){
        for(const row of item.rows)for(const cell of row.cells){
          rows.push(['cell',box(cell.box)]);
          blocks(cell.blocks);
        }
      }else for(const line of item.lines){
        rows.push([box(line.box),line.spans.map(span)]);
      }
    }
  }
  for(const page of layout.pages){
    rows.push(['page',box(page.box),box(page.contentBox)]);
    story(page.header);story(page);story(page.footer);
    for(const notes of [page.footnotes,page.endnotes])for(const note of notes?.notes||[])story(note);
  }
  if(groups?.size)for(const index of [...groups.keys()].sort((a,b)=>a-b)){
    rows.push(['deletions',index,deletionLabels(groups.get(index))]);
  }
  return digest(new TextEncoder().encode(JSON.stringify([[...faces],rows])));
}

async function complete(ed){
  const until=performance.now()+12000;
  let layout;
  do {
    layout=ed.surface.snapshotLayout();
    if(!ed.fontMeasurement?.().resolving)return layout;
    if(performance.now()>until)throw Error('文档字体尚未加载完成，请稍后再试。');
    await new Promise(resolve=>setTimeout(resolve,50));
  }while(true);
}

// The annotation column lives outside the editable paper. Scale the complete
// spread into the original sheet size without reflowing a single line. The
// print path must show every change, including those behind UI pagination.
async function printDeletions(groups,layout,sheets){
  for(const [index,changes] of groups){
    if(!sheets[index]||changes.some(change=>!change.text))return false;
  }
  const scale=96/72,width=156*scale;
  const overlays=[];
  sheets.forEach((sheet,index)=>{
    const paper=layout.pages[index].box;
    const shrink=paper.width/(paper.width+156);
    const spread=document.createElement('div');
    Object.assign(spread.style,{position:'absolute',inset:'0',transformOrigin:'left center',
      transform:'scale('+shrink+')'});
    spread.append(...Array.from(sheet.childNodes));
    sheet.append(spread);
    const changes=groups.get(index);
    if(changes)overlays.push(createPortal(
      <BalloonPage {...{layout,index,scale,width,changes}}/>,spread,String(index)));
  });
  const root=createRoot(document.createDocumentFragment());
  flushSync(()=>root.render(overlays));
  await document.fonts.ready;
  // A whole deleted chapter cannot fit beside one line. Never print an
  // ellipsis or silently omit the overflow from a legal document.
  for(const [index,changes] of groups){
    const sheet=sheets[index],nodes=sheet.querySelectorAll('.wr-deletion-balloon');
    if(nodes.length!==changes.length)return false;
    const page=sheet.getBoundingClientRect(),margin=sheet.querySelector('.wr-deletion-page').getBoundingClientRect();
    if(margin.top<page.top-1||margin.bottom>page.bottom+1||margin.left<page.left-1||margin.right>page.right+1)return false;
    const labels=[];
    let bottom=margin.top;
    for(const node of nodes){
      const rect=node.getBoundingClientRect();
      if(!rect.width||!rect.height||rect.top<bottom-1||rect.bottom>margin.bottom+1||
         rect.left<margin.left-1||rect.right>margin.right+1||
         node.scrollHeight>node.clientHeight+1||node.scrollWidth>node.clientWidth+1)return false;
      bottom=rect.bottom;
      labels.push(JSON.stringify([node.querySelector('strong')?.textContent,node.querySelector('span')?.textContent]));
    }
    labels.sort();
    if(deletionLabels(changes).some((label,i)=>labels[i]!==label))return false;
  }
  return true;
}

// In the isolated local print context only. Reuse the editor's painter (including
// the active font aliases and picture handles) without the virtual scroll mask.
export async function renderPaper(host){
  const [{bytes},{fonts}]=await Promise.all([host.read(),fetch('/api/document-editor/fonts').then(r=>r.json())]);
  const catalog=localFonts(fonts,i=>fetch('/api/document-editor/fonts/'+i),digest,host.articlePaper);
  const mount=document.getElementById('mount');
  const ed=await new Promise((resolve,reject)=>{
    createRoot(mount).render(<DocxEditor document={bytes} fonts={catalog.resolve} fontShaping={{maxFontBytes:24*1024**2}}
      mode="edit" reviewDisplayMode="proposed" author="Stella" modules={reviewModules}
      revisionMarkup={resolveRevisionMarkup(host.markup)} locale="zh-CN" colorMode="light" menu={false}
      onReady={resolve} onError={reject}/>);
  });
  if(host.display==='original')ed.exec({type:'setEditingMode',mode:'viewing'});
  if(host.display!=='proposed'&&!ed.exec({type:'setReviewDisplayMode',mode:host.display}).ok)
    throw Error('无法还原修订视图。');
  let layout=await complete(ed);
  const paper=document.createElement('main');
  paper.id='stella-paper';
  paper.className='docx-editor docx-preview-surface';
  document.body.append(paper);
  const pages=document.createElement('div');
  pages.className='docx-pages';
  paper.append(pages);
  window.addEventListener('pagehide',()=>ed.surface.releaseSnapshot(pages),{once:true});
  // Image validation is asynchronous, including repeated header pictures.
  // Never let a temporary loading card become part of the printout.
  const deadline=performance.now()+10000;
  ed.surface.paintSnapshot(pages,layout);
  while(pages.querySelector('.docx-drawing-placeholder')){
    if(performance.now()>deadline)throw Error('图片加载失败。');
    await new Promise(resolve=>setTimeout(resolve,80));
    const next=ed.surface.snapshotLayout();
    if(next===layout)continue;
    ed.surface.releaseSnapshot(pages);
    pages.replaceChildren();
    layout=next;
    ed.surface.paintSnapshot(pages,layout);
  }
  const sheets=pages.querySelectorAll('.docx-page');
  if(!sheets.length||sheets.length!==layout.pages.length)throw Error('未能绘制所有页面。');
  catalog.applyPaperFonts(pages);
  const css=document.createElement('style');
  css.textContent=`
    @page{margin:0}
    html,body{margin:0!important;padding:0!important;overflow:visible!important;height:auto!important;background:white!important}
    body>:not(#stella-paper){display:none!important}
    #stella-paper,#stella-paper>.docx-pages{display:block!important;position:static!important;overflow:visible!important;
      transform:none!important;margin:0!important;padding:0!important;height:auto!important;width:auto!important;
      border:none!important;background:white!important;print-color-adjust:exact;-webkit-print-color-adjust:exact}
    #stella-paper .docx-page{position:relative!important;inset:auto!important;margin:0!important;
      transform:none!important;box-shadow:none!important;border:none!important;break-after:page;break-inside:avoid}
    #stella-paper .docx-page:last-child{break-after:auto}
  `;
  const sizes=new Map();
  sheets.forEach((sheet,i)=>{
    const {width,height}=layout.pages[i].box;
    const size=width+'pt '+height+'pt';
    if(!sizes.has(size)){
      const name='sheet'+sizes.size;
      sizes.set(size,name);
      css.textContent+='@page '+name+'{size:'+size+';margin:0}';
    }
    sheet.style.page=sizes.get(size);
  });
  document.head.append(css);
  paper.getBoundingClientRect();
  await document.fonts.ready;
  const groups=marginChanges(ed,host.display,host.markup);
  if(groups?.size&&!await printDeletions(groups,layout,sheets)){
    host.paperResult={error:'deletion-overflow'};
    return;
  }
  host.paperResult={ready:true,pages:sheets.length,signature:await signature(layout,catalog,groups)};
}

// The review projection can change without a DOCX edit. Never reuse a PDF
// across views, and never substitute the Office comparison for an export.
export function paperOutput(ed,{article,source,api,prefix,mime,catalog}){
  let stored,closed=false;
  const stamp=()=>ed.getDocumentHandle().revision;
  const view=()=>{
    const s=ed.snapshot();
    return {display:s.reviewDisplayMode||'proposed',options:s.revisionMarkup,markup:JSON.stringify(s.revisionMarkup||{})};
  };
  async function request(){
    ed.surface.flushPendingInput();
    const {display,options,markup}=view();
    const layout=await complete(ed);
    const revision=stamp();
    const key=await signature(layout,catalog,marginChanges(ed,display,options));
    function check(){
      const now=view();
      if(closed||revision!==stamp()||now.display!==display||now.markup!==markup)
        throw Error('编辑内容或修订视图已改变，请重新预览。');
    }
    check();
    if(stored?.revision===revision&&stored.display===display&&stored.markup===markup&&stored.key===key)return stored;
    stored=null;
    const bytes=await source();
    check();
    const res=await api(prefix+'/preview',bytes,{'Content-Type':mime,'X-Stella-Paper':article?'article':'document',
      'X-Stella-Display':display,'X-Stella-Markup':markup,'X-Stella-Expected':key});
    if(res.headers.get('X-Preview-Engine')!=='Stella'||res.headers.get('X-Stella-Signature')!==key){
      await res.body?.cancel();
      throw Error('PDF 的字体、换行或分页与编辑稿不一致，已停止导出。请待字体加载完毕后重试。');
    }
    const pdf=await res.arrayBuffer();
    check();
    stored={revision,display,markup,key,pdf,engine:'Stella',ticket:res.headers.get('X-Preview-Ticket'),
      layout:{total:Number(res.headers.get('X-Stella-Pages'))}};
    return stored;
  }
  const off=ed.on('change',()=>{stored=null});
  return {request,expire(pdf){if(stored?.pdf===pdf)stored=null},close(){closed=true;stored=null;off()}};
}
