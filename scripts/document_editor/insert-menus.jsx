import React,{useState} from 'react';
import {Menu,Choice,edgeSample,shadingItems} from './word-home.jsx';
import {formatNumFmt} from '@docx-editor.dev/core/layout';
import {Icon} from './ribbon-icons.jsx';

function Grid({choose,custom}){
  const [size,hover]=useState({cols:0,rows:0});
  return <>
    <div className="wi-caption"><b>插入表格</b>
      <output>{size.cols?size.cols+' 列 × '+size.rows+' 行':'选择行列'}</output>
    </div>
    <div className="wi-grid" data-columns="10" onMouseLeave={e=>{
      if(!e.currentTarget.contains(document.activeElement))hover({cols:0,rows:0});
    }}>
      {Array.from({length:80},(_,i)=>{
        const cols=i%10+1,rows=Math.floor(i/10)+1;
        const point=()=>hover({cols,rows});
        return <button key={i} role="menuitem" tabIndex={-1} type="button" aria-label={cols+' 列 × '+rows+' 行'}
          data-fill={cols<=size.cols&&rows<=size.rows||undefined} onFocus={point}
          onMouseMove={e=>{
            // WebKit may synthesize a hover under the stationary pointer when
            // reopening by keyboard. Keep the preview and Enter target together.
            const cell=e.currentTarget;
            if(cell.parentElement.contains(document.activeElement)){
              if(e.movementX||e.movementY)cell.focus({preventScroll:true});
            }else if(size.cols!==cols||size.rows!==rows)point();
          }}
          onClick={()=>choose({cols,rows})}/>;
      })}
    </div>
    <hr/><button type="button" role="menuitem" tabIndex={-1} onClick={custom}><Icon name="table" size={16}/>插入表格…</button>
  </>;
}
function validTable({cols,rows}){
  return Number.isInteger(+cols)&&Number.isInteger(+rows)&&+cols>=1&&+cols<=32&&+rows>=1&&+rows<=100;
}
function CustomTable(){
  const [size,set]=useState({cols:4,rows:3});
  const valid=validTable(size);
  return <>
    <div className="wi-table-preview">
      {valid&&<i style={{backgroundSize:100/size.cols+'% '+100/size.rows+'%'}}/>}
      <output aria-live="polite">{valid?size.cols+' 列 × '+size.rows+' 行':'请检查行列数'}</output>
    </div>
    <div className="wr-pair">{[['cols','列数',32],['rows','行数',100]].map(([key,label,max])=>
      <label key={key}>{label}<span className="wp-measure">
        <input name={key} type="number" value={size[key]} min="1" step="1" max={max} required aria-label={label}
          onChange={e=>set({...size,[key]:e.target.value})}/><small>1 – {max}</small>
      </span></label>)}</div>
  </>;
}
export function tableDialog(dialog,apply){
  dialog('插入表格',<CustomTable/>,d=>{
    if(!validTable(d))throw Error('请填写 1 至 32 列、1 至 100 行的整数。');
    apply('insertTable',{cols:+d.cols,rows:+d.rows});
  },'插入');
}
export function TableMenu({exec,dialog,apply}){
  return <Menu ribbon icon="table" title="表格" menuClass="wi-menu" render={close=>
    <Grid choose={size=>{close();exec('insertTable',size)()}} custom={()=>{close();tableDialog(dialog,apply)}}/>}/>;
}

