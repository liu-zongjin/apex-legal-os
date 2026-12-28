import React,{useState,useRef,useEffect} from 'react';
import {DocxEditor} from '@docx-editor.dev/react';
import {FontSize} from './font-size.jsx';
import {Home,Menu,Choice,paste} from './word-home.jsx';
import {createPortal} from 'react-dom';
import {Icon} from './ribbon-icons.jsx';
import {ReviewPane,wordList} from './word-review.jsx';
import {PageMenus,PageSettings,applyPageSetup} from './page-setup.jsx';
import {TableMenu,TableFormatting,SymbolMenu,BreakMenu,PageNumberMenu,PageNumberFields,WatermarkMenu} from './insert-menus.jsx';

const $=id=>document.getElementById(id);
const tabs=['开始','插入','页面','引用','审阅','视图','工具'];
const cm=1440/2.54;
const number=(name,label,min,max,initial='',step='any')=><label>{label}
  <input name={name} type="number" min={min} max={max} step={step} defaultValue={initial} placeholder="保持原值"/></label>;
const text=(name,label,initial='',required=true)=><label>{label}<input type="text" name={name} required={required} defaultValue={initial} maxLength={1000}/></label>;
function check(result){
  if(!result?.ok)throw Error(result?.reason&&/[\u4e00-\u9fff]/.test(result.reason)?result.reason:'当前位置无法执行该操作，请检查选区或文档保护状态。');
}
function Button({icon,label,action,small,disabled,pressed}){
  return <button type="button" className={small?'wr-small':'wr-action'} aria-pressed={pressed} disabled={disabled} onClick={action} title={label}>
    <Icon name={icon} size={small?16:21}/>{label}</button>;
}

