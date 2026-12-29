import React,{useState,useImperativeHandle,useRef} from 'react';
import {Menu} from './word-home.jsx';
import {initialParagraph,paragraphCommand,presets,unitPoints,twipsPerCm} from './paragraph-format.js';
import './paragraph-settings.css';

const alignments={left:'左对齐',center:'居中对齐',right:'右对齐',justify:'两端对齐',distribute:'分散对齐'};
const levels=Array.from({length:9},(_,i)=>[String(i),(i+1)+' 级']);
const rules={single:'单倍行距',half:'1.5 倍行距',double:'2 倍行距',atLeast:'最小值',exact:'固定值',multiple:'多倍行距'};
const tabAlign={left:'左对齐',center:'居中',right:'右对齐',decimal:'小数点对齐'};
const leaders={none:'无',dot:'……',hyphen:'----',underscore:'____',heavy:'━━━━',middleDot:'····'};
function Picker({title,value,options,set,unit=false,disabled}){
  const rows=Array.isArray(options)?options:Object.entries(options);
  return <Menu title={title} disabled={disabled} className={'ps-pick'+(unit?' ps-unit':'')}
    label={rows.find(([v])=>v===value)?.[1]||'多种格式'} menuClass="ps-list"
    items={rows.map(([v,label])=>[label,()=>set(v),v===value])}/>;
}

export function Tick({label,checked,disabled,onChange}){
  return <label className="ps-tick">
    <input type="checkbox" disabled={disabled} checked={!!checked} ref={el=>{if(el)el.indeterminate=checked==null}}
      onChange={e=>onChange(e.target.checked)}/>{label}</label>;
}

const Preview=React.memo(function Preview({draft:d,size,kinsoku,wordWrap}){
  const scale=10/size;
  const px=k=>Number(d[k])*unitPoints(d[k+'Unit'],size,d)*scale;
  const height=['exact','atLeast'].includes(d.rule)?d.line*scale:12*Number(d.line);
  const left=Math.max(-20,Math.min(140,px('left'))),right=Math.max(-20,Math.min(140,px('right')));
  const indent=Math.min(140,px('firstLine'))*(d.indent==='first'?1:d.indent==='hang'?-1:0);
  const space=key=>Math.max(0,Math.min(21,px(key)));
  return <div className="ps-sample" aria-label="段落预览">
    <div style={{direction:d.direction||'ltr'}}>
      <i/><div style={{marginInlineStart:left,marginInlineEnd:right,marginTop:space('before')+3,marginBottom:space('after')+3,
        lineHeight:Math.min(32,Math.max(10,height||12))+'px',textIndent:indent,
        textAlign:d.alignment==='distribute'?'justify':d.alignment,textAlignLast:d.alignment==='distribute'?'justify':'auto',
        lineBreak:kinsoku?'strict':'auto',wordBreak:wordWrap?'break-all':'normal'}}>
        双方应当按照约定全面履行各自的义务。履行过程中需要变更约定的，应当及时通知对方，并以书面形式确认。
      </div><i/>
    </div>
  </div>;
});

function Stops({stops,set}){
  const [pos,position]=useState(''),[align,alignment]=useState('left'),[leader,lead]=useState('none');
  const [selected,select]=useState(null);
  const twips=selected??Math.round(pos*twipsPerCm);
  const rows=stops||[];
  const pick=stop=>{
    select(stop.positionTwips);position(Number((stop.positionTwips/twipsPerCm).toFixed(3)));
    alignment(stop.alignment);lead(stop.leader||'none');
  };
  function add(){
    const stop={positionTwips:twips,alignment:align,leader};
    set([...rows.filter(t=>t.positionTwips!==twips),stop].sort((a,b)=>a.positionTwips-b.positionTwips));
    pick(stop);
  }
  return <div className="ps-stops">
    <strong>制表位</strong>
    <div className="ps-grid">
      <div className="ps-row"><span>位置（厘米）</span><input aria-label="位置（厘米）" type="number" min=".01" max="55" step="any"
        value={pos} onChange={e=>{select(null);position(e.target.value)}}/></div>
      <div className="ps-row"><span>对齐方式</span><Picker title="制表位对齐方式" options={tabAlign} value={align} set={alignment}/></div>
      <div className="ps-row"><span>前导符</span><Picker title="前导符" options={leaders} value={leader} set={lead}/></div>
      <button type="button" disabled={twips<=0||twips>31680||stops==null} onClick={add}>设置</button>
    </div>
    <div className="ps-stop-list">{rows.length ? rows.map(t=>
      <button type="button" key={t.positionTwips} aria-pressed={t.positionTwips===twips} onClick={()=>pick(t)}>
        <span>{Number((t.positionTwips/twipsPerCm).toFixed(3))} 厘米</span><span>{tabAlign[t.alignment]||'竖线'}</span><span>{leaders[t.leader]||'无'}</span>
      </button>):<p>{stops==null?'所选段落的制表位不同。可分别设置，或全部清除后统一设置。':'尚未设置自定义制表位'}</p>}</div>
    <div className="ps-row">
      <button type="button" disabled={!rows.some(t=>t.positionTwips===twips)} onClick={()=>set(rows.filter(t=>t.positionTwips!==twips))}>清除</button>
      <button type="button" onClick={()=>set([])}>全部清除</button>
    </div>
  </div>;
}

