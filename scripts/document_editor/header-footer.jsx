import React,{useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {Menu} from './word-home.jsx';
import {PageNumberMenu} from './insert-menus.jsx';
import {Tick} from './paragraph-settings.jsx';
import {paragraphProperties,twipsPerCm} from './paragraph-format.js';
import {Icon} from './ribbon-icons.jsx';
import {pageSlot,openSlot,pageNumberRange,positionNames,variantNames} from './header-fields.js';
import './header-footer.css';

const cm=twips=>((twips??720)/twipsPerCm).toFixed(2);
const distances={headerDistanceTwips:'页眉上边距',footerDistanceTwips:'页脚下边距'};

function Distance({label,value,commit,tell}){
  const [draft,set]=useState(null);
  const input=useRef();
  function finish(){
    if(draft==null)return;
    if(!input.current.validity.valid){
      set(null);tell(label+'应为 0 至 20 厘米，最多保留两位小数。已保留原值。');return;
    }
    if(draft!==cm(value))commit(Math.round(Number(draft)*twipsPerCm));
    set(null);
  }
  return <label>{label}<span>
    <input type="number" ref={input} value={draft??cm(value)} min="0" max="20" step=".01"
      aria-label={label} required onChange={e=>set(e.target.value)} onBlur={finish}
      onKeyDown={e=>{
        if(e.key==='Escape'){e.preventDefault();e.stopPropagation();set(null);return}
        if(e.key==='Enter'){e.preventDefault();e.currentTarget.blur()}
      }}/><small>厘米</small></span></label>;
}

export function furnitureSettings(ed,dialog,apply){
  const slot=pageSlot(ed);
  dialog('页眉和页脚',<>
    <div className="hf-options">
      <strong>第 {slot.sectionIndex+1} 节</strong>
      <div className="wr-pair">{Object.entries(distances).map(([key,label])=>
        <label key={key}>{label}<span className="wp-measure">
          <input type="number" required min="0" max="20" step=".01" name={key} defaultValue={cm(slot[key])}/><small>厘米</small>
        </span></label>)}</div>
      <label className="ps-tick"><input type="checkbox" defaultChecked={slot.titlePage} name="titlePage"/>首页不同</label>
      <label className="ps-tick"><input type="checkbox" defaultChecked={slot.evenAndOddHeaders} name="evenAndOddHeaders"/>奇偶页不同（整篇文档）</label>
    </div></>,d=>{
    const patch={};
    for(const key of Object.keys(distances)){
      if(Number(d[key])!==Number(cm(slot[key])))patch[key]=Math.round(d[key]*twipsPerCm);
    }
    for(const key of ['titlePage','evenAndOddHeaders'])if(!!d[key]!==!!slot[key])patch[key]=!!d[key];
    if(Object.keys(patch).length)apply('setHeaderFooterOptions',{sectionIndex:slot.sectionIndex,...patch});
  });
}

function dates(){
  const now=new Date();
  const pad=n=>String(n).padStart(2,'0');
  const y=now.getFullYear(),m=now.getMonth()+1,d=now.getDate();
  const time=pad(now.getHours())+':'+pad(now.getMinutes());
  const day=y+'年'+m+'月'+d+'日';
  return [day,y+'-'+pad(m)+'-'+pad(d),day+' 星期'+'日一二三四五六'[now.getDay()],day+' '+time,time];
}

export function HeaderTools({ed,header,box,apply,exec,run,tell,dialog,numbering,pageField,furniture,picture,b,pair,group}){
  const {editing,sectionIndex,variant}=header;
  const sections=ed.surface.session.headerFooterResolutionBySection();
  const section=sections[sectionIndex];
  const open=(position,slot=header)=>()=>run(()=>openSlot(ed,apply,position,slot));
  const toggle=(key,value)=>run(()=>apply('setHeaderFooterOptions',{sectionIndex,[key]:value}));
  const slotPart=position=>section?.[position+'s'].get(variant);
  function positionMenu(position){
    const label=positionNames[position];
    const remove=()=>dialog('删除'+label,<p>将移除本节的{variantNames[variant]}{label}，包括其中的文字、图片和页码。后续链接到本节的内容也会随之变化。</p>,
      ()=>apply('removeHeaderFooter',{position,sectionIndex,variant}),'删除');
    return <Menu ribbon icon={position} title={label} items={[
      ...Object.entries(variantNames).filter(([k])=>k==='default'||k==='first'&&header.titlePage||k==='even'&&header.evenAndOddHeaders)
        .map(([k,text])=>[text+label,open(position,{sectionIndex,variant:k}),position===editing&&variant===k]),
      null,['删除本节'+label,slotPart(position)&&!slotPart(position).inherited?remove:null]
    ]}/>;
  }
  const adjacent=delta=>open(editing,{sectionIndex:sectionIndex+delta});
  function link(position){
    const part=slotPart(position);
    const previous=sections[sectionIndex-1]?.[position+'s'].get(variant);
    const label=positionNames[position];
    const target={sectionIndex,variant,position};
    return <Tick label={label+'同前节'} checked={!!part?.inherited} disabled={!sectionIndex||!previous||!part}
      onChange={on=>on?dialog('链接到上一节',<p>使用上一节的{label}将替换本节当前的{label}。后续修改会同步到链接的各节。</p>,
        ()=>apply('linkHeaderFooterToPrevious',target),'确认链接'):run(()=>apply('unlinkHeaderFooterFromPrevious',target))}/>;
  }
  const text=value=>exec('paste',{text:value});
  const title=document.getElementById('article-title');
  const name=title&&!title.hidden?title.value.trim():document.getElementById('filename').textContent;
  const line=bottom=>exec('setParagraphFormat',{[paragraphProperties]:[{localName:'pBdr',attributes:{bottom}}]});
  const align=alignment=>()=>run(()=>{
    const width=box.pageWidthTwips-box.marginsTwips.left-box.marginsTwips.right-box.gutterTwips;
    const positionTwips=Math.round(width*(alignment==='center'?.5:1));
    const stops=ed.surface.formatting().tabStops||[];
    if(!stops.some(t=>t.positionTwips===positionTwips&&t.alignment===alignment)){
      const tabStops=[...stops.filter(t=>t.positionTwips!==positionTwips),{positionTwips,alignment}];
      apply('setParagraphFormat',{tabStops:tabStops.sort((a,b)=>a.positionTwips-b.positionTwips)});
    }
    ed.focus();ed.surface.insertTab();
  });
  return <>
    {group(positionMenu('header'),positionMenu('footer'),<PageNumberMenu {...{pageField,numbering}}/>,
      <Menu ribbon title="页眉横线" icon="headerRule" disabled={editing!=='header'} items={[
        ['无横线',line('nil')],...['single','thick','double','dashed'].map((k,i)=>[
          <><i className={'hf-line hf-'+k}/>{['单实线','粗实线','双实线','虚线'][i]}</>,line(k)])]}/>)}
    {group(<Menu ribbon title="自动图文集" icon="file" items={[
      ['文档标题',name?text(name):null],['第 X 页，共 Y 页',pageField('PAGE_X_OF_Y')],['本节总页数',pageField('SECTIONPAGES')]]}/>,
      <Menu ribbon title="日期和时间" icon="clock" render={close=><>
        <div className="hf-caption">插入当前日期或时间</div>{dates().map(v=>
          <button key={v} type="button" role="menuitem" onClick={()=>{close();text(v)()}}>{v}</button>)}</>}/>,
      picture,<Menu ribbon title="域" icon="field" items={[
        ['PAGE　当前页码',pageField('PAGE')],['NUMPAGES　总页数',pageField('NUMPAGES')],
        ['SECTIONPAGES　本节页数',pageField('SECTIONPAGES')]]}/>)}
    {group(b('页眉页脚切换','hfSwitch',open(editing==='header'?'footer':'header')),
      pair(b('前一节','previous',adjacent(-1),!sectionIndex),b('后一节','next',adjacent(1),sectionIndex===sections.length-1)))}
    {group(<div className="wr-stack">
      {React.cloneElement(b('页眉页脚选项','margin',furniture),{small:true})}
      <Menu title="插入对齐制表位" icon="tab" label="插入对齐制表位" className="wr-small" items={[
        ['居中对齐',align('center')],['右对齐',align('right')]]}/></div>,
      <div className="wr-stack">
        <Tick label="首页不同" checked={header.titlePage} onChange={v=>toggle('titlePage',v)}/>
        <Tick label="奇偶页不同" checked={header.evenAndOddHeaders} onChange={v=>toggle('evenAndOddHeaders',v)}/>
      </div>,<div className="wr-stack">{link('header')}{link('footer')}</div>)}
    {group(<div className="hf-distance">{Object.entries(distances).map(([k,label])=>
      <Distance key={sectionIndex+k} label={label} value={header[k]} tell={tell} commit={v=>toggle(k,v)}/>)}</div>)}
    {group(b('关闭','closeHF',exec('exitHeaderFooter')))}
  </>;
}

// Keep controls in a sibling of the rendered paper. The editable document
// must never contain toolbar labels or buttons, even during selection/copy.
export function HeaderGuide({ed,header,apply,run,pageField,numbering,furniture}){
  const viewport=document.querySelector('#mount .docx-editor__scroll-container');
  const layer=useRef();
  const {editing,sectionIndex,variant}=header;
  const numbered=!!pageNumberRange(ed);
  useLayoutEffect(()=>{
    if(!viewport)return;
    const pages=viewport.querySelector('.docx-pages'),bar=layer.current;
    if(!pages)return;
    let frame;
    function place(){
      const band=pages.querySelector('[data-docx-hf-active]');
      const sheet=band?.closest('.docx-page');
      if(!sheet){bar.hidden=true;return}
      const page=sheet.getBoundingClientRect(),rect=band.getBoundingClientRect();
      const parent=viewport.getBoundingClientRect();
      const at=editing==='header'?rect.bottom:rect.top;
      const tight=editing==='header'&&[...band.querySelectorAll('.docx-line,img')].some(node=>node.getBoundingClientRect().bottom>at-29);
      bar.toggleAttribute('data-tight',tight);
      Object.assign(bar.style,{left:page.left-parent.left+viewport.scrollLeft+'px',
        width:page.width+'px',top:at-parent.top+viewport.scrollTop+'px'});
      bar.style.setProperty('--hf-left',(rect.left-page.left)+'px');
      bar.style.setProperty('--hf-width',rect.width+'px');
      bar.style.setProperty('--hf-height',rect.height+'px');
      bar.hidden=false;
    }
    function layout(){cancelAnimationFrame(frame);frame=requestAnimationFrame(place)}
    const changes=new MutationObserver(layout);
    changes.observe(pages,{childList:true,subtree:true,attributes:true,attributeFilter:['data-docx-hf-active','style']});
    const size=new ResizeObserver(layout);
    size.observe(viewport);size.observe(pages);
    place();
    return ()=>{changes.disconnect();size.disconnect();cancelAnimationFrame(frame)};
  },[viewport,editing]);
  if(!viewport)return null;
  const remove=()=>run(()=>{
    const range=pageNumberRange(ed);
    if(!range)throw Error('请把光标放在要删除的页码旁。');
    apply('setSelection',{range});
    if(!ed.surface.deleteSelection())throw Error('此处的页码无法删除。');
    ed.focus();
  });
  const label=(variant==='default'?'':variantNames[variant])+positionNames[editing];
  const insert=[['样式与位置…',pageField('styled')],null,['当前页码',pageField('PAGE')],['总页数',pageField('NUMPAGES')],
    ['本节页数',pageField('SECTIONPAGES')],['第 X 页，共 Y 页',pageField('PAGE_X_OF_Y')],null,['页码格式…',numbering]];
  return createPortal(<div ref={layer} className={'hf-guide hf-'+editing} role="region" aria-label="页眉页脚编辑"
    onMouseDown={e=>e.preventDefault()}>
    <div className="hf-badge">{label}{sectionIndex>0?' · 第 '+(sectionIndex+1)+' 节':''}{header.inherited?' · 同前节':''}</div>
    <div className="hf-actions">
      {numbered?<><Menu title="重新编号" label="重新编号" icon="pageNum" items={[
        ['从 1 开始',()=>run(()=>apply('setPageNumbering',{scope:'section',start:1}))],
        ['续前节',sectionIndex?()=>run(()=>apply('setPageNumbering',{scope:'section',start:null})):null],
        ['设置起始页码…',numbering]]}/>
        <Menu title="页码设置" label="页码设置" icon="margin" items={[['页码格式…',numbering],null,...insert.slice(0,6)]}/>
        <button type="button" onClick={remove}><Icon name="closeHF" size={13}/>删除页码</button></>:
        <Menu title="插入页码" label="插入页码" icon="pageNum" items={insert}/>}
    </div>
    <Menu className="hf-more" title={label+'选项'} label="选项"
      items={[['页眉页脚选项…',furniture],['页码格式…',numbering],null,['关闭页眉页脚',()=>run(()=>apply('exitHeaderFooter'))]]}/>
  </div>,viewport);
}
