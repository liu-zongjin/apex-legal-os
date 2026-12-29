import React,{useState} from 'react';
import {detectBodyTocs,stylesPartOf,TOC_MAX_ENTRIES} from '@docx-editor.dev/core/store';
import {Menu} from './word-home.jsx';
import {paragraphProperties} from './paragraph-format.js';
import {tocOptions,isInlineNumber} from './toc-options.js';
import './toc.css';

const leaders={dot:'点线 ······',hyphen:'虚线 ┄┄┄',underscore:'实线 ───',none:'无'};
const levels=Array.from({length:9},(_,i)=>i);
const example=[0,1,2,1,0,1,2].map((level,i)=>({level,text:'标题 '+(level+1),page:i+1}));
const attr=(node,key)=>node?.attributes?.find(a=>a.localName===key)?.value;
const child=(node,key)=>node?.children?.find(n=>n.localName===key);
function existingLeader(session){
  const root=stylesPartOf(session.currentPackage())?.root;
  for(const style of root?.children||[]){
    if(!/^TOC[1-9]$/i.test(attr(style,'styleId')))continue;
    const tab=child(child(style,'pPr'),'tabs')?.children.find(n=>['right','end'].includes(attr(n,'val')));
    const name=attr(tab,'leader');
    if(tab)return Object.hasOwn(leaders,name)?name:'none';
  }
  return 'dot';
}

function snapshot(ed,tocs){
  // Take only the text and page references for the small preview. Changing
  // controls never reads the model again or triggers document pagination.
  const excluded=new Set(tocs.flatMap(toc=>toc.resultParagraphIds));
  const outline=ed.getOutline().filter(h=>h.text.trim()&&!excluded.has(h.blockId));
  const pages=new Map(),pending=new Set(outline.map(h=>h.blockId));
  for(const page of outline.length?ed.surface.layout().pages:[]){
    for(const f of page.fragments){
      if(f.kind==='paragraph'&&pending.delete(f.paragraphId))
        pages.set(f.paragraphId,page.pageFieldSource?.pageNumber??page.index+1);
    }
    if(!pending.size)break;
  }
  return outline.map(({text,level,blockId})=>({level,text,page:pages.get(blockId)}));
}

function Settings({headings,instruction,initialLeader}){
  const [leader,setLeader]=useState(initialLeader);
  const [depth,setDepth]=useState(instruction?.outlineEnd??3);
  const [show,setShow]=useState(!instruction?.omitPageNumbers);
  const [right,setRight]=useState(!instruction||!isInlineNumber(instruction));
  const [links,setLinks]=useState(instruction?.hyperlink??true);
  const rows=(headings.length?headings:example).filter(h=>h.level<depth);
  return <div className="wr-toc">
    <div className="toc-options">
      <div>制表符前导符
        <Menu title="制表符前导符" disabled={!show||!right} label={leaders[leader]}
          items={Object.entries(leaders).map(([id,name])=>[name,()=>setLeader(id),leader===id])}/>
        <input type="hidden" name="leader" value={leader}/>
      </div>
      <label>显示级别<input aria-label="显示级别" data-initial type="number" name="depth" min="1" max="9" required
        defaultValue={instruction?.outlineEnd??3} onChange={e=>setDepth(e.target.valueAsNumber)}/></label>
      <label><input type="checkbox" name="pages" checked={show} onChange={e=>setShow(e.target.checked)}/>显示页码</label>
      <label><input type="checkbox" name="right" disabled={!show} checked={right} onChange={e=>setRight(e.target.checked)}/>页码右对齐</label>
      <label><input type="checkbox" name="links" checked={links} onChange={e=>setLinks(e.target.checked)}/>使用超链接</label>
    </div>
    <div className="toc-preview">
      <strong>打印预览</strong>
      <div className="toc-sheet">
        {rows.slice(0,7).map(({text,level,page},i)=>
          <div key={i} style={{paddingInlineStart:Math.min(8,level)*10}}>
            <span title={text}>{text}</span>
            {show&&<>{right&&<i data-leader={leader}/>}{page??'–'}</>}
          </div>)}
        {!rows.length&&'当前级别内没有标题'}
      </div>
      <small>{headings.length?('共 '+rows.length+' 项'+(rows.length>7?'，预览前 7 项':'')+
        (show?'。页码将在生成时重算。':'')):'示例预览。请先选中正文标题，通过“目录级别”设置层级。'}</small>
    </div>
  </div>;
}

