import React,{useEffect,useLayoutEffect,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {DocxEditor} from '@docx-editor.dev/react';
import {Icon} from './ribbon-icons.jsx';
import {FontSize} from './font-size.jsx';
import {wordList,paragraphBorders} from './word-package.js';
import './word-home.css';

const T=DocxEditor.Toolbar;
const px=n=>n+'px';
const glyph=(name,size=18)=><Icon name={name} size={size}/>;
const letter=(text,kind)=><span aria-hidden="true" className={'wh-letter wh-'+kind}>{text}</span>;
const styleName=s=>s.name.replace(/^normal$/i,'正文').replace(/^heading\s*/i,'标题 ');
export function Choice({name,label,options,value}){
  const [current,set]=useState(value??Object.keys(options)[0]);
  return <fieldset><legend>{label}</legend>{Object.entries(options).map(([v,title])=>
    <button key={v} type="button" aria-pressed={v===current} onClick={()=>set(v)}>{title}</button>)}
    <input type="hidden" name={name} value={current}/></fieldset>;
}

const underlineStyles={none:'none',single:'solid',double:'double',dotted:'dotted',dash:'dashed',wave:'wavy',thick:'solid'};
function underlineSample(type,label){
  return <>{label}<i className="wh-underline" aria-hidden="true" style={{
    textDecorationLine:type==='none'?'none':'underline',textDecorationStyle:underlineStyles[type],
    textDecorationThickness:type==='thick'?'3px':'1px'}}>　　　　　</i></>;
}
export function edgeSample(edge){
  return <i aria-hidden="true" className={'wh-edge wh-edge-'+edge}/>;
}
const shading={auto:'无颜色',F2F2F2:'浅灰',D9D9D9:'灰色',FFF2CC:'浅黄',DDEBF7:'淡蓝',E2F0D9:'浅绿',
  FCE4D6:'浅橙',F4CCCC:'浅红',E4DFEC:'浅紫',D0E9E7:'青绿',DCE6F1:'雾蓝'};
export function shadingItems(action){
  return Object.entries(shading).map(([fill,label])=>[
    <><i className="wh-swatch" aria-hidden="true" style={{background:fill==='auto'?undefined:'#'+fill}}/>{label}</>,
    action(fill)]);
}
function Action({title,icon,label,onClick,pressed,disabled,className='',children}){
  return <button type="button" className={'wh-btn '+className} aria-label={title} title={title}
    disabled={disabled} aria-pressed={pressed} onClick={onClick}>
    {icon&&<Icon name={icon} size={className==='wh-big'?23:17}/>}{label}{children}</button>;
}
export function Menu({title,icon,label,items,children,className='',ribbon=false,render,menuClass=''}){
  const [open,set]=useState(false);
  const button=useRef(),list=useRef(),keyboard=useRef(false);
  useLayoutEffect(()=>{
    if(!open)return;
    const menu=list.current,anchor=button.current;
    const rect=anchor.getBoundingClientRect();
    const gap=5;
    Object.assign(menu.style,{left:px(Math.max(gap,Math.min(rect.left,innerWidth-menu.offsetWidth-gap))),
      top:px(rect.bottom+gap),maxHeight:px(Math.max(1,innerHeight-rect.bottom-12))});
    if(keyboard.current)menu.querySelector('button:enabled')?.focus({preventScroll:true});
    const outside=e=>{if(!menu.contains(e.target)&&!anchor.contains(e.target))set(false)};
    const key=e=>{
      if(e.isComposing||['Shift','Alt','Meta','Control'].includes(e.key))return;
      if(e.key==='Tab'){anchor.focus({preventScroll:true});set(false);return}
      if(e.key==='Escape'){e.preventDefault();e.stopImmediatePropagation();set(false);if(keyboard.current)anchor.focus();return}
      const buttons=[...menu.querySelectorAll('button:enabled')],i=buttons.indexOf(document.activeElement);
      if(!buttons.length)return;
      if(!['ArrowDown','ArrowUp','ArrowLeft','ArrowRight','Home','End','Enter',' '].includes(e.key)){
        set(false);return;
      }
      e.preventDefault();e.stopImmediatePropagation();
      if(e.key==='Enter'||e.key===' '){(buttons[i]||menu.querySelector('button:enabled:hover')||buttons[0]).click();return}
      keyboard.current=true;
      const columns=Number(buttons[i]?.parentElement.dataset.columns)||1;
      const delta={ArrowDown:columns,ArrowUp:-columns,ArrowLeft:-1,ArrowRight:1};
      const next=i+delta[e.key],last=buttons.length-1;
      buttons[e.key==='Home'?0:e.key==='End'?last:i<0?(delta[e.key]>0?0:last):
        next<0?last:next>last?(i===last?0:last):next].focus();
    };
    const close=()=>set(false);
    document.addEventListener('pointerdown',outside,true);
    window.addEventListener('keydown',key,true);
    window.addEventListener('resize',close);
    const strip=anchor.closest('.wr-panel,.wh-home,.wr-tabs');
    strip?.addEventListener('scroll',close);
    window.addEventListener('blur',close);
    return ()=>{
      document.removeEventListener('pointerdown',outside,true);
      window.removeEventListener('keydown',key,true);
      window.removeEventListener('resize',close);
      strip?.removeEventListener('scroll',close);
      window.removeEventListener('blur',close);
    };
  },[open]);
  return <>
    <button type="button" ref={button} className={(ribbon?'wr-action wr-picker ':'wh-btn wh-drop ')+className} title={title} aria-label={title}
      aria-haspopup="menu" aria-expanded={open}
      onKeyDown={e=>{if(e.key==='ArrowDown'){e.preventDefault();keyboard.current=true;set(true)}}}
      onClick={e=>{keyboard.current=!e.detail;set(!open)}}>
      {icon&&<Icon name={icon} size={ribbon?21:className==='wh-big'?22:17}/>}{label}{children}
      {ribbon?<span>{title}<Icon name="down" size={12}/></span>:
        <svg width="9" height="9" aria-hidden="true" viewBox="0 0 12 12"><path d="M2 4l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.6"/></svg>}
    </button>
    {open&&createPortal(<div className={'wh-menu '+menuClass} ref={list} role="menu" aria-label={title} onMouseDown={e=>e.preventDefault()}>
      {render?render(()=>set(false)):items.map((item,i)=>item?<button type="button" key={i} role={item[2]===undefined?'menuitem':'menuitemradio'}
        tabIndex={-1} disabled={!item[1]} aria-checked={item[2]} onClick={()=>{set(false);item[1]()}}>
        <span aria-hidden="true">{item[2]?'✓':''}</span>{item[0]}</button>:<hr key={i}/>)}
    </div>,document.body)}
  </>;
}

function Gallery({ed,format,exec}){
  const loadId=ed.getDocumentHandle().loadId;
  const sorted=React.useMemo(()=>{
    const rank=s=>styleName(s)==='正文'?0:Number(/^标题\s*([1-9])$/.exec(styleName(s))?.[1]||10);
    return ed.getDocumentStyles().filter(s=>s.type==='paragraph').sort((a,b)=>rank(a)-rank(b));
  },[ed,loadId]);
  const [offset,move]=useState(0);
  const apply=s=>exec('setParagraphStyle',{styleId:s.styleId});
  const current=sorted.findIndex(s=>format.styleId===s.styleId);
  useEffect(()=>{if(current>=0)move(Math.floor(current/2)*2)},[current]);
  return <section className="wh-styles" aria-label="样式">
    <div className="wh-gallery">
      {sorted.slice(offset,offset+2).map(s=><button className="wh-sample" type="button" key={s.styleId}
        aria-pressed={s.styleId===format.styleId} title={styleName(s)} onClick={apply(s)}>{styleName(s)}</button>)}
      <div className="wh-scroll">
        <Action icon="up" title="上一组样式" disabled={!offset} onClick={()=>move(offset-2)}/>
        <Action icon="down" title="下一组样式" disabled={offset+2>=sorted.length} onClick={()=>move(offset+2)}/>
        <Menu title="全部样式" items={sorted.map(s=>[styleName(s),apply(s),s.styleId===format.styleId])}/>
      </div>
    </div>
    <Menu className="wh-big" title="样式集" icon="style" label="样式集"
      items={sorted.map(s=>[styleName(s),apply(s),s.styleId===format.styleId])}/>
  </section>;
}

export async function paste(ed,plain){
  const range=ed.getSelectionRange(), handle=ed.getDocumentHandle();
  let text='',html;
  try{
    if(!plain&&navigator.clipboard?.read){
      const [item]=await navigator.clipboard.read();
      const get=async type=>item?.types.includes(type)?(await item.getType(type)).text():'';
      [text,html]=await Promise.all([get('text/plain'),get('text/html')]);
    }else text=await navigator.clipboard.readText();
  }catch{throw Error('无法读取剪贴板，请在正文中使用 ⌘V 或 Ctrl+V。')}
  if(!text&&!html)throw Error('剪贴板中没有可粘贴的文字。');
  const now=ed.getDocumentHandle();
  const current=ed.getSelectionRange();
  if(handle.loadId!==now.loadId||handle.revision!==now.revision||!range||!current||
      ['anchor','head'].some(k=>range[k].blockId!==current[k].blockId||range[k].offset!==current[k].offset))
    throw Error('选区已变化，请重新粘贴。');
  ed.focus();
  if(!ed.exec(plain?{type:'pasteWithoutFormatting',text}:{type:'paste',text,html}).ok)
    throw Error('当前选区无法粘贴，请检查编辑模式。');
}

export function Home({ed,state,exec,run,apply,font,paragraph,size,inspect,numberingDialog,toggleFind,dialog,update,layoutCheck}){
  const format=state.formatting||{},selection=state.selectionRange;
  const painter=state.formatPainter?.mode||'off';
  const selected=!!selection&&!state.selectionCollapsed;
  const edit=command=>()=>run(()=>{
    if(!ed.snapshot().editable)throw Error('当前处于只读模式。');
    ed.focus();
    const result=command();
    update();
    return result;
  });
  const setRun=(localName,val)=>edit(()=>{
    const attributes={val:String(val)};
    if(ed.surface.setRunProperty(localName,attributes)!=null)throw Error('无法将此字符格式应用到选区。');
  });
  const setPara=(name,attrs)=>edit(()=>ed.surface.setParagraphProperty(name,attrs));
  const para=data=>exec('setParagraphFormat',data);
  const line=(rule,value)=>[rule==='multiple'?value+' 倍':(rule==='exact'?'固定值 ':'最小值 ')+value+' 磅',
    exec('setLineSpacing',{rule,value}),format.lineSpacing?.rule===rule&&format.lineSpacing?.value===value];
  const lineItems=[...[1,1.15,1.25,1.5,2,2.5,3].map(n=>line('multiple',n)),null,
    ...[20,22,24,26,28,30,32].map(n=>line('exact',n)),null,['其他行距…',paragraph]];
  const indent=[['无特殊缩进',para({indentFirstLineTwips:0})],
    ...[1,2,3,4].map(n=>['首行缩进 '+n+' 字符',para({indentFirstLineTwips:Math.round(n*size*20)})]),
    ...[1,2].map(n=>['悬挂缩进 '+n+' 字符',para({indentFirstLineTwips:-Math.round(n*size*20)})]),
    null,['段前加 6 磅',para({spaceBeforePt:(format.spaceBeforePt||0)+6})],
    ['段后加 6 磅',para({spaceAfterPt:(format.spaceAfterPt||0)+6})],['清除段前段后间距',para({spaceAfterPt:0,spaceBeforePt:0})],['段落…',paragraph]];
  const asian=[['标准字距',setRun('spacing',0)],['加宽 1 磅',setRun('spacing',20)],['紧缩 1 磅',setRun('spacing',-20)],null,
    ['字符缩放 90%',setRun('w',90)],['字符缩放 100%',setRun('w',100)],['字符缩放 110%',setRun('w',110)],null,['字体与字符间距…',font]];
  const list=[...['一、','（一）','1.','（1）'].map((label,i)=>[label+'　级别 '+(i+1),
    edit(()=>wordList(ed,{level:['one','two','three','four'][i],mode:'continue'}))]),null,
    ['法条编号…',numberingDialog],['重新编号',exec('restartListNumbering',{startAt:1})],['继续编号',exec('continueListNumbering')]];
  const borders=[['none','无边框'],['bottom','下框线'],['top','上框线'],['left','左框线'],['right','右框线'],['outside','外侧框线'],['all','所有框线']]
    .map(([key,label])=>[<>{edgeSample(key)}{label}</>,edit(()=>paragraphBorders(ed,key))]);
  function select(unit){
    return ()=>run(()=>{
      const range=ed.getSelectionRange();
      // Shift+End may include the paragraph mark and land at offset 0 of
      // the next paragraph. In that case operate on the actual selected text.
      const target=range?.head.offset===0&&range.anchor.blockId!==range.head.blockId&&
        ed.getParagraphText(range.anchor.blockId)?.text.slice(range.anchor.offset)===ed.surface.selectedText().trimEnd()
        ?range.anchor:range?.head;
      const p=target&&ed.getParagraphText(target.blockId);
      if(!p)throw Error('请先单击正文段落。');
      const end=p.text.length,i=Math.min(end,target.offset);
      let a=0,b=end;
      if(unit==='sentence'){
        const stops=/[。！？!?\n]/;
        a=Math.max(0,i-1);
        while(a>0&&!stops.test(p.text[a-1]))a--;
        b=a;
        while(b<end&&!stops.test(p.text[b]))b++;
        if(b<end)b++;
      }
      ed.focus();
      apply('setSelection',{range:{...range,anchor:{...target,offset:a},head:{...target,offset:b}}});
    });
  }
  function tabs(){
    dialog('制表位',<>
      <label>位置（厘米）<input name="distance" type="number" step=".01" min=".01" max="55" required/></label>
      <Choice name="alignment" label="对齐方式" options={{left:'左对齐',center:'居中',right:'右对齐',decimal:'小数点对齐',bar:'竖线'}}/>
      <Choice name="leader" label="前导符" options={{none:'无',dot:'……',hyphen:'----',underscore:'____',middleDot:'····'}}/>
    </>,d=>{
      const positionTwips=Math.round(+d.distance*1440/2.54);
      const tabStops=(format.tabStops||[]).filter(t=>t.positionTwips!==positionTwips);
      tabStops.push({positionTwips,alignment:d.alignment,leader:d.leader});
      apply('setParagraphFormat',{tabStops:tabStops.sort((a,b)=>a.positionTwips-b.positionTwips)});
    });
  }
  return <div className="wr-panel wh-home" onMouseDown={e=>{if(e.target.closest('button'))e.preventDefault()}}>
    <section aria-label="剪贴板">
      <Action title="格式刷" className="wh-big" icon="brush" label={painter==='locked'?'连续刷':'格式刷'}
        pressed={painter!=='off'} disabled={!state.editable} onClick={edit(()=>{if(!ed.surface.formatPainter.press())throw Error('请先选择要复制的格式。')})}/>
      <div className="wh-paste">
        <Action icon="paste" title="粘贴" disabled={!state.editable} onClick={()=>run(()=>paste(ed,false))}/>
        <Menu title="粘贴选项" label="粘贴" items={[['保留源格式',()=>run(()=>paste(ed,false))],['只粘贴文本',()=>run(()=>paste(ed,true))],null,
          ['复制格式',exec('copyFormatting')],['粘贴格式',exec('pasteFormatting')]]}/>
      </div>
      <div className="wh-column">
        <Action icon="cut" title="剪切" disabled={!selected||!state.editable} onClick={exec('cut')}/>
        <Action icon="copy" title="复制" disabled={!selected} onClick={exec('copy')}/>
      </div>
    </section>
    <section aria-label="字体" className="wh-text">
      <div className="wh-row"><T.FontFamily/><FontSize/>
        <Menu title="字符间距与缩放" label={<span className="wh-han"><small>wen</small>文</span>} items={asian}/><T.ClearFormatting icon={glyph('erase')}/></div>
      <div className="wh-row">
        <T.Bold icon={letter('B','bold')}/><T.Italic icon={letter('I','italic')}/><T.Underline icon={letter('U','under')}/>
        <Menu title="下划线样式" items={Object.entries({none:'无下划线',single:'单下划线',double:'双下划线',dotted:'点线',dash:'虚线',wave:'波浪线',thick:'粗下划线'}).map(([v,l])=>[underlineSample(v,l),setRun('u',v)])}/>
        <T.Strike icon={letter('ab','strike')}/><Menu title="删除线样式" items={[['双删除线',setRun('dstrike',1)],['取消双删除线',setRun('dstrike',0)]]}/>
        <T.Superscript icon={letter('X²','super')}/>
        <Menu title="上下标" items={[['上标',exec('toggleMark',{mark:'superscript'}),!!format.superscript],
          ['下标',exec('toggleMark',{mark:'subscript'}),!!format.subscript],['正常位置',setRun('vertAlign','baseline')]]}/>
        <Menu icon="effects" title="文字效果" items={[['全部大写',setRun('caps',1)],['取消全部大写',setRun('caps',0)],
          ['小型大写字母',setRun('smallCaps',1)],['取消小型大写字母',setRun('smallCaps',0)],null,['字体…',font]]}/>
        <T.Highlight icon={glyph('marker')}/><T.FontColor icon={letter('A','color')}/>
        <T.Link icon={glyph('link')}/>
      </div>
      <Action className="wh-launch" title="字体" icon="launch" onClick={font}/>
    </section>
    <section aria-label="段落" className="wh-paragraph">
      <div className="wh-row">
        <T.BulletList icon={glyph('bullet')}/><Menu title="项目符号样式" items={['•','○','■','◆','✓','–'].map(bullet=>[bullet+'　项目符号',edit(()=>wordList(ed,{bullet,level:'one',mode:'continue'}))])}/>
        <T.NumberedList icon={glyph('num')}/><Menu title="编号与多级列表" items={list}/>
        <T.Outdent icon={glyph('unindent')}/><T.Indent icon={glyph('indent')}/><Menu title="缩进和段间距" icon="distance" items={indent}/>
        <Menu title="文字方向与标记" icon="flow" items={[['从左向右',exec('setParagraphDirection',{direction:'ltr'})],
          ['从右向左',exec('setParagraphDirection',{direction:'rtl'})],null,['显示段落标记',exec('toggleParagraphMarks'),!!state.showParagraphMarks]]}/>
        <Menu title="制表位与标尺" icon="tab" items={[['制表位…',tabs],['清除全部制表位',para({tabStops:[]})],['切换标尺',()=>document.getElementById('rulers').click()]]}/>
      </div>
      <div className="wh-row"><T.AlignLeft icon={glyph('left')}/><T.AlignCenter icon={glyph('center')}/><T.AlignRight icon={glyph('right')}/><T.AlignJustify icon={glyph('justify')}/>
        <Action title="分散对齐" icon="tight" onClick={setPara('jc',{val:'distribute'})}/>
        <Menu title="行距" icon="lines" items={lineItems}/>
        <Menu title="底纹" icon="bucket" items={shadingItems(fill=>setPara('shd',{val:'clear',color:'auto',fill}))}/>
        <Menu title="边框" icon="borders" items={borders}/>
      </div>
      <Action className="wh-launch" title="段落" icon="launch" onClick={paragraph}/>
    </section>
    <Gallery {...{ed,format,exec}}/>
    <section className="wh-edit" aria-label="编辑">
      <div className="wh-find">
        <Action title="查找替换" icon="search" onClick={()=>toggleFind()}/>
        <Menu title="查找替换选项" label="查找替换" items={[['查找',()=>toggleFind(true)],['替换',()=>toggleFind(true,true)],['定位…',exec('openGoTo')]]}/>
      </div>
      <div className="wh-column">
        <Menu title="选择" icon="cursor" label="选择" items={[['全选',exec('selectAll')],['选择当前段落',select('paragraph')],['选择当前句子',select('sentence')],null,['定位…',exec('openGoTo')]]}/>
        <Action title="新建批注" icon="comment" label="批注" onClick={()=>inspect('新建批注')}/>
      </div>
    </section>
    <section className="wh-proof" aria-label="定稿">
      <Action title="核对排版" className="wh-big" icon="proof" label="核对排版" onClick={layoutCheck}/>
    </section>
    <section className="wh-format" aria-label="文字排版">
      <Menu title="文字排版" icon="textLayout" label="文字排版" items={[['字体…',font],['段落…',paragraph],['制表位…',tabs],['多级编号…',numberingDialog],null,
        ['段中不分页',para({keepLines:true})],['与下段同页',para({keepNext:true})],['孤行控制',para({widowControl:true})],['段前分页',para({pageBreakBefore:true})]]}/>
      <T.EditingMode/>
    </section>
  </div>;
}
