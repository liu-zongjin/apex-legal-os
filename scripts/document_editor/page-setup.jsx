import React,{useState} from 'react';
import {Menu} from './word-home.jsx';
import {Icon} from './ribbon-icons.jsx';

const cm=1440/2.54;
const sides={Top:'上',Bottom:'下',Left:'左',Right:'右'};
const papers={A4:[11906,16838],A3:[16838,23811],A5:[8391,11906],B5:[9978,14173],
  B4:[14173,20013],Letter:[12240,15840],Legal:[12240,20160]};
const presets={
  '普通':[2.54,2.54,3.18,3.18], '窄':[1.27,1.27,1.27,1.27],
  '适中':[2.54,2.54,1.91,1.91], '宽':[2.54,2.54,5.08,5.08],
  '公文':[3.7,3.5,2.8,2.6],
};
const orientation={portrait:'纵向',landscape:'横向'};
const round=n=>String(+(n/cm).toFixed(2));
const marginValues=box=>Object.fromEntries(Object.keys(sides).map(k=>[k,round(box.marginsTwips[k.toLowerCase()])]));
const dims=box=>[box.pageWidthTwips,box.pageHeightTwips];
const sizeName=([w,h])=>Object.keys(papers).find(k=>papers[k].every((v,i)=>Math.abs(v-[Math.min(w,h),Math.max(w,h)][i])<=2));
function orient([w,h],direction){
  return (+w>+h)===(direction==='landscape')?[w,h]:[h,w];
}
function margins(values){
  return Object.fromEntries(Object.keys(sides).map((key,i)=>['margin'+key,Math.round(values[i]*cm)]));
}

// Keep all the calculations in DOCX units. A direction-only change lets the
// engine rotate each section using its own sheet dimensions.
function geometry(box,patch){
  const direction=patch.orientation||box.orientation;
  const [w,h]=patch.pageWidth==null?orient(dims(box),direction):[patch.pageWidth,patch.pageHeight];
  const [top,bottom,left,right]=Object.keys(sides).map(k=>patch['margin'+k]??box.marginsTwips[k.toLowerCase()]);
  const inset=left+(box.gutterTwips||0),width=w-inset-right,height=h-Math.abs(top)-Math.abs(bottom);
  const valid=width>=cm&&height>=cm;
  return {w,h,top:Math.abs(top),inset,width,height,valid};
}
function validate(box,patch){
  if(!geometry(box,patch).valid)throw Error('请调整纸张或边距，正文宽度和高度均需至少 1 厘米。');
  return patch;
}

function toTwips(v,max=50,min=0){
  const n=Number(v);
  if(v===''||!Number.isFinite(n)||n<min||n>max)throw Error('请输入 '+min+' 至 '+max+' 厘米的数值。');
  return Math.round(n*cm);
}
function changes(box,form){
  const patch={};
  if(form.direction)patch.orientation=form.direction;
  if(form.paper){
    const exact=papers[form.paper];
    const reference=orient(dims(box),form.direction||box.orientation);
    const [w,h]=exact?orient(exact,form.direction):[form.width,form.height].map((v,i)=>
      v!==''&&+v===+round(reference[i])?reference[i]:toTwips(v,55,3));
    patch.pageWidth=w;
    patch.pageHeight=h;
  }
  const original=marginValues(box);
  for(const key of Object.keys(sides)){
    if(form.preset||Number(form[key])!==Number(original[key])||form[key]===''){
      patch['margin'+key]=toTwips(form[key]);
    }
  }
  return patch;
}
export function applyPageSetup(box,form,apply){
  const patch=validate(box,changes(box,form));
  if(Object.keys(patch).length)apply('setPageSetup',{scope:form.scope,...patch});
}