const desktop=matchMedia('(min-width: 1030px)');
const listen=notify=>{desktop.addEventListener('change',notify);return ()=>desktop.removeEventListener('change',notify)};
const sizeSlot=<DocxEditor.Toolbar.Slot slotId="font.size"><FontSize/></DocxEditor.Toolbar.Slot>;
const applyTo=<Choice name="scope" label="应用于" options={{section:'本节',document:'整篇文档'}}/>;
export function Ribbon({ed,article,tell,fail,exportCopy,proof,exportPDF,layoutCheck,actions}){
  const wide=React.useSyncExternalStore(listen,()=>desktop.matches);
  const [tab,select]=useState('开始'),[modal,show]=useState(null),[rail,inspect]=useState(''),[fold,collapse]=useState(false);
  const [state,refresh]=useState(()=>ed.snapshot());
  const form=useRef(),image=useRef(),search=useRef(),find=useRef({index:-1}),[report,reportText]=useState('');
  const [error,warn]=useState(''),[count,wordCount]=useState(null);
  const [flags,flag]=useState({grid:false,quiet:false});
  const restore=useRef(null);
  const submitting=useRef(false);
  const box=ed.getPageSetup();
  const format=state.formatting||{}, size=format.fontSizePt||ed.getSelectionFormatting()?.fontSizeHalfPoints/2||12;
  const header=ed.getHeaderFooterState()||{};
  const extra=state.table?'表格工具':state.image?'图片工具':null;
  const active=tabs.includes(tab)||tab===extra?tab:'开始';
  const update=()=>refresh(ed.snapshot());
  const run=async fn=>{try{await fn()}catch(e){fail(e)}};
  function apply(type,args={}){
    check(ed.exec({type,...args}));
    update();
  }
  function exec(type,args){return ()=>run(()=>{ed.focus();apply(type,args)})}
  React.useImperativeHandle(actions,()=>({font,pageSetup,comment:()=>inspect('新建批注')}));
  function dialog(title,fields,accept,confirm='确定',options=null){
    warn('');
    restore.current=ed.retainSelection();
    show({title,fields,accept,confirm,options});
  }
  function dismiss(){
    if(submitting.current)return;
    show(null);
    if(restore.current!=null)ed.releaseSelection(restore.current);
    restore.current=null;
    ed.focus();
  }
  useEffect(()=>{
    if(!modal)return;
    form.current.showModal();
    const target=form.current.querySelector('[data-initial]')||form.current.querySelector('input:not([type=hidden]),textarea');
    target?.focus({preventScroll:true});
  },[modal]);
  useEffect(()=>{
    const off=ed.on('selectionChange',update);
    const changed=ed.on('change',()=>{wordCount(null);update()});
    const key=e=>{
      if(e.isComposing||e.keyCode===229||e.defaultPrevented||!$('proof').hidden||$('mount').inert||form.current?.open)return;
      if(e.key==='Escape' && (rail||flags.quiet)&&!e.target.closest('.wr-margins,[role=menu]')){
        e.preventDefault();inspect('');flag(f=>({...f,quiet:false}));ed.focus();return;
      }
      if(!e.metaKey&&!e.ctrlKey)return;
      if(e.target.closest('input,textarea')&&!$('mount').contains(e.target))return;
      const actions={KeyF:()=>toggleFind(true),KeyH:()=>toggleFind(true),KeyP:proof,Enter:exec('insertBreak',{kind:'page'})};
      const fn=e.shiftKey && e.code==='KeyM'?()=>inspect('新建批注'):!e.shiftKey&&!e.altKey&&actions[e.code];
      if(fn){e.preventDefault();e.stopPropagation();fn()}
    };
    document.addEventListener('keydown',key,true);
    return ()=>{off?.();changed?.();document.removeEventListener('keydown',key,true)};
  },[rail,flags.quiet]);
  useEffect(()=>{
    const el=document.querySelector('.work');
    el.dataset.wordTab=active;
    el.classList.toggle('wr-fold',fold);
    el.classList.toggle('wr-grid',flags.grid);
    el.classList.toggle('wr-quiet',flags.quiet);
    return ()=>{delete el.dataset.wordTab;el.classList.remove('wr-fold','wr-grid','wr-quiet')};
  },[active,fold,flags]);
  function toggleFind(force=false,replace=false){
    inspect(!force&&rail==='查找替换'?'':'查找替换');
    requestAnimationFrame(()=>(replace?$('wr-replacement'):search.current)?.focus());
  }
  function match(mode){
    const query=search.current.value, value=$('wr-replacement').value;
    if(!query)return reportText('请输入要查找的内容');
    const options={matchCase:$('wr-case').checked,wholeWord:$('wr-whole').checked};
    const found=ed.findMatches(query,options);
    const last=find.current,key=JSON.stringify([query,options]),i=last.key===key?last.index:-1;
    if(!found.length)return reportText('未找到匹配项');
    let index=mode==='prev'?(i<1?found.length-1:i-1):(i+1)%found.length;
    if(mode==='all'||mode==='one'&&i>=0&&i<found.length&&last.rev===ed.getDocumentHandle().revision){
      if(mode==='all')apply('replaceAllMatches',{query,text:value,...options});
      else apply('replaceMatch',{match:found[i],text:value});
      find.current={index:-1};
      return reportText(mode==='one'?'已替换一处':'已完成替换，可撤销');
    }
    check(ed.selectMatch(found[index]));
    find.current={index,key,rev:ed.getDocumentHandle().revision};
    reportText((index+1)+' / '+found.length);
  }
  function paragraph(){
    dialog('段落',<>
      <Choice label="对齐" name="alignment" options={{'':'保持',left:'左对齐',center:'居中',right:'右对齐',justify:'两端对齐',distribute:'分散对齐'}}/>
      <div className="wr-pair">{number('left','左缩进（厘米）',-10,50)}{number('right','右缩进（厘米）',-10,50)}</div>
      <Choice label="特殊格式" name="indent" options={{'':'保持',none:'无',first:'首行',hang:'悬挂'}}/>
      {number('characters','缩进量（字符）',0,100,2)}
      <div className="wr-pair">{number('before','段前（磅）',0,1000)}{number('after','段后（磅）',0,1000)}</div>
      <Choice label="行距" name="rule" options={{'':'保持',single:'单倍行距',half:'1.5 倍行距',double:'双倍行距',atLeast:'最小值',exact:'固定值',multiple:'多倍行距'}}/>
      {number('line','行距值（倍或磅）',.1,1000)}
      <div className="wr-pair">{[['keepNext','与下段同页'],['keepLines','段中不分页'],['widowControl','孤行控制'],['pageBreakBefore','段前分页']].map(([k,l])=>
        <Choice key={k} label={l} name={k} options={{'':'保持',yes:'开',no:'关'}}/>)}</div></>,d=>{
        const data={};
        if(d.alignment&&d.alignment!=='distribute')data.alignment=d.alignment;
        if(d.indent)data.indentFirstLineTwips=d.indent==='none'?0:Math.round(20*size*(d.characters||0))*(d.indent==='hang'?-1:1);
        for(const side of ['left','right'])if(d[side])data[side==='left'?'indentLeftTwips':'indentRightTwips']=Math.round(d[side]*cm);
        if(d.before)data.spaceBeforePt=+d.before;
        if(d.after)data.spaceAfterPt=+d.after;
        const preset={single:1,half:1.5,double:2}[d.rule];
        if(preset)data.lineSpacing={rule:'multiple',value:preset};
        else if(d.rule&&d.line)data.lineSpacing={rule:d.rule,value:+d.line};
        else if(d.rule||d.line)throw Error('请选择行距类型并填写行距值。');
        for(const key of ['keepNext','keepLines','widowControl','pageBreakBefore'])if(d[key])data[key]=d[key]==='yes';
        if(Object.keys(data).length)apply('setParagraphFormat',data);
        if(d.alignment==='distribute')ed.surface.setParagraphProperty('jc',{val:'distribute'});
      });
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
    if(!box)return;
    dialog('页面设置',<PageSettings box={box} initial={initial}/>,d=>applyPageSetup(box,d,apply),'确定',applyTo);
  }
  function furniture(){
    dialog('页眉和页脚',<>
      <Choice name="titlePage" label="首页不同" value={header.titlePage?'yes':'no'} options={{yes:'是',no:'否'}}/>
      <Choice name="even" label="奇偶页不同" value={header.evenAndOddHeaders?'yes':'no'} options={{yes:'是',no:'否'}}/>
      {number('head','页眉距顶端（厘米）',0,20)}{number('foot','页脚距底端（厘米）',0,20)}
    </>,d=>apply('setHeaderFooterOptions',{titlePage:d.titlePage==='yes',evenAndOddHeaders:d.even==='yes',
      ...(d.head?{headerDistanceTwips:Math.round(d.head*cm)}:{}),...(d.foot?{footerDistanceTwips:Math.round(d.foot*cm)}:{})}));
  }
  function numbering(){
    if(!box)return;
    dialog('页码格式',<PageNumberFields box={box}/>,d=>{
      const patch={};
      if(d.format)patch.format=d.format;
      if(d.startMode)patch.start=d.startMode==='link'?null:+d.start;
      if(Object.keys(patch).length)apply('setPageNumbering',{scope:d.scope,...patch});
    },'确定',applyTo);
  }
  function pageField(field){
    return ()=>run(()=>{
      if(!ed.getHeaderFooterState()?.editing)apply('editHeaderFooter',{position:'footer'});
      apply('insertPageField',{field});
    });
  }
  async function photo(file){
    if(!file)return;
    if(!['image/jpeg','image/png','image/webp'].includes(file.type)||file.size>12*1024**2)throw Error('请使用 12 MB 以内的 PNG、JPEG 或 WebP 图片。');
    const expected=ed.getDocumentHandle(),picture=new Image(),object=URL.createObjectURL(file);
    try{
      picture.src=object;await picture.decode();
      const widthPoints=Math.min(picture.width*.75,(box.pageWidthTwips-box.marginsTwips.left-box.marginsTwips.right)/20);
      const data=new Uint8Array(await file.arrayBuffer());
      if(ed.getDocumentHandle().revision!==expected.revision)throw Error('文档已变化，请重新插入。');
      check(await ed.executeImageCommand({type:'insertImage',data,mime:file.type,widthPoints,heightPoints:widthPoints*picture.height/picture.width}));
      update();
    }finally{URL.revokeObjectURL(object)}
  }
  function countWords(){
    const plain=ed.getParagraphs().map(p=>p.acceptedText).join('\n');
    const stats={段落:plain.split('\n').length,字符数:plain.replace(/\s/g,'').length,含空格:plain.replace(/\n/g,'').length,页数:ed.getTotalPages()};
    wordCount(stats.字符数);
    dialog('字数统计',<div className="wr-count">{Object.entries(stats).map(([k,v])=><p key={k}>{k}<strong>{v}</strong></p>)}</div>,()=>{},'关闭');
  }
  const b=(label,icon,action,disabled=false)=><Button key={label} {...{label,icon,action,disabled}}/>;
  const pair=(...buttons)=><div className="wr-stack">{buttons.map(el=>React.cloneElement(el,{small:true}))}</div>;
  const group=(...items)=><div className="wr-group">{React.Children.toArray(items)}</div>;
  const br=kind=>exec('insertBreak',{kind});
  const setting=b('页面设置','paper',()=>pageSetup()), picture=b('图片','photo',()=>image.current.click());
  const marking=b('新建批注','comment',()=>inspect('新建批注'));
  const comments=b('批注','note',()=>inspect('批注'));
  const clean=b('无批注导出','download',()=>exportCopy(false));
  const save=b('保存','save',()=>$('save').click());
  const download=b('导出 DOCX','download',()=>exportCopy(true));
  const preview=b('定稿预览','print',proof);
  const bookmarks=b('书签','book',()=>dialog('添加书签',text('key','书签名称'),d=>apply('insertBookmark',{name:d.key.trim()}),'添加'));
  const goto=b('定位','search',exec('openGoTo'));
  const furnitureTools=group(b('页眉','paper',exec('editHeaderFooter',{position:'header'})),b('页脚','page',exec('editHeaderFooter',{position:'footer'})),
    <PageNumberMenu {...{pageField,numbering}}/>,
    pair(b('页眉页脚选项','margin',furniture),b('关闭页眉页脚','no',exec('exitHeaderFooter'),!header.editing)));
  const proofTools=group(preview,b('核对排版','yes',layoutCheck),b('导出 PDF','file',exportPDF));
  const numberingDialog=()=>dialog('多级编号',<>
    <Choice label="选中段落的级别" name="level" options={{one:'一、',two:'（一）',three:'1.',four:'（1）'}}/>
    <Choice label="序列" name="mode" options={{continue:'延续上文',restart:'重新编号'}}/></>,d=>wordList(ed,d));
  const lists=group(b('法条编号','list',numberingDialog),
    pair(b('重新编号','№',exec('restartListNumbering',{startAt:1})),b('继续编号','list',exec('continueListNumbering'))));
  const formats=group(b('字体','font',font),b('段落','para',paragraph),
    pair(b('首行缩进 2 字符','para',exec('setParagraphFormat',{indentFirstLineTwips:Math.round(40*size)})),b('固定行距 28 磅','ruler',exec('setLineSpacing',{rule:'exact',value:28}))));
  const searchTools=group(b('查找替换','search',()=>toggleFind()),b('全选','font',exec('selectAll')));
  const styleButtons=React.useMemo(()=>ed.getDocumentStyles().filter(s=>s.type==='paragraph'&&/^(Normal|正文|Heading ?[1-3]|标题 ?[1-3])$/i.test(s.name)).slice(0,4),[ed,state.document?.loadId]);
  const panel={
    开始:<>{group(b('复制','file',exec('copy')),b('剪切','✂',exec('cut')),b('粘贴','note',()=>run(()=>paste(ed,false))))}{formats}{lists}
      {group(...styleButtons.map(s=><button type="button" key={s.styleId} className="wr-style" aria-pressed={format.styleId===s.styleId} onClick={exec('setParagraphStyle',{styleId:s.styleId})}>{s.name.replace(/^normal$/i,'正文').replace(/^heading\s*/i,'标题 ')}</button>))}
      {searchTools}{group(marking)}</>,
    插入:<>{group(b('分页','break',br('page')),<BreakMenu title="分节" kind={state.sectionBreak} exec={exec}/>)}
      {group(<TableMenu {...{exec,dialog,apply}}/>,picture,b('文本框','font',exec('insertTextBox')),<SymbolMenu exec={exec}/>)}
      {furnitureTools}
      {group(marking,b('超链接','link',()=>dialog('插入超链接',<>{text('url','链接地址')}{text('caption','显示文字','',false)}</>,d=>{
        if(!/^(https?:\/\/|mailto:|#)/i.test(d.url))throw Error('请输入网页、邮箱或书签链接。');
        apply('insertHyperlink',{href:d.url,...(d.caption?{text:d.caption}:{})});
      })),bookmarks)}</>,
    页面:<>{group(<PageMenus {...{box,apply,run,fail}} open={pageSetup}/>)}
      {group(<BreakMenu title="分隔符" kind={state.sectionBreak} exec={exec}/>,
        pair(b('下一页分节','section',br('section')),b('连续分节','file',br('sectionContinuous'))),
        <WatermarkMenu {...{ed,exec,dialog,apply}}/>)}{furnitureTools}</>,
    引用:<>{group(b('插入目录','list',exec('insertToc')),b('更新目录','list',exec('refreshToc',{mode:'entire'})),b('更新页码','page',exec('refreshToc',{mode:'pageNumbers'})),b('删除目录','no',exec('removeToc')))}
      {group(b('插入脚注','a¹',exec('insertNote',{noteKind:'footnote'})),b('插入尾注','i.',exec('insertNote',{noteKind:'endnote'})),b('更新所有域','file',exec('updateFields',{scope:'document'})))}
      {group(bookmarks,goto)}</>,
    审阅:<>{group(b('字数统计','№',countWords),marking,comments)}
      {group(b('修订选段','edit',()=>inspect('修订选段')),b('查看修订','list',()=>inspect('修订')),b('接受','yes',()=>inspect('接受')),b('拒绝','no',()=>inspect('拒绝')))}
      {group(download,clean,preview)}</>,
    视图:<>{group(b(flags.quiet?'退出专注':'专注写作','view',()=>flag({...flags,quiet:!flags.quiet})),b('导航窗格','list',()=>[...document.querySelectorAll('.docx-nav__toggle,.docx-nav__close')].find(el=>el.offsetWidth)?.click()),goto)}
      {group(b('标尺','ruler',()=>$('rulers').click()),b('段落标记','¶',exec('toggleParagraphMarks')),b('网格线','table',()=>flag({...flags,grid:!flags.grid})))}
      {group(<Menu ribbon icon="scale" title="显示比例" items={[50,75,90,100,110,125,137,150,175,200].map(v=>
        [v+'%',()=>{ed.setZoom(v/100);update()},Math.round(state.zoom*100)===v])}/>,
        b('100%','scale',()=>ed.setZoom(1)),b('页宽','fit',()=>ed.setZoomMode({type:'fit',fit:'pageWidth',maxZoom:4})),b('单页','page',()=>ed.setZoom(Math.max(.25,Math.min(1,($('mount').clientHeight-120)/(box.pageHeightTwips/15))))))}</>,
    工具:<>{group(save,download,clean)}{proofTools}{group(b('字数统计','№',countWords),setting,comments)}</>,
    表格工具:<>{group(pair(b('上方插行','table',exec('insertRow',{where:'above'})),b('下方插行','table',exec('insertRow',{where:'below'}))),
      pair(b('左侧插列','column',exec('insertColumn',{where:'left'})),b('右侧插列','column',exec('insertColumn',{where:'right'}))),
      pair(b('删除行','no',exec('deleteRow')),b('删除列','no',exec('deleteColumn'))))}
      {group(b('合并单元格','table',exec('mergeCells')),b('拆分单元格','column',()=>dialog('拆分单元格',<div className="wr-pair">
        {number('cols','列数',1,32,2,1)}{number('rows','行数',1,32,1,1)}</div>,d=>apply('splitCell',{rows:+d.rows,cols:+d.cols}))))}
      {group(<TableFormatting exec={exec}/>)}
      {group(b('重复标题行','table',exec('toggleHeaderRow')),b('表格属性','table',()=>dialog('表格属性',<>
        <Choice label="表格对齐" name="justification" options={{'':'保持原值',left:'左对齐',center:'居中',right:'右对齐'}}/>
        {number('width','表宽（厘米）',.5,50)}</>,d=>{
          const patch={};
          if(d.justification)patch.justification=d.justification;
          if(d.width)Object.assign(patch,{width:Math.round(d.width*cm),widthType:'dxa'});
          if(Object.keys(patch).length)apply('setTableProperties',patch);
        })))}</>,
    图片工具:<>{group(...Object.entries({inline:'嵌入型',square:'四周型',tight:'紧密型',topAndBottom:'上下型',behind:'衬于文字下方',inFront:'浮于文字上方'}).map(([target,label])=>b(label,'photo',exec('setImageWrapType',{target}))))}
      {group(b('向左旋转','undo',exec('transformImage',{action:'rotateCCW'})),b('向右旋转','redo',exec('transformImage',{action:'rotateCW'})),b('图片大小','fit',()=>dialog('图片大小',<>{number('width','宽（厘米）',.1,55)}{number('height','高（厘米）',.1,55)}</>,d=>apply('setImageProperties',{...(d.width?{widthEmu:Math.round(d.width*360000)}:{}),...(d.height?{heightEmu:Math.round(d.height*360000)}:{})}))))}</>
  };
  const home=wide&&active==='开始'&&!fold;
  return <>
    <DocxEditor.Toolbar preset={!wide} writeLockStatus={false} className={wide?'wr-wide':''}>
      {wide ? home && <Home {...{ed,state,exec,run,apply,font,paragraph,size,inspect,numberingDialog,toggleFind,dialog,update,layoutCheck}}/> : sizeSlot}
    </DocxEditor.Toolbar>
    {createPortal(<>
    <nav className="wr-tabs" aria-label="文档功能区" onMouseDown={e=>e.preventDefault()}>
      <div className="wr-quick">
        <Menu title="文件" label="文件" icon="menu" items={[[article?'保存文章':'另存新版',()=>$('save').click()],
          ['导出 DOCX',()=>exportCopy(true)],['无批注导出',()=>exportCopy(false)],['导出 PDF',exportPDF],null,
          ['页面设置…',pageSetup],['定稿预览',proof],['核对排版',layoutCheck],null,['关闭',()=>$('close').click()]]}/>
        {[['save','保存',()=>$('save').click()],['print','定稿预览',proof],['undo','撤销',exec('undo')],['redo','重做',exec('redo')],['comment','新建批注',()=>inspect('新建批注')]].map(([name,title,fn])=>
          <button type="button" key={name} aria-label={title} title={title} disabled={name==='undo'?!state.canUndo:name==='redo'?!state.canRedo:false} onClick={fn}><Icon name={name} size={16}/></button>)}
      </div>
      <div className="wr-pages">{[...tabs,...(extra?[extra]:[])].map(title=><button key={title} type="button" aria-pressed={active===title} onDoubleClick={()=>collapse(!fold)} onClick={()=>{select(title);collapse(false);update()}}>{title}</button>)}</div>
      <button type="button" className="wr-collapse" aria-label={fold?'展开功能区':'折叠功能区'} onClick={()=>collapse(!fold)}>{fold?'⌄':'⌃'}</button>
    </nav>
    {!fold&&!home&&<div className="wr-panel" onMouseDown={e=>{if(e.target.closest('button'))e.preventDefault()}}>{panel[active]}</div>}
    <input type="file" ref={image} hidden accept="image/png,image/jpeg,image/webp" onChange={e=>{run(()=>photo(e.target.files[0]));e.target.value=''}}/>
    {modal&&<dialog className="wr-dialog" ref={form} aria-label={modal.title} onCancel={e=>{e.preventDefault();dismiss()}}>
      <form noValidate onInput={()=>warn('')} onClick={e=>{if(e.target.closest('fieldset button'))warn('')}} onSubmit={async e=>{
        e.preventDefault();
        if(submitting.current)return;
        const el=e.currentTarget,invalid=el.querySelector('input:invalid,textarea:invalid');
        if(invalid){invalid.focus();warn('请检查所填内容是否完整，并确认数值在允许范围内。');return}
        submitting.current=true;
        el.setAttribute('aria-busy','true');
        try{await modal.accept(Object.fromEntries(new FormData(el)))}
        catch(err){warn(err.message);return}
        finally{submitting.current=false;el.removeAttribute('aria-busy')}
        dismiss();
      }}>
        <div className="wr-heading"><h2>{modal.title}</h2><button type="button" aria-label="关闭对话框" onClick={dismiss}>×</button></div>
        <div className="wr-body">{modal.fields}</div>
        {error&&<p role="alert">{error}</p>}
        <footer>{modal.options}{modal.confirm!=='关闭'&&<button type="button" onClick={dismiss}>取消</button>}<button className="wr-primary">{modal.confirm}</button></footer>
      </form></dialog>}
    </>,$('word-ribbon'))}
    {rail&&createPortal(<aside className="wr-rail" aria-label={rail}>
      <div className="wr-heading"><b>{rail}</b><button onClick={()=>{inspect('');ed.focus()}}>关闭</button></div>
      {rail==='查找替换'?<>
        <input type="search" ref={search} aria-label="查找内容" placeholder="查找内容" onKeyDown={e=>{if(!e.isComposing&&e.key==='Enter')run(()=>match(e.shiftKey?'prev':'next'))}}/>
        <input id="wr-replacement" aria-label="替换为" placeholder="替换为"/>
        <div><label><input type="checkbox" id="wr-case"/>区分大小写</label><label><input type="checkbox" id="wr-whole"/>全字匹配</label></div>
        <div>{[['prev','上一个'],['next','下一个'],['one','替换'],['all','全部替换']].map(([mode,label])=><button key={mode} onClick={()=>run(()=>match(mode))}>{label}</button>)}</div>
        <span role="status">{report}</span></>:<ReviewPane {...{article,ed,rail,inspect,tell,fail}} key={rail}/>}
    </aside>,document.querySelector('.studio'))}
    {createPortal(<button id="wr-count" onClick={countWords}>{count==null?'字数统计':count+' 字'}</button>,$('word-stats'))}
  </>;
}
