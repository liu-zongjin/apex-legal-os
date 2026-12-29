import React,{useState} from 'react';
import {findNode} from '@docx-editor.dev/core/store';
import {Menu} from './word-home.jsx';
import {tableGeometry,tableSizeRange,resizeTable} from './table-layout.js';
import {centimeters,distances,horizontal,vertical,placementPatch,readTablePosition} from './table-position.js';
import './table-design.css';

const tabs={table:'表格',position:'表格定位',size:'行和列',alt:'替代文字'};
const anchors={margin:'页边距',page:'页面'};
const alignment={left:'左对齐',center:'居中',right:'右对齐'};

function sizeSummary(widths,heights,range){
  const label=(bounds,count,unit)=>!bounds?count+' '+unit:
    '第 '+(bounds.from+1)+(bounds.from===bounds.to?'':'–'+(bounds.to+1))+' '+unit;
  const measure=(values,bounds,scale)=>{
    const from=bounds?.from??0,to=bounds?.to??values.length-1;
    const value=centimeters(values[from]*scale);
    for(let i=from+1;i<=to;i++)if(centimeters(values[i]*scale)!==value)return '多种尺寸';
    return value+'（当前）';
  };
  return {
    label:label(range?.rows,heights.size,'行')+' · '+label(range?.columns,widths.length,'列'),
    height:measure([...heights.values()],range?.rows,20),
    width:measure(widths,range?.columns,1)
  };
}

function Properties({initial,tab,measured,scope,local,whole}){
  const [active,show]=useState(tab);
  const [data,set]=useState(initial);
  const [error,warn]=useState('');
  const size=data.wholeTable?whole:local;
  const change=(name,value)=>set(previous=>{
    const next={...previous,[name]:value};
    // In a paragraph, vertical alignment keywords resolve to zero offset.
    // The editable position is the distance from the anchor paragraph.
    if(name==='yAnchor'&&value==='text')next.yMode='offset';
    if(name==='wrap'&&value&&!previous.wrap&&!initial.wrap&&previous.xMode===initial.xMode)
      next.xMode=Object.hasOwn(alignment,previous.align)?previous.align:'left';
    return next;
  });
  function switchTab(event,key,enableWrap=false){
    // Partial numbers such as "1e" have an empty value but are not blank.
    // Do not discard the browser's pending input by unmounting the field.
    const invalid=event.currentTarget.form.querySelector('input:invalid');
    if(invalid){
      warn(invalid.getAttribute('aria-label')+'应在 '+invalid.min+' 至 '+invalid.max+' 之间。');
      invalid.focus();
      return;
    }
    warn('');
    if(enableWrap)change('wrap',true);
    show(key);
  }
  const number=(name,label,min=0,disabled=false,placeholder='保持原值')=>
    <label>{label}<input type="number" name={name} aria-label={label} min={min} max="55.88" step="any"
      placeholder={placeholder} value={data[name]} disabled={disabled}
      onChange={e=>change(name,e.target.value)}/></label>;
  const menu=(name,title,options,disabled=false)=><Menu disabled={disabled} title={title} label={options[data[name]]||'保持原值'}
    items={Object.entries(options).map(([value,text])=>[text,()=>change(name,value),data[name]===value])}/>;
  function axis(key,title,modes,relative){
    const offset=data[key+'Mode']==='offset';
    return <div className="wt-axis">
      <strong>{title}</strong>
      {menu(key+'Mode',title+'定位方式',modes,key==='y'&&data.yAnchor==='text'&&offset)}
      {number(key,title+'位置（厘米）',-55.88,!offset)}
      {menu(key+'Anchor',title+'相对于',{text:relative,...anchors})}
    </div>;
  }
  const wrap=<fieldset><legend>文字环绕</legend>
    <button type="button" aria-pressed={!data.wrap} onClick={()=>change('wrap',false)}>无</button>
    <button type="button" aria-pressed={data.wrap} onClick={()=>change('wrap',true)}>环绕</button>
    {active==='table'&&<button type="button" onClick={e=>switchTab(e,'position',true)}>定位…</button>}
  </fieldset>;
  return <div className="wt-properties" onInput={()=>warn('')}>
    <input type="hidden" name="tableSettings" value={JSON.stringify(data)}/>
    <div className="wt-tabs">{Object.entries(tabs).map(([key,title])=>
      <button key={key} type="button" aria-pressed={active===key} onClick={e=>switchTab(e,key)}>{title}</button>)}</div>
    {active==='table'&&<>
      <div className="wt-pair">
        {number('width','表宽（厘米）',0.01,false,measured+'（当前）')}
        {number('indent','左缩进（厘米）',-55.88,data.wrap||data.align!=='left')}
      </div>
      <fieldset><legend>表格对齐</legend>{Object.entries(alignment).map(([value,text])=>
        <button key={value} type="button" aria-pressed={data.wrap?data.xMode===value:data.align===value}
          onClick={()=>change(data.wrap?'xMode':'align',value)}>{text}</button>)}</fieldset>
      {wrap}
      <small>{data.wrap?'在“表格定位”中设置基准、偏移及正文间距。':'左缩进适用于左对齐表格。更改表宽将按比例调整各列。'}</small>
    </>}
    {active==='position'&&<>
      {wrap}
      {data.wrap?<>
        <div className="wt-axis"><span/><span>对齐方式</span><span>绝对位置（厘米）</span><span>相对于</span></div>
        {axis('x','水平',horizontal,'栏')}
        {axis('y','垂直',vertical,'段落')}
        <strong>距正文（厘米）</strong>
        <div className="wt-pair">{Object.entries(distances).map(([name,title])=>
          <div key={name}>{number(name,title)}</div>)}</div>
        <div className="wt-pair">
          <label><input type="checkbox" checked={data.yAnchor==='text'}
            onChange={e=>change('yAnchor',e.target.checked?'text':'margin')}/>随文字移动</label>
          <label><input type="checkbox" checked={data.overlap}
            onChange={e=>change('overlap',e.target.checked)}/>允许重叠</label>
        </div>
      </>:<small>选择“环绕”后可相对页面、页边距、栏或段落定位表格。</small>}
    </>}
    {active==='size'&&<>
      <fieldset><legend>应用范围</legend>
        {local&&<button type="button" aria-pressed={!data.wholeTable} onClick={()=>change('wholeTable',false)}>{scope}</button>}
        <button type="button" aria-pressed={data.wholeTable} onClick={()=>change('wholeTable',true)}>整张表格</button>
      </fieldset>
      <strong aria-live="polite">{size.label}</strong>
      <div className="wt-pair">
        {number('rowHeight','最小行高（厘米）',0.04,false,size.height)}
        {number('columnWidth','列宽（厘米）',0.53,false,size.width)}
      </div>
      <small>每行、每列分别应用填写的尺寸，留空保持原值。行高可随内容增加。</small>
    </>}
    {active==='alt'&&<>
      <label>标题<input name="caption" maxLength={253} value={data.caption} onChange={e=>change('caption',e.target.value)}/></label>
      <label>说明<textarea name="description" rows={4} value={data.description} onChange={e=>change('description',e.target.value)}/></label>
      <small>简要说明表格的内容和用途，方便使用屏幕阅读器的人理解。</small>
    </>}
    {(data.columnWidth||data.width)&&<small role="status">
      {data.columnWidth?'设置列宽会固定整表布局，未选中的列保留当前显示宽度。':'设置表宽会固定整表布局，并按比例调整各列。'}
    </small>}
    {error&&<small role="alert">{error}</small>}
  </div>;
}