// Keep both panes mounted for validation and mixed selections. Editing a flag
// must not rewrite the type/name of every input in the hidden pane.
const Spacing=React.memo(function Spacing({draft:d,edit,size}){
  const update=changes=>edit(prev=>({...prev,...changes}));
  function change(key,v){
    if(key==='indent'){
      const value=d.firstLine||Number((2*size/unitPoints(d.firstLineUnit,size,d)).toFixed(2));
      update({indent:v,firstLine:v==='none'?0:value});
    }else if(key==='rule'){
      const multiple=v==='multiple';
      const same=multiple===!!(presets[d.rule]||d.rule==='multiple');
      update({rule:v,line:presets[v]||(same&&d.line)||(multiple?1.5:Number((size*1.5).toFixed(1)))});
    }else update({[key]:v});
  }
  const pick=(key,label,options)=><div className="ps-row"><span>{label}</span>
    <Picker title={label} options={options} value={d[key]} set={v=>change(key,v)}/></div>;
  function measure(key,label,units,min=0,max=1000,disabled=false){
    const unit=d[key+'Unit'];
    function convert(to){
      if(unit===to)return;
      const ratio=unitPoints(unit,size,d)/unitPoints(to,size,d);
      update({[key+'Unit']:to,[key]:d[key]===''?'':Number((d[key]*ratio).toFixed(3))});
    }
    return <div className="ps-row"><span>{label}</span>
      <div className="ps-value">
        <input aria-label={label} type="number" name={key} step="any" min={min} max={max} disabled={disabled}
          placeholder={disabled?'':'多种格式'} value={disabled&&key==='firstLine'?'':d[key]}
          onChange={e=>change(key,e.target.value===''?'':Number(e.target.value))}/>
        {typeof units==='string'?<small>{units}</small>:
          <Picker unit title={label+'单位'} value={unit} options={units.map(v=>[v,v])} set={convert} disabled={disabled}/>}
      </div></div>;
  }
  const tick=(k,label)=><Tick label={label} checked={d[k]} onChange={v=>change(k,v)}/>;
  const indentUnits=['字符','磅','厘米'];
  const inPoints=['exact','atLeast'].includes(d.rule);
  return <>
    <strong>常规</strong>
    <div className="ps-grid">
      {pick('alignment','对齐方式',alignments)}
      {pick('outlineLvl','大纲级别',[['9','正文文本'],...levels])}
    </div>
    <div className="ps-row ps-direction"><span>方向</span>
      {['rtl','ltr'].map(v=><label key={v} className="ps-tick"><input type="radio" name="direction" value={v}
        checked={d.direction===v} onChange={()=>change('direction',v)}/>{v==='rtl'?'从右向左':'从左向右'}</label>)}</div>
    <strong>缩进</strong>
    <div className="ps-grid">
      {measure('left','文本之前',indentUnits,-500,1584)}
      {pick('indent','特殊格式',{none:'（无）',first:'首行缩进',hang:'悬挂缩进'})}
      {measure('right','文本之后',indentUnits,-500,1584)}
      {measure('firstLine','度量值',indentUnits,0,1584,!d.indent||d.indent==='none')}
    </div>
    {tick('adjustRightInd','如果定义了文档网格，则自动调整右缩进')}
    <strong>间距</strong>
    <div className="ps-grid">
      {measure('before','段前',['磅','行'])}
      {pick('rule','行距',rules)}
      {measure('after','段后',['磅','行'])}
      {measure('line','设置值',inPoints?'磅':'倍',.01,inPoints?1584:132,!d.rule||!!presets[d.rule])}
    </div>
    {tick('snapToGrid','如果定义了文档网格，则与网格对齐')}
  </>;
});

