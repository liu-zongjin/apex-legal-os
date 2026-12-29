import React,{useState} from 'react';
import {DEFAULT_REVISION_MARKUP,resolveRevisionMarkup} from '@docx-editor.dev/core/editor';
import {Menu} from './word-home.jsx';
import {Tick} from './paragraph-settings.jsx';

const settingKey='stella.editor.markup.v1';
const defaults={author:true,date:false,time:false,lines:true};
const toggles={author:'显示修订人',date:'显示日期',time:'显示时间',lines:'显示引线'};
// The inline style and the screen placement are independent preferences.
// Keep reading the previous markup object. Never store 'hidden' over the
// user's deletion line style or include an author's name in localStorage.
function preferences(){
  try{
    const {deletionDisplay,balloons:stored,...markup}=JSON.parse(localStorage.getItem(settingKey))||{};
    const balloons={...defaults};
    for(const key of Object.keys(defaults)){
      if(typeof stored?.[key]==='boolean')balloons[key]=stored[key];
    }
    return {inline:deletionDisplay==='inline',settings:resolveRevisionMarkup(markup),balloons};
  }catch{return {inline:false,settings:DEFAULT_REVISION_MARKUP,balloons:defaults}}
}
export function useRevisionStyle(){
  const [style,set]=useState(preferences);
  const {inline,settings,balloons}=style;
  const markup=React.useMemo(()=>inline?settings:
    {...settings,deletions:{...settings.deletions,mark:'hidden'}},[inline,settings]);
  function save({inline,settings,balloons:next=balloons}){
    set({inline,settings,balloons:next});
    try{
      localStorage.setItem(settingKey,JSON.stringify({...settings,deletionDisplay:inline?'inline':'margin',balloons:next}));
      return true;
    }catch{return false}
  }
  return {inline,settings,markup,save,balloons};
}

// w:date is optional. An absent or malformed timestamp is not today's date.
export function revisionDate(value,{date,time}=defaults){
  if(!(date||time)||typeof value!=='string')return '';
  const parts=/^(\d{4})-(\d\d)-(\d\d)(?:T|$)/.exec(value);
  if(!parts)return '';
  const d=new Date(value);
  if(!Number.isFinite(d.getTime())||+parts[3]>new Date(+parts[1],+parts[2],0).getDate())return '';
  if(value.length===10)return date?value:'';
  const pad=n=>String(n).padStart(2,'0');
  return [date&&[d.getFullYear(),pad(d.getMonth()+1),pad(d.getDate())].join('-'),
    time&&pad(d.getHours())+':'+pad(d.getMinutes())].filter(Boolean).join(' ');
}

const marks={underline:'单下划线',doubleUnderline:'双下划线',strikethrough:'删除线',
  doubleStrikethrough:'双删除线',bold:'加粗',italic:'斜体',colorOnly:'仅颜色',none:'无标记'};
const lines={leftBorder:'左侧',rightBorder:'右侧',outsideBorder:'外侧',none:'无'};
const colors={byAuthor:'按作者',auto:'自动',blue:'蓝色',red:'红色',green:'绿色',teal:'青色',
  darkBlue:'深蓝',darkRed:'深红',darkGreen:'深绿',violet:'紫色',gray50:'灰色',black:'黑色'};
const fills={none:'无底色',byAuthor:'按作者',lightBlue:'淡蓝',lightYellow:'淡黄',lightGreen:'淡绿',
  lightOrange:'淡橙',lightPurple:'淡紫',gray:'浅灰',pink:'粉红'};
const labels={insertions:'插入内容',deletions:'删除内容',changedLines:'修订行',formatting:'格式修订',
  movedFrom:'移出内容',movedTo:'移入内容'};
const cells={inserted:'插入',deleted:'删除',merged:'合并',split:'拆分'};
const palette=React.createContext();
function swatch(name,tokens){
  return <i aria-hidden="true" style={{background:name==='byAuthor'?'linear-gradient(120deg,var(--kb-theme-ink) 50%,var(--apex-info,teal) 50%)':
    name==='auto'||name==='none'?'transparent':tokens[name]}}/>;
}
function Picker({label,value,options,onChange,color=false}){
  const tokens=React.useContext(palette);
  const item=(key,title)=><>{color&&swatch(key,tokens)}{title}</>;
  return <Menu className="wr-rev-picker" title={label} label={<span>{item(value,options[value]||value)}</span>}
    menuClass="wr-rev-menu" items={Object.entries(options).map(([key,title])=>[
      item(key,title),()=>onChange(key),key===value])}/>;
}

function BalloonPreview({inline,balloons,author,deletions}){
  const tokens=React.useContext(palette);
  const {color,background,mark}=deletions;
  const ink=color==='byAuthor'?'var(--kb-theme-ink)':tokens[color];
  const fill=background==='byAuthor'?'var(--kb-theme-soft)':tokens[background];
  const stamp=revisionDate('2026-03-18T09:30:00',balloons);
  return <div role="group" aria-label="删除显示预览" className="wr-rev-preview">
    <div>本合同自签署之日起生效。{inline&&<span data-mark={mark}
      style={{color:ink,backgroundColor:fill}}>详见附件。</span>}</div>
    {!inline&&<>
      <i aria-hidden="true" data-lines={balloons.lines}/>
      <div className="wr-rev-example">
        {balloons.author&&<strong>{author.trim()||'修订人'}</strong>}
        {stamp&&<time>{stamp}</time>}
        删除：详见附件。
      </div>
    </>}
  </div>;
}