export function openTableProperties(ed,dialog,update,tab='table'){
  const surface=ed.surface;
  surface.flushPendingInput();
  const geometry=tableGeometry(ed);
  const {tableId,widths,heights,selection}=geometry;
  const part=surface.session.partFor(surface.storyScope()),table=part&&findNode(part,tableId);
  if(table?.kind!=='table')throw Error('请将光标放在表格中。');
  const range=tableSizeRange(geometry);
  const local=range&&sizeSummary(widths,heights,range),whole=sizeSummary(widths,heights);
  const initial={...readTablePosition(table),wholeTable:!local};
  const measured=centimeters(widths.reduce((a,b)=>a+b,0));
  const {revision,loadId}=ed.getDocumentHandle();
  dialog('表格属性',<Properties {...{initial,measured,local,whole}} scope={selection?'所选行列':'当前行列'}
    tab={Object.hasOwn(tabs,tab)?tab:'table'}/>,fields=>{
    const current=ed.getDocumentHandle();
    if(current.revision!==revision||current.loadId!==loadId)throw Error('文档已变化，请重新打开表格属性。');
    const data=JSON.parse(fields.tableSettings);
    const {align,width,rowHeight,columnWidth}=data;
    resizeTable(ed,'properties',{tableId,width,rowHeight,columnWidth,range,wholeTable:data.wholeTable,
      align:!data.wrap&&align!==initial.align?align:undefined,placement:placementPatch(initial,data)});
    update();
  });
}