const Flag=React.memo(function Flag({field,label,checked,edit}){
  return <Tick label={label} checked={checked} onChange={value=>edit(prev=>({...prev,[field]:value}))}/>;
});

const Pagination=React.memo(function Pagination({seed,changes,edit}){
  const d={...seed,...changes};
  const tick=(field,label)=><Flag {...{field,label,edit}} checked={d[field]}/>;
  return <>
    <strong>分页</strong>
    <div className="ps-grid">
      {tick('widowControl','孤行控制')}{tick('keepNext','与下段同页')}
      {tick('keepLines','段中不分页')}{tick('pageBreakBefore','段前分页')}
    </div>
    <strong>换行</strong>
    {tick('kinsoku','按中文习惯控制首尾字符')}
    {tick('wordWrap','允许西文在单词中间换行')}
    {tick('overflowPunct','允许标点溢出边界')}
    <strong>字符间距</strong>
    <div className="ps-grid">
      <div>
        {tick('topLinePunct','允许行首标点压缩')}
        {tick('autoSpaceDE','自动调整中文与西文的间距')}
        {tick('autoSpaceDN','自动调整中文与数字的间距')}
      </div>
      <div>
        <div className="ps-row"><span>文本对齐方式</span>
          <Picker title="文本对齐方式" value={d.textAlignment} set={textAlignment=>edit(prev=>({...prev,textAlignment}))}
            options={{auto:'自动',top:'顶端对齐',center:'居中对齐',baseline:'基线对齐',bottom:'底端对齐'}}/>
        </div>
      </div>
    </div>
    {tick('contextualSpacing','相同样式的段落间不添加间距')}
  </>;
});

export const ParagraphSettings=React.forwardRef(function ParagraphSettings({ed,size,apply,start},ref){
  const [seed]=useState(()=>initialParagraph(ed,size));
  const [d,edit]=useState(seed),[page,show]=useState(start||0);
  const root=useRef();
  const [breaks,setBreaks]=useState({});
  function go(index){
    show(index);
    root.current.closest('.wr-body').scrollTop=0;
  }
  useImperativeHandle(ref,()=>({
    stops:()=>go(2),
    commit(){
      const patch=paragraphCommand(seed,{...d,...breaks},size);
      if(patch)apply('setParagraphFormat',patch);
    }
  }));
  const pages=['缩进和间距','换行和分页',...(page===2?['制表位']:[])];
  return <div ref={root} className="ps-settings">
    <div className="ps-tabs" role="tablist" aria-label="段落选项" onKeyDown={e=>{
      if(!['ArrowRight','ArrowLeft'].includes(e.key))return;
      e.preventDefault();
      const next=page===0?1:0;
      e.currentTarget.children[next].focus();go(next);
    }}>{pages.map((title,i)=>
      <button type="button" role="tab" aria-selected={page===i} key={title}
        tabIndex={page===i?0:-1} onClick={()=>go(i)}>{title}</button>)}</div>
    <div className="ps-pane" role="tabpanel" tabIndex={-1} data-initial="" aria-label={pages[page]}>
      <div hidden={page!==0}>
        <Spacing draft={d} edit={edit} size={size}/>
      </div>
      <div hidden={page!==1}>
        <Pagination seed={seed} changes={breaks} edit={setBreaks}/>
      </div>
      {page===2 ? <Stops stops={d.tabStops} set={tabStops=>edit(prev=>({...prev,tabStops}))}/> :
        <div className="ps-preview"><strong>预览</strong><Preview draft={d} size={size} kinsoku={breaks.kinsoku??d.kinsoku} wordWrap={breaks.wordWrap??d.wordWrap}/></div>}
    </div>
  </div>;
});