// The page and its printable area share the same scale, including the gutter.
function Sheet({page,large=false}){
  const {w,h,inset,top,width,height,valid}=page;
  const scale=(large?176:35)/Math.max(w,h);
  const style={width:w*scale,height:h*scale};
  return <i aria-hidden="true" className={'wp-sheet'+(large?' wp-large':'')} style={style}>
    {valid&&<i style={{left:inset*scale,top:top*scale,width:width*scale,height:height*scale}}/>}
  </i>;
}
function option(title,detail,page){
  return <><i className="wp-thumb"><Sheet page={page}/></i>
    <b><span>{title}</span><small>{detail}</small></b></>;
}
function QuickMargins({box,apply,fail}){
  const initial=marginValues(box);
  const patch=(key,value)=>validate(box,{scope:'section',['margin'+key]:toTwips(value)});
  return <div className="wr-margins">
    {Object.entries(sides).map(([key,title])=><label key={key}>{title}
      <input key={initial[key]} type="number" aria-label={title+'边距（厘米）'} defaultValue={initial[key]} step="0.01" min="0" max="50"
        onInput={e=>{
          const el=e.currentTarget;
          try{patch(key,el.value);el.setCustomValidity('')}
          catch(err){el.setCustomValidity(err.message)}
        }}
        onFocus={e=>e.target.select()} onKeyDown={e=>{
          if(e.nativeEvent.isComposing||e.keyCode===229)return;
          if(e.key==='Escape'){e.preventDefault();e.currentTarget.value=initial[key];e.currentTarget.blur()}
          if(e.key==='Enter'){e.preventDefault();e.currentTarget.blur()}
        }} onBlur={e=>{
          const el=e.currentTarget;
          el.setCustomValidity('');
          if(el.value!==''&&+el.value===+initial[key])return;
          try{
            if(el.validity.stepMismatch)throw Error('边距最多保留两位小数，已保留原值。');
            const change=patch(key,el.value);
            apply('setPageSetup',change);
            el.value=round(change['margin'+key]);
          }catch(err){el.value=initial[key];fail(err)}
        }}/><small>cm</small></label>)}
  </div>;
}
export function PageMenus({box,apply,run,fail,open}){
  if(!box)return null;
  const choose=patch=>()=>run(()=>apply('setPageSetup',validate(box,{scope:'section',...patch})));
  function menu(title,icon,items,more){
    return <Menu ribbon title={title} icon={icon} menuClass="wp-menu"
      items={[...items,null,[more,()=>open(title)]]}/>;
  }
  return <>
    {menu('页边距','margin',Object.entries(presets).map(([name,values])=>{
      const patch=margins(values),[t,b,l,r]=values;
      const detail=t===b&&l===r?'上下 '+t+'　左右 '+l+' 厘米':'上 '+t+'　下 '+b+'　左 '+l+'　右 '+r+' 厘米';
      return [option(name,detail,geometry(box,patch)),choose(patch),
        Object.keys(sides).every(k=>Math.abs(patch['margin'+k]-box.marginsTwips[k.toLowerCase()])<=2)];
    }),'自定义页边距…')}
    <QuickMargins {...{box,apply,fail}}/>
    {menu('纸张方向','orientation',Object.entries(orientation).map(([key,label])=>{
      const patch={orientation:key},page=geometry(box,patch);
      return [option(label,round(page.w)+' × '+round(page.h)+' 厘米',page),choose(patch),key===box.orientation];
    }),'页面设置…')}
    {menu('纸张大小','paperSize',Object.entries(papers).map(([name,size])=>{
      const [pageWidth,pageHeight]=orient(size,box.orientation),patch={pageWidth,pageHeight};
      return [option(name,round(pageWidth)+' × '+round(pageHeight)+' 厘米',geometry(box,patch)),choose(patch),sizeName(dims(box))===name];
    }),'其他纸张大小…')}
    <button type="button" title="页面设置" aria-label="页面设置" className="wp-launch" onClick={()=>open()}><Icon name="launch" size={12}/></button>
  </>;
}

export function PageSettings({box,initial}){
  const [direction,rotate]=useState('');
  const [paper,setPaper]=useState('');
  const [dimensions,resize]=useState(()=>dims(box).map(round));
  const [values,change]=useState(()=>marginValues(box));
  const [preset,setPreset]=useState('');
  const current=direction||box.orientation;
  const body={...values,paper,preset,direction,width:dimensions[0],height:dimensions[1]};
  const activatePaper=name=>{
    setPaper(name);
    if(papers[name]){
      rotate(current);
      resize(orient(papers[name],current).map(round));
    }
  };
  const updateDimension=(i,v)=>{
    const next=dimensions.slice();
    next[i]=v;
    setPaper('custom');
    resize(next);
    if(next.every(x=>+x>0))rotate(+next[0]>+next[1]?'landscape':'portrait');
  };
  let page;
  try{page=geometry(box,changes(box,body))}catch{page=null}
  const field=(name,label,value,onChange)=> <label key={name}>{label}
    <span className="wp-measure"><input name={name} aria-label={label+'（厘米）'} type="number" step="any"
      data-initial={(name==='Top'&&initial!=='纸张大小')||(name==='width'&&initial==='纸张大小')||undefined}
      required value={value} onChange={e=>onChange(e.target.value)}/><small>厘米</small></span></label>;
  return <>
    {Object.entries({direction,paper,preset}).map(([name,value])=><input key={name} type="hidden" name={name} value={value}/>)}
    <div className="wp-layout">
      <div className="wp-fields">
        <fieldset><legend>纸张大小</legend>
          {Object.keys(papers).concat('custom').map(name=><button type="button" key={name} onClick={()=>activatePaper(name)}
            aria-pressed={(paper||sizeName(dims(box))||'custom')===name}>{name==='custom'?'自定义':name}</button>)}
        </fieldset>
        <div className="wr-pair">{field('width','宽度',dimensions[0],v=>updateDimension(0,v))}
          {field('height','高度',dimensions[1],v=>updateDimension(1,v))}</div>
        <fieldset className="wp-orientation"><legend>纸张方向</legend>
          {Object.entries(orientation).map(([k,label])=><button key={k} type="button" aria-pressed={current===k}
            onClick={()=>{rotate(k);resize(orient(dimensions,k))}}><i/>{label}</button>)}
        </fieldset>
        <fieldset><legend>页边距</legend>
          {Object.entries(presets).map(([k,vals])=><button key={k} type="button" onClick={()=>{
            setPreset(k);change(Object.fromEntries(Object.keys(sides).map((key,i)=>[key,String(vals[i])])));
          }} aria-pressed={Object.values(values).every((v,i)=>+v===vals[i])}>{k}</button>)}
        </fieldset>
        <div className="wr-pair">{Object.entries(sides).map(([k,label])=>
          field(k,label+'边距',values[k],v=>{setPreset('');change({...values,[k]:v})}))}</div>
      </div>
      <aside className="wp-preview">
        <b>版式预览</b>
        <div>{page&&<Sheet large page={page}/>}</div>
        <output aria-live="polite">{page?.valid?
          <><strong>{sizeName([page.w,page.h])||'自定义'} · {orientation[current]}</strong>
            {round(page.w)} × {round(page.h)} 厘米<hr/>正文区域<br/>{round(page.width)} × {round(page.height)} 厘米</>:
          <strong>请检查纸张和边距</strong>}</output>
      </aside>
    </div>
  </>;
}
