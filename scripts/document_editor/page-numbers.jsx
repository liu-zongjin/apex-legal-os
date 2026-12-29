import React,{useState} from 'react';
import {openSlot,pageNumberRange,pageSlot,positionNames,variantNames} from './header-fields.js';
import './page-numbers.css';

// Use the same sequence for the miniature sheet and the editable Word fields.
// Never type a physical page number into the story.
const styles={
  plain:['PAGE'],dash:['– ','PAGE',' –'],wide:['— ','PAGE',' —'],
  page:['第','PAGE','页'],total:['PAGE_X_OF_Y'],fraction:['PAGE',' / ','NUMPAGES'],
  section:['PAGE',' / ','SECTIONPAGES']
};
function sample(style,n){
  const fields={PAGE:n,NUMPAGES:12,SECTIONPAGES:5,PAGE_X_OF_Y:'第'+n+'页，共12页'};
  return styles[style].map(s=>fields[s]??s).join('');
}
const placements={left:'左侧',center:'居中',right:'右侧',outside:'双面外侧',inside:'双面内侧'};
function side(key,even){
  if(key==='outside')return even?'left':'right';
  if(key==='inside')return even?'right':'left';
  return key;
}

function PageStyle({slot,sections}){
  const [position,choose]=useState(slot.editing||'footer');
  const [align,place]=useState('center');
  const [style,change]=useState('plain');
  const mirror=side(align,true)!==align;
  const linked=sections[slot.sectionIndex]?.[position+'s'].get(slot.variant)?.inherited;
  const duplex=slot.evenAndOddHeaders&&slot.variant!=='first';
  return <>
    <div className="wr-pair">
      <label>样式<select data-initial name="style" value={style} onChange={e=>change(e.target.value)}>
        {Object.keys(styles).map(key=><option value={key} key={key}>{sample(key,1)}{key==='section'?'（本节）':''}</option>)}
      </select></label>
      <label>插入位置<select name="position" value={position} onChange={e=>choose(e.target.value)}>
        <option value="footer">页脚</option><option value="header">页眉</option>
      </select></label>
    </div>
    <fieldset><legend>页码位置</legend>
      <div className="pn-list">
        {Object.entries(placements).map(([key,label])=>{
          const pair=key==='outside'||key==='inside';
          return <button key={key} type="button" disabled={pair&&!duplex}
            aria-pressed={align===key} onClick={()=>place(key)}>
            <span aria-hidden="true">{(pair?[2,3]:[1]).map(n=>
              <i className={'pn-sheet pn-'+position} key={n} style={{textAlign:side(key,n===2)}}>{sample(style,n)}</i>)}</span>
            {label}
          </button>;
        })}
      </div>
      <input name="align" type="hidden" value={align}/>
    </fieldset>
    <p>应用于第 {slot.sectionIndex+1} 节{mirror?'奇偶页':variantNames[slot.variant]}的{positionNames[position]}及与其链接的各节。
      {linked?'当前已链接到上一节。':''}将替换已有页码，并调整所在段落的对齐方式。</p>
    {!duplex&&<p>双面排版请先在「页眉页脚」启用奇偶页不同，再选取常规页。</p>}
  </>;
}

export function pageStyleDialog(ed,dialog,check,update){
  const slot=pageSlot(ed);
  const sections=ed.surface.session.headerFooterResolutionBySection();
  dialog('页码样式与位置',<PageStyle {...{slot,sections}}/>,({position,align,style})=>{
    const mirror=side(align,true)!==align;
    const variants=mirror?[slot.variant==='even'?'default':'even',slot.variant]:[slot.variant];
    if(mirror){
      const available=new Set();
      const pages=ed.surface.layout().pages;
      for(let i=0;i<pages.length&&available.size<2;i++){
        const {sectionIndex,sectionStart}=ed.surface.sectionAtPage(i);
        if(sectionIndex===slot.sectionIndex&&!(slot.titlePage&&sectionStart===i))
          available.add((pages[i].pageFieldSource?.pageNumber??i+1)%2);
      }
      if(available.size<2)throw Error('本节需要至少各有一张常规奇数页和偶数页，才能设置双面页码。');
    }
    const historyGroup=ed.beginHistoryGroup();
    let changed=false,split=false;
    const apply=(type,args)=>{
      if(type==='editHeaderFooter'||type==='setSelection')return check(ed.exec({type,...args}));
      const out=ed.exec({type,...args},{historyGroup});
      if(out.history?.kind==='started')changed=true;
      if(historyGroup.lastOutcome?.kind==='split')split=true;
      check(out);
    };
    try{
      for(const variant of variants){
        const active=ed.getHeaderFooterState();
        if(active?.editing!==position||active.variant!==variant||active.sectionIndex!==slot.sectionIndex)
          openSlot(ed,apply,position,{...slot,variant});
        const range=pageNumberRange(ed);
        if(range)apply('setSelection',{range});
        else{
          const selection=ed.getSelectionRange();
          const head=selection?.head;
          // Never let paste replace a selection extending into another paragraph.
          if(!head||selection.anchor.blockId!==head.blockId||ed.getParagraphText(head.blockId)?.text!=='')
            throw Error('请在空段落或已有页码旁设置样式。要保留同一行的其他内容，可直接插入当前页码。');
        }
        for(const part of styles[style]){
          if(/^[A-Z_]+$/.test(part))apply('insertPageField',{field:part});
          else apply('paste',{text:part});
        }
        apply('setAlignment',{align:side(align,variant==='even')});
      }
    }catch(error){
      historyGroup.end();
      if(changed&&!split)ed.exec({type:'undo'});
      throw error;
    }finally{
      historyGroup.end();
      update();
    }
  });
}
