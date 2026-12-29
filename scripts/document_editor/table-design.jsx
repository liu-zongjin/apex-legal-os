import React,{useState} from 'react';
import {findNode} from '@docx-editor.dev/core/store';
import {Menu,shadingItems,edgeSample} from './word-home.jsx';
import {Icon} from './ribbon-icons.jsx';
import {presets,hex,stroke,tableStyleOps} from './table-design.js';
import './table-design.css';

const lines={single:'单实线',dashed:'虚线',dotted:'点线',double:'双实线',triple:'三实线',thick:'粗实线'};
const inks={'1E2228':'墨黑色','626971':'深灰色','ADB5BF':'浅灰色','254A75':'深蓝色','4377B6':'蓝色',
  '23776B':'青绿色','945B23':'棕色','A0342E':'朱红色','FFFFFF':'白色'};
const widths=[0.25,0.5,0.75,1,1.5,2.25,3];
const targets={all:'所有框线',outside:'外侧框线',inside:'内部框线',top:'上框线',bottom:'下框线',
  left:'左框线',right:'右框线',none:'无边框'};
function editable(ed){
  if(ed.surface?.editingMode()!=='edit')throw Error('请切换到编辑模式后再修改表格样式。');
}

// Apply an entire gallery choice as one guarded undo step. Resolve the table
// only on click and never walk into the contents of nested tables.
function applyPreset(ed,preset){
  editable(ed);
  ed.focus();
  const {surface}=ed;
  surface.flushPendingInput();
  const selected=ed.getSelectedTable();
  const scope=surface.storyScope(),part=surface.session.partFor(scope);
  const tableId=selected?.blockId,table=part&&tableId&&findNode(part,tableId);
  if(table?.kind!=='table')throw Error('请将光标放在表格中。');
  const result=surface.applyAutomationOps(()=>tableStyleOps(table,selected.rowCount,preset),scope);
  if(result.rejected)throw Error('未能应用整表样式，请检查文档保护或跨行合并的单元格。');
}

const Preview=React.memo(function Preview({preset:{ink,header,rules,frame,size}}){
  return <svg aria-hidden="true" width="56" height="36" viewBox="0 0 56 36" fill="none">
    <rect x="1" y="1" width="54" height="34" fill="#fff"/>
    {header&&<rect x="1" y="1" width="54" height="9" fill={'#'+header}/>}
    <g stroke={'#'+ink} strokeWidth={size===2?0.6:1}>
      {rules?<><path d="M1 1H55M1 35H55" strokeWidth="2"/><path d="M1 10H55"/></>:
        <><path d="M19 1V35M37 1V35M1 10H55M1 18H55M1 26H55"/>
          <rect x="1" y="1" width="54" height="34" strokeWidth={frame==='single'?2:undefined}/>
          {frame==='double'&&<rect x="3" y="3" width="50" height="30"/>}</>}
    </g>
    <path stroke="#586476" strokeOpacity=".48" d="M5 6h10M23 6h10M41 6h10M5 14h7M23 14h9M41 14h6M5 22h8M23 22h6M41 22h10M5 30h10M23 30h8M41 30h7"/>
  </svg>;
});

function Pen({style,width=1,color='currentColor'}){
  const paths={double:'M0 4H40M0 8H40',triple:'M0 3H40M0 6H40M0 9H40'};
  return <svg width="40" height="12" viewBox="0 0 40 12" aria-hidden="true">
    <path d={paths[style]||'M0 6H40'} stroke={color} strokeWidth={style==='thick'?3:width}
      strokeDasharray={style==='dashed'?'5 3':style==='dotted'?'1.5 2':undefined}/>
  </svg>;
}

export function TableDesign({ed,exec,run}){
  const [ink,setInk]=useState('1E2228'),[style,setStyle]=useState('single'),[width,setWidth]=useState(0.5);
  const apply=preset=>run(()=>applyPreset(ed,preset));
  const cellAction=(type,args)=>()=>run(()=>{editable(ed);return exec(type,args)()});
  return <>
    <div className="wr-group wr-section wt-gallery" role="group" aria-label="整表样式">
      {presets.map(preset=><button type="button" title={preset.name} aria-label={preset.name} key={preset.name}
        className="wt-tile" onClick={()=>apply(preset)}><Preview preset={preset}/></button>)}
      <Menu title="全部表格样式" className="wt-more" label={<span>整表样式</span>} render={close=>
        <div className="wt-grid" data-columns="3">
          {presets.map(preset=><button type="button" key={preset.name} tabIndex={-1} role="menuitem"
            onClick={()=>{close();apply(preset)}}><Preview preset={preset}/><span>{preset.name}</span></button>)}
        </div>}/>
    </div>
    <div className="wr-group wr-section" role="group" aria-label="单元格与底纹">
      <Menu ribbon title="选择" icon="cursor" items={Object.entries({cell:'单元格',row:'行',column:'列',table:'整个表格'})
        .map(([region,label])=>['选择'+label,exec('selectTableRegion',{region})])}/>
      <Menu ribbon title="底纹" icon="bucket" items={shadingItems(fill=>
        cellAction('setCellFill',{color:fill==='auto'?null:hex(fill)}))}/>
    </div>
    <div className="wr-group wr-section" role="group" aria-label="设置线条后从边框菜单应用">
      <div className="wr-stack wt-pen">
        <Menu title="线型" label={<><span>线型</span><Pen style={style}/></>}
          items={Object.entries(lines).map(([key,label])=>[<><Pen style={key}/>{label}</>,()=>setStyle(key),style===key])}/>
        <Menu title="线宽" label={<><span>线宽</span>{width} 磅</>}
          items={widths.map(n=>[<><Pen width={n*4/3}/>{n} 磅</>,()=>setWidth(n),width===n])}/>
      </div>
      <Menu ribbon title="线条颜色" label={<i className="wh-swatch wt-color" style={{background:'#'+ink}}/>}
        items={Object.entries(inks).map(([value,label])=>[
          <><i className="wh-swatch" aria-hidden="true" style={{background:'#'+value}}/>{label}</>,()=>setInk(value),ink===value])}/>
      <Menu ribbon title="边框" icon="borders" items={Object.entries(targets).map(([scope,label])=>
        [<>{edgeSample(scope)}{label}</>,cellAction('setTableBorders',scope==='none'?
          {scope,target:'all'}:{scope,spec:stroke(ink,width*8,style)})])}/>
    </div>
    <div className="wr-group wr-section" role="group" aria-label="整表重置">
      <button type="button" className="wr-action" title="清除整表边框和底纹" onClick={()=>apply(null)}>
        <Icon name="erase" size={21}/>清除样式
      </button>
    </div>
  </>;
}
