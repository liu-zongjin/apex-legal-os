import React,{useState,useRef,useEffect} from 'react';
import {DocxEditor} from '@docx-editor.dev/react';
import {FontSize} from './font-size.jsx';
import {Home,Menu,Choice,paste} from './word-home.jsx';
import {createPortal} from 'react-dom';
import {Icon} from './ribbon-icons.jsx';
import {ParagraphSettings} from './paragraph-settings.jsx';
import {HeaderTools,HeaderGuide,furnitureSettings} from './header-footer.jsx';
import {pageStyleDialog} from './page-numbers.jsx';
import {openSlot} from './header-fields.js';
import {ReviewPane,wordList} from './word-review.jsx';
import {DeletionBalloons} from './deletion-balloons.jsx';
import {revisionOptions} from './revision-options.jsx';
import {useReviewLinks,NoteBadges} from './review-links.jsx';
import {FindPane} from './find-pane.jsx';
import {zoomDocument} from './article-zoom.js';
import {WordStats,countDetails} from './document-count.jsx';
import {CommandSearch,keys} from './command-search.jsx';
import {ToolStrip,useRibbonPreview} from './tool-strip.jsx';
import {trackInsertion} from './word-selection.js';
import {EditorDialog,showEditorModal} from './editor-dialog.jsx';
import {PageMenus,PageSettings,applyPageSetup} from './page-setup.jsx';
import {tocActions,TocLevel} from './toc.jsx';
import {TableMenu,tableDialog,TableFormatting,SymbolMenu,BreakMenu,PageNumberMenu,PageNumberFields,WatermarkMenu} from './insert-menus.jsx';

import {openTableProperties} from './table-position.jsx';
import {pictureSize,insertedSize} from './picture-size.jsx';
import {TableDesign} from './table-design.jsx';
import {fitLabels,resizeTable} from './table-layout.js';

const $=id=>document.getElementById(id);
const tabs=['开始','插入','页面','引用','审阅','视图','工具'];
// The first local save promotes a temporary draft without remounting the ribbon.
// Read the host's save label when the file menu opens.
function FileCommand({icon,shortcut,children}){
  return <><Icon name={icon} size={17}/>{children??$('save').textContent}
    {shortcut&&<kbd aria-hidden="true">{keys(shortcut)}</kbd>}
  </>;
}

const number=(name,label,min,max,initial='',step='any')=><label>{label}
  <input name={name} type="number" min={min} max={max} step={step} defaultValue={initial} placeholder="保持原值"/></label>;
const text=(name,label,initial='',required=true)=><label>{label}<input type="text" name={name} required={required} defaultValue={initial} maxLength={1000}/></label>;
function check(result){
  if(!result?.ok)throw Error(result?.reason&&/[\u4e00-\u9fff]/.test(result.reason)?result.reason:'当前位置无法执行该操作，请检查选区或文档保护状态。');
}
function Button({icon,label,title=label,action,small,disabled,pressed}){
  return <button type="button" className={small?'wr-small':'wr-action'} aria-pressed={pressed} disabled={disabled} onClick={action} title={title}>
    <Icon name={icon} size={small?16:21}/>{label}</button>;
}