export function TableFormatting({exec}){
  const border=scope=>exec('setTableBorders',scope==='none'?{scope,target:'all'}:
    {scope,spec:{style:'single',size:4,color:{kind:'auto'}}});
  return <>
    <Menu ribbon title="选择" icon="cursor" items={Object.entries({cell:'单元格',row:'行',column:'列',table:'整个表格'})
      .map(([region,label])=>['选择'+label,exec('selectTableRegion',{region})])}/>
    <Menu ribbon title="垂直对齐" icon="vertical" items={Object.entries({top:'顶端对齐',center:'垂直居中',bottom:'底端对齐'})
      .map(([alignment,label])=>[<><Icon name={'align'+alignment} size={17}/>{label}</>,exec('setTableCellVerticalAlignment',{alignment})])}/>
    <Menu ribbon title="单元格底纹" icon="bucket" items={shadingItems(fill=>
      exec('setCellFill',{color:fill==='auto'?null:{kind:'hex',value:fill}}))}/>
    <Menu ribbon title="表格边框" icon="borders" items={Object.entries({all:'所有框线',outside:'外侧框线',inside:'内部框线',
      top:'上框线',bottom:'下框线',left:'左框线',right:'右框线',none:'无边框'})
      .map(([key,label])=>[<>{edgeSample(key)}{label}</>,border(key)])}/>
  </>;
}

const symbols={
  '文书与标点':'§¶※©®™°‰·—…《》「」『』【】〔〕〖〗',
  '序号':'①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳',
  '勾选与标记':'□☑☒✓✔✗×●○◆◇■★☆▲△',
  '金额与单位':'￥¥$€£¢元㎡㎥㎝㎞㎏℃％±÷≤≥≠≈∞',
};
function Symbols({choose}){
  const [symbol,preview]=useState('§');
  return <>
    <div className="wi-caption"><b>插入符号</b><output>{symbol}　U+{symbol.codePointAt(0).toString(16).toUpperCase().padStart(4,'0')}</output></div>
    {Object.entries(symbols).map(([label,chars])=><React.Fragment key={label}>
      <small>{label}</small><div data-columns="10" className="wi-symbols" role="group" aria-label={label}>
        {[...chars].map(text=><button type="button" key={text} role="menuitem" tabIndex={-1}
          onMouseEnter={()=>preview(text)} onFocus={()=>preview(text)} onClick={()=>choose(text)}>{text}</button>)}
      </div></React.Fragment>)}
  </>;
}
export function SymbolMenu({exec}){
  return <Menu ribbon icon="Ω" title="符号" menuClass="wi-menu"
    render={close=><Symbols choose={text=>{close();exec('insertText',{text})()}}/>}/>;
}
export function BreakMenu({exec,kind,title}){
  const row=(label,description,icon)=><><Icon name={icon} size={20}/><b>{label}<small>{description}</small></b></>;
  return <Menu ribbon title={title} menuClass="wp-menu" icon={title==='分节'?'section':'break'} items={[
    [row('分页符','从下一页继续正文','break'),exec('insertBreak',{kind:'page'})],
    [row('手动换行符','在本段内另起一行','lineBreak'),exec('insertBreak',{kind:'line'})],null,
    [row('下一页分节','从新页开始独立设置版式','section'),exec('insertBreak',{kind:'section'})],
    [row('连续分节','在当前位置开始新节','file'),exec('insertBreak',{kind:'sectionContinuous'})],
    ...(kind?[null,['改为下一页分节',exec('setSectionBreakType',{breakType:'nextPage'}),kind==='nextPage'],
      ['改为连续分节',exec('setSectionBreakType',{breakType:'continuous'}),kind==='continuous'],
      ['删除当前分节符',exec('removeSectionBreak')]]:[]),
  ]}/>;
}
export function PageNumberMenu({pageField,numbering}){
  return <Menu ribbon title="页码" icon="pageNum" menuClass="wp-menu" items={[
    ['样式与位置…',pageField('styled')],null,
    ...[['PAGE','当前页码','1'],['NUMPAGES','文档总页数','12'],['SECTIONPAGES','本节总页数','3'],
      ['PAGE_X_OF_Y','当前页 / 总页数','第1页，共12页']].map(([field,label,sample])=>
      [<><i className="wi-number">{sample}</i>{label}</>,pageField(field)]),
    null,['页码格式…',numbering],
  ]}/>;
}