const Options=React.forwardRef(function Options({ed,style},ref){
  const [author,name]=useState(()=>ed.getConfiguredAuthor()||'Stella');
  const [settings,change]=useState(style.settings);
  const [inline,embed]=useState(style.inline),[balloons,show]=useState(style.balloons);
  const [tab,choose]=useState('text'),advanced=tab==='format';
  const [tokens]=useState(()=>{
    // Dialog and menu portals sit outside the engine's colour token scope.
    const style=getComputedStyle(document.querySelector('#mount .docx-editor'));
    return Object.fromEntries(Object.keys({...colors,...fills}).map(k=>[k,style.getPropertyValue('--doc-revision-color-'+k)]));
  });
  React.useImperativeHandle(ref,()=>({
    reset(){change(DEFAULT_REVISION_MARKUP);embed(false);show(defaults)},
    commit(){
      const trimmed=author.trim();
      if(!trimmed||/[\u0000-\u001f\ufffe\uffff]/.test(trimmed))throw Error('请填写有效的修订人姓名。');
      ed.surface.flushPendingInput();
      if(trimmed!==ed.getConfiguredAuthor())ed.setAuthor(trimmed);
      return style.save({settings,inline,balloons});
    }
  }));
  function patch(field,key){
    return value=>change(prev=>({...prev,[field]:{...prev[field],[key]:value}}));
  }
  return <palette.Provider value={tokens}><section className="wr-rev-settings">
    <label>修订人<input value={author} aria-label="修订人" autoComplete="off" required maxLength={64}
      onChange={e=>name(e.target.value)}/></label>
    <p>姓名仅用于本次编辑中新加的修订和文档批注。已有署名保持不变。</p>
    <div className="wr-rev-tabs" role="group" aria-label="标记类别">
      <button type="button" aria-pressed={tab==='text'} onClick={()=>choose('text')}>文字与修订行</button>
      <button type="button" aria-pressed={advanced} onClick={()=>choose('format')}>格式、移动与表格</button>
      <button type="button" aria-pressed={tab==='margin'} onClick={()=>choose('margin')}>页边批注框</button>
    </div>
    {tab==='margin'?<>
      <fieldset>
        <legend>删除内容显示方式</legend>
        <button type="button" aria-pressed={!inline} onClick={()=>embed(false)}>页边批注框</button>
        <button type="button" aria-pressed={inline} onClick={()=>embed(true)}>嵌入正文</button>
      </fieldset>
      <div className="wr-rev-switches" role="group" aria-label="批注框显示选项">
        {Object.entries(toggles).map(([key,label])=>
          <Tick key={key} label={label} disabled={inline} checked={balloons[key]}
            onChange={value=>show(prev=>({...prev,[key]:value}))}/>)}
      </div>
      <BalloonPreview {...{inline,balloons,author}} deletions={settings.deletions}/>
      <p>这四项仅影响本机屏幕显示。打印和导出 PDF 时，页边批注框仍保留署名与引线。</p>
    </>:<>
    <div className="wr-rev-grid">
      <strong>类型</strong><strong>标记</strong><strong>颜色</strong><strong>底色</strong>
      {(advanced?['formatting','movedFrom','movedTo']:['insertions','deletions','changedLines']).map(key=>{
        const label=labels[key],style=settings[key],line=key==='changedLines';
        return <React.Fragment key={key}>
          <span>{label}</span>
          <Picker label={label+'标记'} value={style.mark} options={line?lines:marks} onChange={patch(key,'mark')}/>
          <Picker label={label+'颜色'} value={style.color} options={colors} color onChange={patch(key,'color')}/>
          {line?<span aria-hidden="true">—</span>:<Picker label={label+'底色'} value={style.background}
            options={fills} color onChange={patch(key,'background')}/>}
        </React.Fragment>;
      })}
    </div>
    {advanced&&<div className="wr-rev-cells">
      {Object.entries(cells).map(([key,title])=><div key={key}>{title}单元格
        <Picker label={title+'单元格底色'} value={settings.cells[key]} options={fills} color onChange={patch('cells',key)}/>
      </div>)}
    </div>}
    {!advanced&&!inline&&<p>删除内容当前显示在页边批注框。删除线样式将在切换到嵌入方式时生效。</p>}
    <p>标记样式仅影响本机“显示所有修订”视图，不会修改文档格式。修订行也适用于简单标记。</p>
    </>}
  </section></palette.Provider>;
});

export function revisionOptions(ed,dialog,tell,update,style){
  const ref=React.createRef();
  dialog('修订选项',<Options ref={ref} ed={ed} style={style}/>,()=>{
    const stored=ref.current.commit();
    update();
    tell(!stored?'无法保存本机偏好，本次编辑仍使用新设置。':
      ed.snapshot().reviewDisplayMode==='all-markup'?'修订选项已更新。':'修订选项已更新。选择“显示所有修订”查看标记。',false,true);
  },'确定',<button type="button" className="wr-rev-reset" onClick={()=>ref.current.reset()}>还原标记样式</button>);
}