const desktop=matchMedia('(min-width: 1030px)');
const listen=notify=>{desktop.addEventListener('change',notify);return ()=>desktop.removeEventListener('change',notify)};
const sizeSlot=<DocxEditor.Toolbar.Slot slotId="font.size"><FontSize/></DocxEditor.Toolbar.Slot>;
const applyTo=<Choice name="scope" label="应用于" options={{section:'本节',document:'整篇文档'}}/>;
export function Ribbon({ed,revisionStyle,rulers,columns,article,hasComments,tell,fail,exportCopy,proof,exportPDF,printDocument,layoutCheck,actions}){
  const wide=React.useSyncExternalStore(listen,()=>desktop.matches);
  const [tab,select]=useState('开始'),[modal,show]=useState(null),[rail,setRail]=useState(''),[fold,collapse]=useState(false);
  const review=useRef(),[session,renew]=useState(0);
  const [target,setTarget]=useState(null);
  const [reviewState,selectChange]=useState(null);
  const currentChange=reviewState?.active;
  const decisions=useRef();
  const reviewing=rail==='修订';
  function switchPane(next,target=null){
    setTarget(target);
    if(target||next==='新建批注'||next==='修订选段')renew(i=>i+1);
    setRail(next);
  }
  function inspect(next,target=null){
    if(review.current?.pending)return;
    if(review.current?.dirty){
      if(rail===next&&next==='批注')return;
      dialog('放弃未提交的内容？',<p>当前{rail==='修订选段'?'修订':'批注'}尚未提交。放弃后将无法恢复这次输入。</p>,
        ()=>switchPane(next,target),'放弃');
      restore.current.draft=document.querySelector('.wr-rail textarea');
      return;
    }
    switchPane(next,target);
    if(!next)ed.focus();
  }
  const [state,refresh]=useState(()=>ed.snapshot());
  const form=useRef(),image=useRef(),search=useRef(),find=useRef(),returnToMatch=useRef();
  const [error,warn]=useState(''),[searchOpen,showSearch]=useState(false);
  const [flags,flag]=useState({grid:false,quiet:true,focus:false});
  const focusLabel=flags.focus?'退出专注编辑':'专注编辑';
  const expand=()=>flag(f=>({...f,focus:!f.focus}));
  React.useLayoutEffect(()=>{
    const frame=window.frameElement;
    frame?.toggleAttribute('data-editor-focus',flags.focus);
    return ()=>frame?.removeAttribute('data-editor-focus');
  },[flags.focus]);
  function keepSelection(e){
    if(!e.target.closest('button'))return;
    const input=document.activeElement;
    if(input?.matches('.wr-margins input,.hf-distance input,.stella-size input'))input.blur();
    e.preventDefault();
  }
  const restore=useRef(null);
  const submitting=useRef(false);
  const format=state.formatting||{}, size=format.fontSizePt||ed.getSelectionFormatting()?.fontSizeHalfPoints/2||12;
  const tracking=state.editingMode==='suggesting';
  const showMarks=state.reviewDisplayMode==='all-markup';
  const original=state.reviewDisplayMode==='original';
  const beforeOriginal=useRef(null);
  function showReview(mode){
    return ()=>run(()=>{
      ed.surface.flushPendingInput();
      const current=ed.snapshot();
      if(current.reviewDisplayMode===mode)return;
      // Lock input before showing the rejected projection. Never let an
      // invisible insertion occur, or promote a protected source to edit.
      if(mode==='original'){
        const previous={mode:current.reviewDisplayMode,editing:current.editingMode};
        if(current.editingMode!=='viewing')check(ed.exec({type:'setEditingMode',mode:'viewing'}));
        try{check(ed.exec({type:'setReviewDisplayMode',mode}))}
        catch(err){
          if(previous.editing!=='viewing')ed.exec({type:'setEditingMode',mode:previous.editing});
          throw err;
        }
        beforeOriginal.current=previous;
        tell('正在查看修订前的原文，点击“返回编辑”退出只读预览。',false,true);
      }else{
        check(ed.exec({type:'setReviewDisplayMode',mode}));
        const previous=beforeOriginal.current;
        beforeOriginal.current=null;
        if(previous&&previous.editing!=='viewing')check(ed.exec({type:'setEditingMode',mode:previous.editing}));
      }
      update();
      ed.focus();
    });
  }
  const openRevisionOptions=()=>revisionOptions(ed,dialog,tell,update,revisionStyle);
  function deletionDisplay(inline){
    return ()=>run(async()=>{
      ed.surface.flushPendingInput();
      if(!showMarks)await showReview('all-markup')();
      if(ed.snapshot().reviewDisplayMode!=='all-markup')return;
      if(!revisionStyle.save({inline,settings:revisionStyle.settings}))
        tell('本次已切换显示方式，无法保存本机偏好。',false,true);
      ed.focus();
    });
  }
  function openDeletion({item,text}){
    if(!text||!item.ranges.length||item.ranges.some(range=>range.partName!=='/word/document.xml')){
      decisions.current?.locate(null);
      tell('此处删除不属于普通正文文字，请切换为嵌入方式核对。',false,true);
      return;
    }
    if(reviewing&&decisions.current){
      decisions.current.locate(item.address);
      return;
    }
    inspect('修订',{address:item.address});
  }
  function nextChange(direction){
    if(reviewing&&decisions.current)decisions.current.step(direction);
    else inspect('修订',{direction});
  }
  function decide(accept){
    if(reviewing)decisions.current?.decide(accept);
    else inspect('修订',{direction:1,preview:true});
  }
  function toggleTracking(){
    return run(()=>{
      ed.surface.flushPendingInput();
      if(ed.snapshot().reviewDisplayMode==='original')throw Error('请先点击“返回编辑”，再切换修订。');
      const enable=ed.snapshot().editingMode!=='suggesting';
      const limits=ed.surface.session.trackingSettings();
      if(!enable&&limits.restrictedToTrackedChanges)throw Error('文档已限制为修订模式。');
      check(ed.exec({type:'setEditingMode',mode:enable?'suggesting':'editing'}));
      if(enable)check(ed.exec({type:'setReviewDisplayMode',mode:'all-markup'}));
      ed.focus();update();
      tell(enable?'已开启修订。本次编辑中的文字增删会留下记录。':'已停止记录新修订。已有修订仍保留在文档中。',false,true);
    });
  }
  const header=ed.getHeaderFooterState()||{};
  const links=useReviewLinks(ed,article,hasComments,rail,inspect);
  const extra=state.table?'表格工具':state.image?'图片工具':null;
  const visibleTabs=[...tabs,...(header.editing?['页眉页脚']:[]),...(extra?[extra]:[]),...(state.table?['表格样式']:[])];
  const peek=useRibbonPreview(fold,!!modal||searchOpen);
  const previewTab=visibleTabs.includes(peek.preview)?peek.preview:'';
  const hidden=fold&&!previewTab;
  const active=previewTab||(visibleTabs.includes(tab)?tab:'开始');
  const categories=useRef(null);
  React.useLayoutEffect(()=>{
    const strip=categories.current;
    if(!strip||previewTab||strip.scrollWidth<=strip.clientWidth)return;
    const button=strip.querySelector('[aria-pressed=true]');
    if(!button)return;
    const bounds=strip.getBoundingClientRect(),item=button.getBoundingClientRect();
    if(item.left<bounds.left)strip.scrollLeft+=item.left-bounds.left-3;
    else if(item.right>bounds.right)strip.scrollLeft+=item.right-bounds.right+3;
  },[active,previewTab,visibleTabs.length]);
  const box=active==='页面'||active==='页眉页脚'?ed.getPageSetup():null;
  const previousTab=useRef(null);
  React.useLayoutEffect(()=>{
    if(header.editing){
      if(!previousTab.current)previousTab.current={tab,fold};
      select('页眉页脚');collapse(false);
    }else if(previousTab.current){
      select(previousTab.current.tab);collapse(previousTab.current.fold);previousTab.current=null;
    }
  },[header.editing]);
  // Word's own toolbar slots subscribe to their respective format state.
  // Moving the caret within a run need not recreate every Stella menu.
  const last=useRef();
  const update=()=>{last.current=null;refresh(ed.snapshot())};
  function selectionChanged(next){
    const f=next.formatting||{};
    const inputs=next.scope?.kind==='body'&&!next.image?[
      !!next.table,next.table?.blockId,next.table?.rowCount,next.table?.columnCount,
      next.selectionRange?.head.blockId,next.selectionCollapsed,next.page?.current,
      next.canUndo,next.canRedo,next.editingMode,next.reviewDisplayMode,next.editable,next.zoom,next.sectionBreak,
      next.formatPainter?.mode,next.showParagraphMarks,f.fontFamily,f.fontSizePt,
      f.styleId,f.subscript,f.superscript,f.spaceBeforePt,f.spaceAfterPt,
      f.lineSpacing?.rule,f.lineSpacing?.value
    ]:null;
    if(inputs&&last.current&&inputs.every((v,i)=>v===last.current[i]))return;
    last.current=inputs;
    refresh(next);
  }
  const run=async fn=>{try{await fn()}catch(e){fail(e)}};
  function apply(type,args={}){
    check(ed.exec({type,...args}));
    update();
  }
  function exec(type,args){return ()=>run(()=>{ed.focus();apply(type,args)})}
  React.useImperativeHandle(actions,()=>({font,paragraph,pageSetup,comment:()=>inspect('新建批注'),
    table:()=>ed.getSelectedTable()?{fit,tableProperties,tableDesign,exec}:null,
    beforeOriginal:()=>beforeOriginal.current,
    home:()=>{select('开始');collapse(false)},review:()=>review.current}));
  function dialog(title,fields,accept,confirm='确定',options=null){
    warn('');
    restore.current={loadId:ed.getDocumentHandle().loadId,pin:ed.retainSelection()};
    show({title,fields,accept,confirm,options});
  }
  function dismiss(accepted=false){
    if(submitting.current)return;
    // A command can move the caret (e.g. inserting a table). Read the latest
    // model selection before WebKit moves native focus to the first paragraph.
    const saved=restore.current;
    const range=saved?.loadId===ed.getDocumentHandle().loadId?ed.getSelectionRange():null;
    // Release the browser's modal focus trap before restoring the Word selection.
    form.current?.close();
    show(null);
    if(saved?.pin!=null)ed.releaseSelection(saved.pin);
    restore.current=null;
    if(accepted!==true&&saved?.draft?.isConnected){
      saved.draft.focus();
      return;
    }
    ed.focus();
    // Reassert the range even when the model hasn't yet seen selectionchange.
    if(range?.scope.kind==='body')ed.exec({type:'setSelection',range});
  }
  useEffect(()=>{
    if(!modal)return;
    const target=form.current.querySelector('[data-initial]')||form.current.querySelector('input:not([type=hidden]),textarea');
    return showEditorModal(form.current,target);
  },[modal]);
  useEffect(()=>{
    const off=ed.on('selectionChange',selectionChanged);
    // Ordinary typing publishes both a change and a selection snapshot.
    // Keep the home ribbon stable until a displayed property actually changes.
    // The revision pane listens for its own invalidation. Do not rebuild
    // its cards or the whole ribbon for every keystroke in the same run.
    const changed=ed.on('change',()=>{
      if(['开始','表格工具','表格样式','审阅'].includes(tab)&&(!rail||reviewing)&&!searchOpen)selectionChanged(ed.snapshot());
      else update();
    });
    const key=e=>{
      if(e.isComposing||e.keyCode===229||e.defaultPrevented||!$('proof').hidden||$('mount').inert||form.current?.open||searchOpen)return;
      // Core TOC and alert dialogs need their own Escape and Tab handling,
      // even when they have no explicit role="dialog".
      if((!e.metaKey&&!e.ctrlKey&&e.key!=='Escape')||e.target.closest('dialog[open]'))return;
      const field=e.target.closest('input,textarea');
      if(e.key==='Escape'){
        if(e.target.closest('.wr-margins,.hf-distance,[role=menu],.stella-size,#page-picker')||
          !$('shelf').hidden||document.querySelector('.docx-editor [role=dialog],.docx-editor [role=menu],.article-context-menu'))return;
        if(field&&(!field.closest('.wr-rail')||field.closest('.wr-change-search')&&field.value))return;
        if(previewTab){e.preventDefault();e.stopPropagation();peek.dismiss();return}
        if(rail==='查找替换'&&document.querySelector('.wf-confirm'))return;
        // Leave a deliberate paper selection alone if focus already left Find.
        if(rail==='查找替换'&&e.target.closest('.wf-pane'))returnToMatch.current?.();
        if(rail){e.preventDefault();e.stopPropagation();inspect('');return}
        if(ed.getHeaderFooterState()?.editing){
          e.preventDefault();e.stopPropagation();exec('exitHeaderFooter')();return;
        }
        if(flags.focus){
          e.preventDefault();flag(f=>({...f,focus:false}));ed.focus();
        }
        return;
      }
      // Do not turn a modified confirmation keystroke into a page break in
      // the last body selection, or let the browser activate a discard button.
      if(e.code==='Enter'&&!e.target.closest('.docx-pages')){
        if(!field){e.preventDefault();e.stopPropagation()}
        return;
      }
      if(!$('shelf').hidden||e.target.closest('[role=menu], [role=dialog]'))return;
      if(field&&(!field.closest('.wf-pane')||!['KeyF','KeyH'].includes(e.code)))return;
      const actions={Slash:()=>showSearch(true),KeyF:()=>toggleFind(true),KeyH:()=>toggleFind(true,true),
        KeyG:()=>{if(!e.repeat)locate()},Enter:exec('insertBreak',{kind:'page'})};
      if(e.shiftKey&&!e.altKey&&e.code==='KeyE'){
        e.preventDefault();e.stopPropagation();
        if(!e.repeat)toggleTracking();
        return;
      }
      const fn=e.shiftKey&&!e.altKey&&e.code==='KeyM'?()=>inspect('新建批注'):!e.shiftKey&&!e.altKey&&actions[e.code];
      if(fn){e.preventDefault();e.stopPropagation();fn()}
    };
    document.addEventListener('keydown',key,true);
    return ()=>{off?.();changed?.();document.removeEventListener('keydown',key,true)};
  },[tab,rail,flags.quiet,flags.focus,searchOpen,previewTab]);
  React.useLayoutEffect(()=>{
    const el=document.querySelector('.work');
    el.dataset.wordTab=active;
    el.classList.toggle('wr-fold',hidden);
    el.classList.toggle('wr-preview',!!previewTab);
    el.classList.toggle('wr-grid',flags.grid);
    el.classList.toggle('wr-cell-guides',!!flags.cells);
    el.classList.toggle('wr-quiet',flags.quiet);
    return ()=>{delete el.dataset.wordTab;el.classList.remove('wr-fold','wr-preview','wr-grid','wr-quiet','wr-cell-guides')};
  },[active,hidden,previewTab,flags]);
  // The compact title and the ribbon share a row but live in separate roots.
  // Office availability, revision controls and the save label all change width.
  React.useLayoutEffect(()=>{
    if(!flags.quiet)return;
    const work=document.querySelector('.work');
    const sizes=new Map([
      [work.querySelector('header .bar-files'),'--wr-files-width'],
      [work.querySelector('.wr-quick'),'--wr-quick-width']
    ]);
    const observer=new ResizeObserver(entries=>{
      for(const entry of entries){
        const width=entry.borderBoxSize?.[0]?.inlineSize??entry.target.offsetWidth;
        if(width>0)work.style.setProperty(sizes.get(entry.target),Math.ceil(width)+'px');
      }
    });
    for(const element of sizes.keys())observer.observe(element,{box:'border-box'});
    return ()=>{
      observer.disconnect();
      for(const key of sizes.values())work.style.removeProperty(key);
    };
  },[flags.quiet]);
  function toggleFind(force=false,replace=false){
    if(rail==='查找替换'){
      if(force)search.current?.(replace);
      else inspect('');
      return;
    }
    const selection=ed.surface.selectedText()||'';
    find.current={replace,text:selection.length<=200&&!/[\r\n]/.test(selection)?selection.trim():''};
    inspect('查找替换');
  }
  function paragraph(start){
    const settings=React.createRef();
    dialog('段落',<ParagraphSettings ref={settings} start={start==='stops'?2:0} {...{ed,size,apply}}/>,
      ()=>settings.current.commit(),'确定',
      <button type="button" className="ps-open-stops" onClick={()=>settings.current.stops()}>制表位…</button>);
  }
  function font(){
    dialog('字体与字符间距',<>
      {text('han','中文字体',format.fontFamily||'',false)}
      {text('latin','西文字体','',false)}
      <div className="wr-pair">{number('pt','字号（磅）',1,400,'',.5)}{number('spacing','字距（磅）',-10,100)}</div>
      <p>可分别输入中文和西文字体。清空的字段沿用原格式。</p>
      </>,d=>{
        const fonts={};
        if(d.han.trim()&&d.han.trim()!==format.fontFamily)fonts.eastAsia=d.han.trim();
        if(d.latin.trim())fonts.ascii=fonts.hAnsi=d.latin.trim();
        if(Object.keys(fonts).length&&ed.surface.setRunProperty('rFonts',fonts)!==null)throw Error('无法应用字体');
        if(d.pt)apply('setMarkAttr',{mark:'fontSize',attr:'val',value:+d.pt*2});
        if(d.spacing&&ed.surface.setRunProperty('spacing',{val:Math.round(+d.spacing*20)})!==null)throw Error('无法应用字距');
      });
  }
  function pageSetup(initial){
    const box=ed.getPageSetup();
    if(!box)return;
    dialog('页面设置',<PageSettings box={box} initial={initial}/>,d=>applyPageSetup(box,d,apply),'确定',applyTo);
  }
  function furniture(){furnitureSettings(ed,dialog,apply)}
  function numbering(){
    const box=ed.getPageSetup();
    if(!box)return;
    dialog('页码格式',<PageNumberFields box={box}/>,d=>{
      const patch={};
      if(d.format)patch.format=d.format;
      if(d.startMode)patch.start=d.startMode==='link'?null:+d.start;
      if(Object.keys(patch).length)apply('setPageNumbering',{scope:d.scope,...patch});
    },'确定',applyTo);
  }
  function pageField(field){
    if(field==='styled')return ()=>run(()=>pageStyleDialog(ed,dialog,check,update));
    return ()=>run(()=>{
      if(!ed.getHeaderFooterState()?.editing)openSlot(ed,apply,'footer');
      apply('insertPageField',{field});
    });
  }
  async function photo(file){
    if(!file)return;
    if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>12*1024**2)throw Error('请使用 12 MB 以内的 PNG、JPEG 或 WebP 图片。');
    const unchanged=trackInsertion(ed),picture=new Image(),object=URL.createObjectURL(file);
    try{
      picture.src=object;await picture.decode();
      const drawingSize=insertedSize(ed.getPageSetup(),picture);
      const data=new Uint8Array(await file.arrayBuffer());
      if(!image.current?.isConnected)return;
      if(!unchanged())throw Error('文档或选区已变化，请重新插入图片。');
      check(await ed.executeImageCommand({type:'insertImage',data,mime:file.type,...drawingSize}));
      update();
    }finally{URL.revokeObjectURL(object)}
  }
  const countWords=()=>dialog('字数统计',countDetails(ed),()=>{},'关闭');
  const toc=tocActions({ed,dialog,apply,run,tell});
  const b=(label,icon,action,disabled=false,pressed)=><Button key={label} {...{label,icon,action,disabled,pressed}}/>;
  const pair=(...buttons)=><div className="wr-stack">{buttons.map(el=>React.cloneElement(el,{small:true}))}</div>;
  const group=(...items)=><div className="wr-group">{React.Children.toArray(items)}</div>;
  const section=(title,...items)=><div className="wr-group wr-section" role="group" aria-label={title}>
    {React.Children.toArray(items)}
  </div>;
  const br=kind=>exec('insertBreak',{kind});
  const insertPicture=()=>image.current.click();
  const sizePicture=()=>run(()=>pictureSize(ed,dialog,apply));
  const transform=(label,icon,action)=>b(label,icon,exec('transformImage',{action}),
    !state.image||state.image.locks.resize||state.image.locks.changeAspect||!state.editable);

  const setting=b('页面设置','paper',()=>pageSetup()), picture=b('图片','photo',insertPicture);
  const marking=b('新建批注','comment',()=>inspect('新建批注'));
  const comments=b('批注','note',()=>inspect(rail==='批注'?'':'批注'),false,rail==='批注');
  const clean=b('无批注导出','cleanCopy',()=>exportCopy(false));
  const save=b('保存','save',()=>$('save').click());
  const download=b('导出 DOCX','download',()=>exportCopy(true));
  const preview=b('定稿预览','view',proof);
  const addBookmark=()=>dialog('添加书签',text('key','书签名称'),d=>apply('insertBookmark',{name:d.key.trim()}),'添加');
  const locate=()=>$('pagination').click();
  function tableDesign(){select('表格样式');collapse(false);update()}
  function fit(mode){
    return run(()=>{resizeTable(ed,mode);ed.focus();update()});
  }
  function tableProperties(tab){
    return run(()=>openTableProperties(ed,dialog,update,tab==='position'?'position':'table'));
  }
  const tablePosition=()=>tableProperties('position');
  const bookmarks=b('书签','book',addBookmark);
  const goto=b('定位','search',locate);
  const furnitureTools=section('页眉与页脚',b('页眉','header',()=>run(()=>openSlot(ed,apply,'header'))),
    b('页脚','footer',()=>run(()=>openSlot(ed,apply,'footer'))),
    <PageNumberMenu {...{pageField,numbering}}/>,
    pair(b('页眉页脚选项','margin',furniture),b('关闭页眉页脚','no',exec('exitHeaderFooter'),!header.editing)));
  const proofTools=section('定稿与输出',preview,b('核对排版','yes',layoutCheck),b('导出 PDF','file',exportPDF));
  const numberingDialog=()=>dialog('多级编号',<>
    <Choice label="选中段落的级别" name="level" options={{one:'一、',two:'（一）',three:'1.',four:'（1）'}}/>
    <Choice label="序列" name="mode" options={{continue:'延续上文',restart:'重新编号'}}/></>,d=>wordList(ed,d));
  const styleButtons=React.useMemo(()=>ed.getDocumentStyles().filter(s=>s.type==='paragraph'&&/^(Normal|正文|Heading ?[1-3]|标题 ?[1-3])$/i.test(s.name)).slice(0,4),[ed,state.document?.loadId]);
  const compactHome=!wide&&<>
    <Menu title="剪贴板" label="剪贴板" icon="paste" items={[
      ['复制',exec('copy')],['剪切',exec('cut')],null,['粘贴',()=>run(()=>paste(ed,false))],['只粘贴文本',()=>run(()=>paste(ed,true))]]}/>
    <Menu title="排版" label="排版" icon="textLayout" items={[
      ['字体…',font],['段落…',paragraph],['制表位…',()=>paragraph('stops')],null,
      ['首行缩进 2 字符',exec('setParagraphFormat',{indentFirstLineTwips:Math.round(40*size)})],
      ['固定行距 28 磅',exec('setLineSpacing',{rule:'exact',value:28})]]}/>
    <Menu title="编号" label="编号" icon="list" items={[
      ['法条编号…',numberingDialog],['重新编号',exec('restartListNumbering',{startAt:1})],['继续编号',exec('continueListNumbering')]]}/>
    {!!styleButtons.length&&<Menu title="样式" label="样式" icon="style" items={styleButtons.map(s=>[
      s.name.replace(/^normal$/i,'正文').replace(/^heading\s*/i,'标题 '),
      exec('setParagraphStyle',{styleId:s.styleId}),format.styleId===s.styleId])}/>}
    <Menu title="编辑" label="编辑" icon="cursor" items={[
      ['查找替换',()=>toggleFind()],['全选',exec('selectAll')],null,['新建批注',()=>inspect('新建批注')]]}/>
  </>;
  const toggleQuiet=()=>flag(f=>({...f,quiet:!f.quiet}));
  const toggleCells=()=>flag(f=>({...f,cells:!f.cells}));
  const toggleGrid=()=>flag(f=>({...f,grid:!f.grid}));
  const toggleNavigator=()=>[...document.querySelectorAll('.docx-nav__toggle,.docx-nav__close')].find(el=>el.offsetWidth)?.click();
  const toggleRulers=()=>$('rulers').click();
  const chooseZoom=v=>()=>{zoomDocument(ed,v);update()};
  const hyperlink=()=>dialog('插入超链接',<>{text('url','链接地址')}{text('caption','显示文字','',false)}</>,d=>{
    if(!/^(https?:\/\/|mailto:|#)/i.test(d.url))throw Error('请输入网页、邮箱或书签链接。');
    apply('insertHyperlink',{href:d.url,...(d.caption?{text:d.caption}:{})});
  });
  const hf={ed,header,apply,run,numbering,pageField,furniture};
  const panel={
    页眉页脚:header.editing&&<HeaderTools {...hf} {...{box,exec,tell,dialog,picture,b,pair,group}}/>,
    开始:compactHome,
    插入:<>{section('页面与分节',b('分页','break',br('page')),<BreakMenu title="分节" kind={state.sectionBreak} exec={exec}/>)}
      {section('表格与对象',<TableMenu {...{exec,dialog,apply}}/>,picture,b('文本框','font',exec('insertTextBox')),<SymbolMenu exec={exec}/>)}
      {furnitureTools}
      {section('批注与链接',marking,b('超链接','link',hyperlink),bookmarks)}</>,
    页面:<>{section('纸张与边距',<PageMenus {...{box,apply,run,fail}} open={pageSetup}/>)}
      {section('分节与背景',<BreakMenu title="分隔符" kind={state.sectionBreak} exec={exec}/>,
        pair(b('下一页分节','section',br('section')),b('连续分节','file',br('sectionContinuous'))),
        <WatermarkMenu {...{ed,exec,dialog,apply}}/>)}{furnitureTools}</>,
    引用:<>{section('目录',b('插入目录','toc',toc.open),<TocLevel exec={exec}/>,
      pair(b('更新目录','refresh',toc.refresh('entire')),b('更新页码','pageNum',toc.refresh('pageNumbers'))),b('删除目录','no',toc.remove))}
      {section('注释',b('插入脚注','footnote',exec('insertNote',{noteKind:'footnote'})),b('插入尾注','endnote',exec('insertNote',{noteKind:'endnote'})))}
      {section('定位与引用',bookmarks,goto,b('超链接','link',hyperlink),b('更新所有域','field',exec('updateFields',{scope:'document'})))}</>,
    审阅:<>{section('校对',b('字数统计','stats',countWords),b('核对排版','proof',layoutCheck))}
      {section('批注与笔记',marking,comments)}
      {section('修订模式',b('修订','edit',toggleTracking,original,tracking),
        <Menu ribbon title="显示标记" icon="view" items={[
          ['显示所有修订',showReview('all-markup'),showMarks],
          ['简单标记',showReview('simple-markup'),state.reviewDisplayMode==='simple-markup'],
          ['最终状态（隐藏标记）',showReview('proposed'),state.reviewDisplayMode==='proposed'],
          ['原始状态（只读）',showReview('original'),original],null,
          ['在批注框中显示删除内容',deletionDisplay(false),!revisionStyle.inline],
          ['以嵌入方式显示删除内容',deletionDisplay(true),revisionStyle.inline]
        ]}/>,b('修订选项','style',openRevisionOptions))}
      {section('修订',b('修订选段','edit',()=>inspect('修订选段')),b('查看修订','changes',()=>inspect(reviewing?'':'修订'),false,reviewing),
        pair(b('上一处','previous',()=>nextChange(-1),reviewing&&!reviewState?.navigable),
          b('下一处','next',()=>nextChange(1),reviewing&&!reviewState?.navigable)),
        pair(b(reviewing?'接受并继续':'接受…','yes',()=>decide(true),original||reviewing&&!currentChange),
          b(reviewing?'拒绝并继续':'拒绝…','no',()=>decide(false),original||reviewing&&!currentChange)))}
      {section('副本与预览',download,clean,preview)}</>,
    视图:<>{section('工作区',
          window.frameElement&&<Button label="专注编辑" title={focusLabel} icon="expand" action={expand} pressed={flags.focus}/>,
          <Button label="精简视图" title={flags.quiet?'退出精简视图':'精简视图'} icon="view" action={toggleQuiet} pressed={flags.quiet}/>)}
      {section('文档导航',b('导航窗格','outline',toggleNavigator),goto)}
      {section('显示',b('标尺','ruler',toggleRulers,columns>1,rulers),b('段落标记','¶',exec('toggleParagraphMarks'),false,!!state.showParagraphMarks),
          b('表格虚框','table',toggleCells,false,!!flags.cells),b('网格线','grid',toggleGrid,false,flags.grid))}
      {section('缩放',<Menu ribbon icon="scale" title="显示比例" items={[
        ...[50,75,90,100,110,125,137,150,175,200].map(v=>[v+'%',chooseZoom(v/100),Math.round(ed.getZoom()*100)===v]),
        null,['双页并排',chooseZoom('multiple'),columns===2],['三页并排',chooseZoom('three'),columns===3],['自定义比例…',chooseZoom('custom')]]}/>,
        b('100%','actual',chooseZoom('reset')),b('页宽','fit',chooseZoom('pageWidth')),b('单页','single',chooseZoom('page')),
        b('多页','multiple',chooseZoom('multiple'),false,columns>1))}</>,
    工具:<>{section('文稿与副本',save,download,clean)}{proofTools}
      {section('文档工具',b('字数统计','stats',countWords),setting,comments,b('搜索功能','commands',()=>showSearch(true)))}</>,
    表格工具:<>{group(pair(b('上方插行','table',exec('insertRow',{where:'above'})),b('下方插行','table',exec('insertRow',{where:'below'}))),
      pair(b('左侧插列','column',exec('insertColumn',{where:'left'})),b('右侧插列','column',exec('insertColumn',{where:'right'}))),
      pair(b('删除行','no',exec('deleteRow')),b('删除列','no',exec('deleteColumn'))))}
      {group(b('合并单元格','table',exec('mergeCells')),b('拆分单元格','column',()=>dialog('拆分单元格',<div className="wr-pair">
        {number('cols','列数',1,32,2,1)}{number('rows','行数',1,32,1,1)}</div>,d=>apply('splitCell',{rows:+d.rows,cols:+d.cols}))))}
      {group(<TableFormatting exec={exec}/>)}
      {section('表格布局',<Menu ribbon title="自动调整" icon="fit" items={Object.entries(fitLabels).map(([mode,label])=>[label,()=>fit(mode)])}/>,
        b('重复标题行','table',exec('toggleHeaderRow')),pair(b('表格属性','table',tableProperties),b('表格定位','margin',tablePosition)))}</>,
    表格样式:<TableDesign {...{ed,exec,run}}/>,
    图片工具:<>{group(...Object.entries({inline:'嵌入型',square:'四周型',tight:'紧密型',topAndBottom:'上下型',behind:'衬于文字下方',inFront:'浮于文字上方'}).map(([target,label])=>b(label,'wrap_'+target,exec('setImageWrapType',{target}),!state.image?.canChangeWrap,state.image?.wrap===target)))}
      {group(pair(transform('向左旋转','undo','rotateCCW'),transform('向右旋转','redo','rotateCW')),
        pair(transform('水平翻转','flipH','flipH'),transform('垂直翻转','flipV','flipV')),
        b('图片大小','fit',sizePicture,!state.image?.canResize))}</>
  };
  // Only expose existing actions. In particular, a search result never
  // accepts revisions, deletes content or saves a new version implicitly.
  const commands=searchOpen&&[
    ['段落','开始','para',paragraph,'缩进 行距 段间距 分页 对齐 孤行'],
    ['页面设置','页面','margin',()=>pageSetup(),'纸张 方向 大小 页边距 横向 纵向 A4'],
    ['查找和替换','开始','search',()=>toggleFind(true,true),'搜索正文','H'],
    ['插入表格','插入','table',()=>tableDialog(dialog,apply),'行 列'],
    ...(state.table?[
      ['表格属性','表格工具','table',tableProperties,'对齐 表宽'],
      ['表格定位','表格工具','margin',tablePosition,'文字环绕 距正文 水平 垂直'],
      ['表格样式','表格工具','borders',tableDesign,'底纹 边框'],
      ...Object.entries(fitLabels).map(([mode,label])=>[label,'表格工具','fit',()=>fit(mode),'自动调整'])
    ]:[]),
    ['字体与字符间距','开始','font',font,'字号 字距','D'],
    ['新建批注','审阅','comment',()=>inspect('新建批注'),'阅读笔记 评论'],
    ['字数统计','审阅','stats',countWords,'字符 段落数 页数'],
    ['制表位','开始','tab',()=>paragraph('stops'),'对齐'],
    ['多级编号','开始','num',numberingDialog,'列表 法条'],
    ['插入超链接','插入','link',hyperlink,'网址'],
    ['添加书签','插入','book',addBookmark],
    ['定位书签','引用','book',exec('openGoTo')],
    ['插入目录','引用','toc',toc.open,'目录设置 级别 前导符 超链接'],
    ['更新目录','引用','refresh',toc.refresh('entire')],
    ['更新目录页码','引用','pageNum',toc.refresh('pageNumbers')],
    ['插入图片','插入','photo',insertPicture],
    ...(state.image?.canResize?[['图片大小','图片工具','fit',sizePicture,'纵横比 适应版心 缩放']]:[]),
    ['页眉页脚选项','页面','header',furniture,'首页不同 奇偶页 边距'],
    ['页码格式','页面','pageNum',numbering,'起始页码 重新编号'],
    ['查看批注','审阅','note',()=>inspect('批注'),'阅读笔记'],
    [tracking?'停止修订':'开启修订','审阅','edit',toggleTracking,'修订模式 跟踪更改 记录修改'],
    ['修订选项','审阅','style',openRevisionOptions,'修订人 颜色 插入 删除 标记'],
    ['修订选段','审阅','edit',()=>inspect('修订选段'),'修改'],
    ['查看修订','审阅','changes',()=>inspect('修订'),'接受 拒绝'],
    ['上一处修订','审阅','previous',()=>nextChange(-1)],
    ['下一处修订','审阅','next',()=>nextChange(1)],
    [revisionStyle.inline?'在批注框中显示删除内容':'以嵌入方式显示删除内容','审阅','changes',deletionDisplay(!revisionStyle.inline),'显示标记 删除线 页边批注框'],
    ['导航窗格','视图','outline',toggleNavigator,'大纲 标题 书签'],
    ['定位','视图','search',locate,'跳转 页码 上一页 下一页 首页 末页','G'],
    ...(columns===1?[['切换标尺','视图','ruler',toggleRulers]]:[]),
    ['表格虚框','视图','table',toggleCells,'显示 单元格 边界'],
    ['切换网格线','视图','grid',toggleGrid],
    ['切换段落标记','视图','para',exec('toggleParagraphMarks'),'编辑标记'],
    ['自定义显示比例','视图','scale',chooseZoom('custom'),'缩放 放大 缩小'],
    ['适应页宽','视图','fit',chooseZoom('pageWidth'),'缩放'],
    ['多页显示','视图','multiple',chooseZoom('multiple'),'双页 两页 并排'],
    ['三页并排','视图','multiple',chooseZoom('three'),'多页'],
    ['单页显示','视图','single',chooseZoom('page'),'缩放 整页'],
    ...(window.frameElement?[[focusLabel,'视图','expand',expand,'全屏']]:[]),
    [flags.quiet?'退出精简视图':'精简视图','视图','view',toggleQuiet],
    ['定稿预览','文件','view',proof,'预览 PDF'],
    ['打印','文件','print',printDocument,'系统打印设置','P'],
    ['导出 PDF','文件','page',exportPDF,'另存为 PDF']
  ];
  const home=wide&&active==='开始'&&!hidden;
  return <>
    {flags.focus&&createPortal(<button className="wr-workspace" aria-label="返回工作区"
      onMouseDown={keepSelection} onClick={expand}><Icon name="back" size={17}/><span>工作区</span>
    </button>,document.querySelector('.bar-identity'))}
    <DocxEditor.Toolbar preset={!wide} writeLockStatus={false} className={wide?'wr-wide':''}>
      {wide ? home && <Home {...{ed,state,exec,run,apply,font,paragraph,size,inspect,numberingDialog,toggleFind,dialog,update,layoutCheck,locate}}/> : sizeSlot}
    </DocxEditor.Toolbar>
    {createPortal(<>
    <nav className="wr-tabs" aria-label="文档功能区" onMouseDown={keepSelection}>
      <div className="wr-quick" role="group" aria-label="文件与常用编辑">
        <Menu title="文件" nativeTitle={false} label="文件" icon="menu" menuClass="wr-file-menu" items={[
          [<FileCommand icon="save" shortcut="S"/>,()=>$('save').click()],null,
          [<FileCommand icon="commands" shortcut="/">搜索功能</FileCommand>,()=>showSearch(true)],
          [<FileCommand icon="margin">页面设置…</FileCommand>,pageSetup],
          [<FileCommand icon="proof">核对排版</FileCommand>,layoutCheck],
          [<FileCommand icon="view">定稿预览</FileCommand>,proof],
          [<FileCommand icon="print" shortcut="P">打印…</FileCommand>,printDocument],null,
          [<FileCommand icon="download">导出 DOCX</FileCommand>,()=>exportCopy(true)],
          [<FileCommand icon="cleanCopy">无批注导出</FileCommand>,()=>exportCopy(false)],
          [<FileCommand icon="page">导出 PDF</FileCommand>,exportPDF],null,
          [<FileCommand icon="closeHF">关闭</FileCommand>,()=>$('close').click()]
        ]}/>
        <button type="button" className="wr-print" aria-label="打印" aria-description={'打印（'+keys('P')+'）'} onClick={printDocument}><Icon name="print" size={16}/></button>
        <button type="button" aria-label="撤销" disabled={!state.canUndo} onClick={exec('undo')}><Icon name="undo" size={17}/></button>
        <button type="button" aria-label="重做" disabled={!state.canRedo} onClick={exec('redo')}><Icon name="redo" size={17}/></button>
        {original&&<button type="button" aria-label="返回编辑" aria-description="正在查看原始状态，返回此前视图"
          className="wr-tracking" onClick={showReview(beforeOriginal.current?.mode||'all-markup')}><Icon name="back" size={15}/>返回编辑</button>}
        {tracking&&<button type="button" aria-label="停止修订" aria-description={showMarks?'修订中，点击停止记录':'修订中，标记已隐藏，点击停止记录'}
          className="wr-tracking" aria-pressed="true" onClick={toggleTracking}><Icon name="edit" size={15}/>修订中</button>}
        <button type="button" aria-label="新建批注" onClick={()=>inspect('新建批注')}><Icon name="comment" size={17}/></button>
      </div>
      <div className="wr-pages" ref={categories} role="group" aria-label="功能分类" onKeyDown={e=>{
        if(e.isComposing||e.altKey||e.metaKey||e.ctrlKey||e.shiftKey)return;
        const buttons=[...e.currentTarget.children],index=buttons.indexOf(e.target);
        const next={ArrowRight:index+1,ArrowLeft:index-1,Home:0,End:buttons.length-1}[e.key];
        if(!Number.isInteger(next))return;
        e.preventDefault();
        const button=buttons[(next+buttons.length)%buttons.length];
        button.focus({preventScroll:true});
        button.click();
      }}>
        {visibleTabs.map(title=><button key={title} type="button" aria-pressed={active===title}
          onPointerEnter={e=>peek.enter(e,title)} onPointerLeave={peek.cancel} onPointerDown={peek.cancel}
          onDoubleClick={()=>collapse(!fold)} onClick={()=>{select(title);collapse(false);update()}}>{title}</button>)}
      </div>
      <div className="wr-extra" role="group" aria-label="查找、审阅与视图">
        <button type="button" className="wc-open" aria-label="搜索功能" aria-description={'搜索功能（'+keys('/')+'）'}
          aria-haspopup="dialog" onClick={()=>showSearch(true)}>
          <Icon name="commands" size={16}/><span>搜索功能</span><kbd>{keys('/')}</kbd></button>
        <button type="button" aria-label="查找和替换" aria-pressed={rail==='查找替换'} onClick={()=>toggleFind()}>
          <Icon name="search" size={16}/><span>查找</span></button>
        <button type="button" aria-label="显示或隐藏批注" aria-pressed={rail==='批注'} onClick={()=>inspect(rail==='批注'?'':'批注')}>
          <Icon name="note" size={16}/><span>批注{links.items.length?' '+links.items.length:''}</span></button>
        {window.frameElement&&<button type="button" aria-label={focusLabel} aria-description={flags.focus?focusLabel+' (Esc)':undefined} aria-pressed={flags.focus} onClick={expand}>
          <svg width="16" height="16" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
            <path d={flags.focus?'M7 2v5H2m11-5v5h5M7 18v-5H2m11 5v-5h5':'M2 7V2h5m6 0h5v5M2 13v5h5m6 0h5v-5'}/>
          </svg><span>{focusLabel}</span></button>}
        <button type="button" className="wr-collapse" aria-label={previewTab?'固定功能区':fold?'展开功能区':'折叠功能区'}
          onClick={()=>{if(previewTab)select(previewTab);collapse(!fold)}}>
          <svg width="14" height="14" viewBox="0 0 16 16" aria-hidden="true"><path d={fold?'M3 6l5 5 5-5':'M3 10l5-5 5 5'} fill="none" stroke="currentColor" strokeWidth="1.7"/></svg></button>
      </div>
    </nav>
    {searchOpen&&<CommandSearch ed={ed} commands={commands} close={()=>showSearch(false)} tell={tell}/>}
    {!hidden&&!home&&<ToolStrip tab={active} keepSelection={keepSelection}>{panel[active]}</ToolStrip>}
    <input type="file" ref={image} hidden accept="image/png,image/jpeg,image/webp" onChange={e=>{run(()=>photo(e.target.files[0]));e.target.value=''}}/>
    {modal&&<EditorDialog className="wr-dialog" box={form} aria-label={modal.title} onCancel={e=>{e.preventDefault();dismiss()}}>
      <form noValidate onInput={()=>warn('')} onClick={e=>{if(e.target.closest('fieldset button'))warn('')}} onSubmit={async e=>{
        e.preventDefault();
        if(submitting.current)return;
        const el=e.currentTarget,invalid=el.querySelector('input:invalid,textarea:invalid');
        if(invalid){
          if(invalid.closest('[hidden]'))invalid.closest('.ps-settings')?.querySelector('[role=tab]')?.click();
          requestAnimationFrame(()=>invalid.focus());
          const label=invalid.getAttribute('aria-label');
          warn(label&&invalid.min&&invalid.max?label+'应在 '+invalid.min+' 至 '+invalid.max+' 之间。':
            '请检查所填内容是否完整，并确认数值在允许范围内。');
          return;
        }
        submitting.current=true;
        el.setAttribute('aria-busy','true');
        try{await modal.accept(Object.fromEntries(new FormData(el)))}
        catch(err){warn(err.message);return}
        finally{submitting.current=false;el.removeAttribute('aria-busy')}
        dismiss(true);
      }}>
        <div className="wr-heading"><h2>{modal.title}</h2><button type="button" aria-label="关闭对话框" onClick={dismiss}>×</button></div>
        <div className="wr-body">{modal.fields}</div>
        {error&&<p role="alert">{error}</p>}
        <footer>{modal.options}{modal.confirm!=='关闭'&&<button type="button" onClick={dismiss}>取消</button>}<button className="wr-primary">{modal.confirm}</button></footer>
      </form></EditorDialog>}
    </>,$('word-ribbon'))}
    {header.editing&&<HeaderGuide {...hf}/>}
    {showMarks&&!revisionStyle.inline&&<DeletionBalloons ed={ed} columns={columns}
      open={openDeletion} options={revisionStyle.balloons}
      current={reviewing&&currentChange?.action!=='插入'?currentChange?.addresses[0]:null}/>}
    {!header.editing&&(!rail||rail==='批注')&&<NoteBadges links={links}/>}
    {rail&&createPortal(<aside className="wr-rail" aria-label={rail}>
      <div className="wr-heading"><b>{rail}</b><button onClick={()=>inspect('')}>关闭</button></div>
      {rail==='查找替换'?<FindPane ed={ed} editingMode={state.editingMode} display={state.reviewDisplayMode}
        initial={find.current} focusTarget={search} returnToMatch={returnToMatch}/>:
        <ReviewPane {...{article,ed,rail,inspect,switchPane,tell,links,review,target,decisions,selectChange}} display={showMarks&&!revisionStyle.inline?'margin':state.reviewDisplayMode} key={rail+session}/>}
    </aside>,document.querySelector('.studio'))}
    {createPortal(<WordStats ed={ed} onClick={countWords}/>,$('word-stats'))}
  </>;
}