export function PageNumberFields({box}){
  const [start,setStart]=useState('');
  const [format,select]=useState('');
  const [first,setFirst]=useState(String(box.pageNumberStart??1));
  const from=start==='restart'?Number(first):start==='link'?1:box.pageNumberStart??1;
  const example=Number.isInteger(from)&&from>=0&&from<=9999?
    [0,1,2].map(i=>formatNumFmt(format||box.pageNumberFormat||'decimal',from+i)).join('　'):'—';
  return <>
    <Choice name="format" onChange={select} label="编号格式" options={{'':'保持原值',decimal:'1, 2, 3',lowerRoman:'i, ii, iii',
      upperRoman:'I, II, III',upperLetter:'A, B, C',lowerLetter:'a, b, c'}}/>
    <fieldset><legend>页码编排</legend>
      {Object.entries({'':'保持原值',link:'续前节',restart:'重新编号'}).map(([key,label])=>
        <button key={key} type="button" aria-pressed={key===start} onClick={()=>setStart(key)}>{label}</button>)}
      <input type="hidden" name="startMode" value={start}/>
    </fieldset>
    {start==='restart'?<label>起始页码<input name="start" type="number" min="0" max="9999" step="1" required value={first} onChange={e=>setFirst(e.target.value)}/></label>:
      <p>{start==='link'?'续接上一节的页码。':box.pageNumberStart==null?'本节沿用连续页码。':'本节起始页码为 '+box.pageNumberStart+'。'}</p>}
    <div className="pn-sample">编号示例<output>{example}</output></div>
    {start==='restart'&&<p>应用于整篇文档时，每节都从指定页码重新开始。</p>}
  </>;
}

function Watermark({original}){
  const [value,set]=useState(original?.text||'');
  const [layout,orient]=useState(original?.layout||'diagonal');
  const [opacity,shade]=useState(Math.round((original?.transparency??.5)*100));
  return <>
    <div className="wi-watermark"><span style={{opacity:1-opacity/100,transform:layout==='diagonal'?'rotate(-22deg)':'none',
      color:'#'+(original?.color||'9299a1')}}>{value}</span></div>
    <label>水印文字<input name="watermark" required maxLength={256} value={value} onChange={e=>set(e.target.value)}/></label>
    <fieldset><legend>常用水印</legend>{['草稿','内部资料','保密','仅供审阅','请勿外传'].map(s=>
      <button type="button" aria-pressed={s===value} key={s} onClick={()=>set(s)}>{s}</button>)}</fieldset>
    <fieldset><legend>方向</legend>{[['diagonal','斜向'],['horizontal','水平']].map(([key,label])=>
      <button type="button" key={key} aria-pressed={key===layout} onClick={()=>orient(key)}>{label}</button>)}
      <input type="hidden" name="layout" value={layout}/></fieldset>
    <label>透明度　{opacity}%<input name="transparency" type="range" min="0" max="100" value={opacity} onChange={e=>shade(e.target.value)}/></label>
  </>;
}
export function WatermarkMenu({ed,exec,dialog,apply}){
  return <Menu ribbon title="水印" icon="watermark" render={close=>{
    const original=ed.getWatermark();
    return <>
      <button type="button" role="menuitem" tabIndex={-1} onClick={()=>{
        close();
        dialog('文字水印',<Watermark original={original}/>,d=>{
          if(!d.watermark.trim())throw Error('请填写水印文字。');
          const base=original?.text?original:{};
          apply('setWatermark',{watermark:{...base,text:d.watermark,layout:d.layout,transparency:+d.transparency/100}});
        },original?.imageData?'替换图片水印':'确定');
      }}><Icon name="watermark" size={16}/>{original?.text?'编辑文字水印…':'添加文字水印…'}</button>
      <button type="button" role="menuitem" tabIndex={-1} disabled={!original}
        onClick={()=>{close();exec('setWatermark',{watermark:null})()}}><Icon name="no" size={16}/>删除水印</button>
    </>;
  }}/>;
}