function settings(d,box,headings){
  const depth=Number(d.depth);
  const rows=headings.filter(h=>h.level<depth);
  if(!Number.isInteger(depth)||depth<1||depth>9)throw Error('显示级别为 1 至 9。');
  if(!rows.length)throw Error('当前范围没有标题。请调整显示级别，或先在正文中设置目录级别。');
  if(rows.length>TOC_MAX_ENTRIES)throw Error('标题超过 '+TOC_MAX_ENTRIES+' 个，请降低显示级别。');
  const instruction='TOC \\o "1-'+depth+'" \\u'+(d.links?' \\h':'')+(!d.pages?' \\n':!d.right?' \\p " "':'');
  const styles=new Map();
  if(d.pages&&d.right){
    const width=box.pageWidthTwips-box.marginsTwips.left-box.marginsTwips.right-(box.gutterTwips||0);
    if(!Number.isFinite(width)||width<=0)throw Error('请检查页面宽度和页边距。');
    const tab={val:'right',pos:String(Math.round(width)),leader:Object.hasOwn(leaders,d.leader)?d.leader:'dot'};
    for(const {level} of rows)styles.set(level,{tabs:[tab]});
  }
  return {instruction,styles};
}

export function tocActions({ed,dialog,apply,run,tell}){
  function context(){
    ed.surface.flushPendingInput();
    const {revision,loadId}=ed.getDocumentHandle();
    function check(){
      const current=ed.getDocumentHandle();
      if(revision!==current.revision||loadId!==current.loadId)throw Error('文档已变化，请重新打开目录设置。');
    }
    return {tocs:detectBodyTocs(ed.surface.session.part()),check};
  }
  const open=()=>run(()=>{
    const {tocs,check}=context(),[toc]=tocs;
    if(tocs.length>1||toc&&(!toc.contentControlId||!/^TOC \\o "1-[1-9]"(?: \\u)?(?: \\h)?(?: \\n| \\p " ")?$/.test(toc.instruction.raw)))
      throw Error('已有目录包含自定义设置。请在相应目录中使用“更新目录”或“更新页码”。');
    const headings=snapshot(ed,tocs),box=ed.getPageSetup();
    dialog(toc?'目录设置':'插入目录',
      <Settings headings={headings} instruction={toc?.instruction} initialLeader={toc?existingLeader(ed.surface.session):'dot'}/>,d=>{
        check();
        const options=settings(d,box,headings);
        if(toc)apply('refreshToc',{tocId:toc.id,mode:'entire',[tocOptions]:options});
        else apply('insertToc',{[tocOptions]:options});
        tell(toc?'已更新目录':'已插入目录',false,true);
      },toc?'更新':'插入');
  });
  const refresh=mode=>()=>run(()=>{
    const {tocs}=context();
    if(!tocs.length)throw Error('请先使用“插入目录”生成目录。');
    if(tocs.length===1&&mode==='pageNumbers'&&tocs[0].instruction.omitPageNumbers)
      throw Error('当前目录未显示页码。请打开目录设置并勾选“显示页码”。');
    ed.focus();
    apply('refreshToc',{mode,...(tocs.length===1?{tocId:tocs[0].id}:{})});
    tell(mode==='entire'?'已更新目录':'已更新目录页码',false,true);
  });
  const remove=()=>run(()=>{
    const {tocs,check}=context();
    if(!tocs.length)throw Error('当前文档没有可删除的自动目录。');
    dialog('删除目录？',<p>删除自动生成的目录，保留正文中的标题。</p>,()=>{
      check();apply('removeToc',tocs.length===1?{tocId:tocs[0].id}:{});
    },'删除');
  });
  return {open,refresh,remove};
}

export function TocLevel({exec}){
  return <Menu ribbon title="目录级别" icon="outline" items={[...levels,9].map(level=>[
    level===9?'正文文本（不进入目录）':(level+1)+' 级',
    exec('setParagraphFormat',{[paragraphProperties]:[{localName:'outlineLvl',attributes:{val:String(level)}}]})
  ])}/>;
}
